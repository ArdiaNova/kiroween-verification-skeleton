"""Telegram adapter: long polling, one handler per kind of message.

Every handler only reads the update, calls a pipeline function with the chat id as
visitor_id, and sends the answer. There is no pipeline logic here. Run it with:
  python -m adapters.telegram.bot
Settings: TELEGRAM_TOKEN (required), TELEGRAM_PACK (default receipt_checker), plus the
model and database settings of core.config.
"""
from __future__ import annotations

import asyncio
import importlib
import logging
import os
import re
import sys
from collections.abc import Callable, Mapping
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from adapters.telegram.messages import HELP, NOT_CONFIGURED, error_text, format_review, parse_edits
from core.config import live_context_from_env
from core.errors import StageError
from core.models import Review
from core.pack import DomainPack, register
from core.pipeline import PipelineContext, approve, edit, reject, start
from core.transcribe import MAX_AUDIO_BYTES

log = logging.getLogger(__name__)
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_REMEMBERED = 1000  # result messages kept so that a reply can find its review
_PACK_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
Ctx = ContextTypes.DEFAULT_TYPE


# ---- helpers ------------------------------------------------------------------------------
def _pipeline(context: Ctx) -> PipelineContext | None:
    return context.bot_data.get("ctx")


def _remember(context: Ctx, chat_id: int, message_id: int, review_id: str) -> None:
    seen: dict = context.bot_data.setdefault("reviews", {})
    seen[(chat_id, message_id)] = review_id
    while len(seen) > MAX_REMEMBERED:
        seen.pop(next(iter(seen)))


def _buttons(review_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Approve", callback_data=f"a:{review_id}"),
        InlineKeyboardButton("Reject", callback_data=f"r:{review_id}"),
    ]])


async def _show(update: Update, context: Ctx, review: Review) -> None:
    sent = await update.effective_message.reply_text(format_review(review), reply_markup=_buttons(review.id))
    _remember(context, update.effective_chat.id, sent.message_id, review.id)


async def _run(update: Update, work: Callable[[], Any]) -> Any:
    """Run a blocking pipeline call off the event loop. A StageError becomes a reply and None."""
    try:
        return await asyncio.to_thread(work)
    except StageError as error:
        await update.effective_message.reply_text(error_text(error))
        return None


def _visitor(update: Update) -> str:
    return str(update.effective_chat.id)


# ---- handlers -------------------------------------------------------------------------------
async def on_help(update: Update, context: Ctx) -> None:
    await update.effective_message.reply_text(HELP)


async def _begin(
    update: Update, context: Ctx, *, text: str | None, image: bytes | None = None, audio: bytes | None = None
) -> None:
    ctx = _pipeline(context)
    if ctx is None:
        await update.effective_message.reply_text(NOT_CONFIGURED)
        return
    pack = context.bot_data["pack"]
    review = await _run(
        update, lambda: start(ctx, pack, text=text, image=image, audio=audio, visitor_id=_visitor(update))
    )
    if review is not None:
        await _show(update, context, review)


async def _apply_edit(update: Update, context: Ctx, review_id: str) -> None:
    ctx = _pipeline(context)
    try:
        changes = parse_edits(update.effective_message.text)
    except ValueError as error:
        await update.effective_message.reply_text(str(error))
        return
    review = await _run(update, lambda: edit(ctx, review_id, changes, visitor_id=_visitor(update)))
    if review is not None:
        await _show(update, context, review)


async def on_text(update: Update, context: Ctx) -> None:
    message = update.effective_message
    replied = message.reply_to_message
    key = (update.effective_chat.id, replied.message_id) if replied else None
    review_id = context.bot_data.get("reviews", {}).get(key)
    if review_id is None:
        await _begin(update, context, text=message.text, image=None)
    elif _pipeline(context) is None:
        await message.reply_text(NOT_CONFIGURED)
    else:
        await _apply_edit(update, context, review_id)


async def on_photo(update: Update, context: Ctx) -> None:
    photo = update.effective_message.photo[-1]  # the largest size
    if photo.file_size and photo.file_size > MAX_IMAGE_BYTES:
        await update.effective_message.reply_text("The photo is larger than 5 MB.")
        return
    downloaded = await (await photo.get_file()).download_as_bytearray()
    await _begin(update, context, text=None, image=bytes(downloaded))


async def on_voice(update: Update, context: Ctx) -> None:
    message = update.effective_message
    media = message.voice or message.audio
    if media.file_size and media.file_size > MAX_AUDIO_BYTES:
        await message.reply_text(f"The recording is larger than {MAX_AUDIO_BYTES // (1024 * 1024)} MB.")
        return
    downloaded = await (await media.get_file()).download_as_bytearray()
    await _begin(update, context, text=None, audio=bytes(downloaded))


async def on_button(update: Update, context: Ctx) -> None:
    query = update.callback_query
    await query.answer()
    action, _, review_id = (query.data or "").partition(":")
    ctx = _pipeline(context)
    if ctx is None or action not in {"a", "r"} or not review_id:
        return
    if action == "a":
        record = await _run(update, lambda: approve(ctx, review_id, visitor_id=_visitor(update)))
        done = None if record is None else f"Saved as record {record.id}. Audit entries: {len(record.audit)}."
    else:
        rejected = await _run(update, lambda: reject(ctx, review_id, visitor_id=_visitor(update)) or True)
        done = "Discarded. Nothing was saved." if rejected else None
    if done is not None:
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(done)


async def on_error(update: object, context: Ctx) -> None:
    log.error("Unhandled error in a Telegram handler", exc_info=context.error)
    message = getattr(update, "effective_message", None)
    if message is not None:
        await message.reply_text("Something went wrong. Please try again.")


# ---- start-up --------------------------------------------------------------------------------
def load_pack(name: str) -> DomainPack:
    if not _PACK_NAME.fullmatch(name):
        raise ValueError(f"Invalid pack name: {name!r}.")
    pack = getattr(importlib.import_module(f"apps.{name}.pack"), "PACK", None)
    if not isinstance(pack, DomainPack) or pack.name != name:
        raise ValueError(f"The module for {name!r} must expose PACK with the same name.")
    register(pack)
    return pack


def build_application(token: str, ctx: PipelineContext | None, pack: str) -> Application:
    app = Application.builder().token(token).build()
    app.bot_data.update({"ctx": ctx, "pack": pack})
    app.add_handler(CommandHandler(["start", "help"], on_help))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(on_error)
    return app


def main(environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    token = env.get("TELEGRAM_TOKEN")
    if not token:
        print("TELEGRAM_TOKEN is not set. Get a token from BotFather.", file=sys.stderr)
        return 1
    try:
        pack = load_pack(env.get("TELEGRAM_PACK") or "receipt_checker")
    except (ValueError, ImportError) as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    try:
        ctx = live_context_from_env(env)
    except (ValueError, StageError) as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    print("Live extraction is on." if ctx else "No model is configured (LLM_API_KEY): the bot will say so.")
    build_application(token, ctx, pack.name).run_polling()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
