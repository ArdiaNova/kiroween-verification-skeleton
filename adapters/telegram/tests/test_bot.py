"""Bot handlers tested with fake updates and the fake LLM client. No network, no Telegram."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import adapters.telegram.bot as bot
import core.pack as pack_module
from adapters.telegram.messages import CHECKS_FAILED, NOT_CONFIGURED, flatten, parse_edits
from apps.receipt_checker.pack import PACK
from apps.receipt_checker.samples import generate
from core.errors import StageError
from core.limits import Limits
from core.pipeline import PipelineContext
from core.storage.sqlalchemy_store import SqlAlchemyStore
from tests.fakes import FakeClock, FakeLLMClient, FakeTranscriber

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
SAMPLES = Path(generate.__file__).parent
CLEAN = (SAMPLES / "clean_idr.json").read_text(encoding="utf-8")
LINE_SUM = (SAMPLES / "planted_line_sum_matches_subtotal_usd.json").read_text(encoding="utf-8")
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


@pytest.fixture(autouse=True)
def registry():
    saved = dict(pack_module._registry)
    pack_module.register(PACK)
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


class FakeMessage:
    counter = 100

    def __init__(self, text=None, photo=None, reply_to=None) -> None:
        self.text, self.photo, self.reply_to_message = text, photo or [], reply_to
        self.replies: list[SimpleNamespace] = []
        FakeMessage.counter += 1
        self.message_id = FakeMessage.counter

    async def reply_text(self, text, reply_markup=None):
        sent = FakeMessage(text=text)
        self.replies.append(SimpleNamespace(text=text, markup=reply_markup, message=sent))
        return sent


def photo(data: bytes = JPEG, size: int | None = None):
    async def download_as_bytearray():
        return bytearray(data)

    async def get_file():
        return SimpleNamespace(download_as_bytearray=download_as_bytearray)

    return SimpleNamespace(file_size=len(data) if size is None else size, get_file=get_file)


def update(message: FakeMessage, chat: int = 1):
    return SimpleNamespace(effective_chat=SimpleNamespace(id=chat), effective_message=message, callback_query=None)


class FakeQuery:
    def __init__(self, data: str, message: FakeMessage) -> None:
        self.data, self.message, self.cleared = data, message, False

    async def answer(self):
        return None

    async def edit_message_reply_markup(self, reply_markup=None):
        self.cleared = reply_markup is None


def press(data: str, chat: int = 1):
    message = FakeMessage()
    query = FakeQuery(data, message)
    return SimpleNamespace(effective_chat=SimpleNamespace(id=chat), effective_message=message, callback_query=query), query, message


def make_context(responses=(), configured: bool = True):
    client = FakeLLMClient(list(responses), model="fake-1")
    ctx = PipelineContext.build(SqlAlchemyStore("sqlite://"), client, limits=Limits(100, 1000), clock=FakeClock(NOW))
    return SimpleNamespace(bot_data={"ctx": ctx if configured else None, "pack": "receipt_checker"}), ctx, client


def run(coro):
    return asyncio.run(coro)


def send_text(context, text: str, chat: int = 1, reply_to=None) -> FakeMessage:
    message = FakeMessage(text=text, reply_to=reply_to)
    run(bot.on_text(update(message, chat), context))
    return message


def callback_data(reply) -> list[str]:
    return [b.callback_data for row in reply.markup.inline_keyboard for b in row]


# ---- start: photo and text ----------------------------------------------------------------
def test_text_gives_a_result_message_with_approve_and_reject_buttons() -> None:
    context, ctx, client = make_context([CLEAN])
    (reply,) = send_text(context, "struk").replies
    assert reply.text.startswith("\u2714 No problems found") and "total = 101200" in reply.text
    approve_data, reject_data = callback_data(reply)
    assert approve_data.startswith("a:") and reject_data == "r:" + approve_data[2:]
    assert client.calls[0].text == "struk" and client.calls[0].image is None


def test_photo_gives_a_result_message_and_the_image_reaches_the_model() -> None:
    context, _, client = make_context([CLEAN])
    message = FakeMessage(photo=[photo(b"small"), photo(JPEG)])
    run(bot.on_photo(update(message), context))
    (reply,) = message.replies
    assert len(callback_data(reply)) == 2
    assert client.calls[0].image == JPEG and client.calls[0].text is None  # the largest size


def test_a_photo_over_5_mb_is_refused_before_download() -> None:
    context, _, client = make_context([CLEAN])
    message = FakeMessage(photo=[photo(size=bot.MAX_IMAGE_BYTES + 1)])
    run(bot.on_photo(update(message), context))
    assert "larger than 5 MB" in message.replies[0].text and client.calls == []


def test_findings_are_listed_in_the_result() -> None:
    context, _, _ = make_context([LINE_SUM])
    (reply,) = send_text(context, "x").replies
    assert reply.text.startswith("Findings:") and "\u2716 Error" in reply.text


def test_without_a_model_the_bot_says_so_and_runs_nothing() -> None:
    context, _, _ = make_context(configured=False)
    (reply,) = send_text(context, "struk").replies
    assert reply.text == NOT_CONFIGURED and reply.markup is None


def test_a_pipeline_error_is_answered_with_its_message() -> None:
    context, _, _ = make_context(["not json"] * 3)
    (reply,) = send_text(context, "struk").replies
    assert "did not match" in reply.text and reply.markup is None


def test_a_rule_failure_shows_only_a_generic_message() -> None:
    from adapters.telegram.messages import error_text

    assert error_text(StageError("verify", "Rule x failed: secret detail")) == CHECKS_FAILED


# ---- voice ------------------------------------------------------------------------------------------
def voice(data: bytes = b"OggS" + b"\x00" * 8, size: int | None = None):
    return photo(data, size)


def send_voice(context, media) -> FakeMessage:
    message = FakeMessage()
    message.voice, message.audio = media, None
    run(bot.on_voice(update(message), context))
    return message


def test_a_voice_message_is_transcribed_and_gives_a_result_with_buttons() -> None:
    from dataclasses import replace

    context, ctx, client = make_context([CLEAN])
    fake = FakeTranscriber("warung total 101200")
    context.bot_data["ctx"] = replace(ctx, transcriber=fake)
    message = send_voice(context, voice())
    assert fake.calls == [b"OggS" + b"\x00" * 8]
    assert client.calls[0].text == "warung total 101200"
    assert len(callback_data(message.replies[0])) == 2


def test_a_voice_message_is_refused_when_audio_is_off() -> None:
    context, _, client = make_context([CLEAN])
    message = send_voice(context, voice())
    assert "Audio input is turned off" in message.replies[0].text and client.calls == []
    assert message.replies[0].markup is None


def test_a_voice_message_over_the_limit_is_refused_before_download() -> None:
    from core.transcribe import MAX_AUDIO_BYTES

    context, _, client = make_context([CLEAN])
    message = send_voice(context, voice(size=MAX_AUDIO_BYTES + 1))
    assert "larger than 10 MB" in message.replies[0].text and client.calls == []


def test_silence_is_answered_with_the_transcription_error() -> None:
    from dataclasses import replace

    context, ctx, client = make_context([CLEAN])
    context.bot_data["ctx"] = replace(ctx, transcriber=FakeTranscriber("   "))
    message = send_voice(context, voice())
    assert "No speech" in message.replies[0].text and client.calls == []


# ---- approve and reject ----------------------------------------------------------------------
def start_review(context, chat: int = 1) -> tuple[str, FakeMessage]:
    message = send_text(context, "struk", chat=chat)
    return callback_data(message.replies[0])[0][2:], message.replies[0].message


def test_approve_saves_a_record_and_removes_the_buttons() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, _ = start_review(context)
    assert ctx.store.list("receipt_checker", "1", 10) == []  # nothing is saved before approve
    update_, query, message = press("a:" + review_id)
    run(bot.on_button(update_, context))
    (record,) = ctx.store.list("receipt_checker", "1", 10)
    assert record.id == review_id and query.cleared
    assert message.replies[0].text.startswith(f"Saved as record {review_id}")


def test_reject_saves_nothing_and_the_review_is_gone() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, _ = start_review(context)
    update_, query, message = press("r:" + review_id)
    run(bot.on_button(update_, context))
    assert ctx.store.list("receipt_checker", "1", 10) == [] and query.cleared
    assert message.replies[0].text == "Discarded. Nothing was saved."
    again, _, later = press("a:" + review_id)
    run(bot.on_button(again, context))
    assert ctx.store.list("receipt_checker", "1", 10) == [] and "Saved" not in later.replies[0].text


def test_another_chat_cannot_approve_or_reject_a_review() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, _ = start_review(context, chat=1)
    for data in ("a:" + review_id, "r:" + review_id):
        update_, query, message = press(data, chat=2)
        run(bot.on_button(update_, context))
        assert query.cleared is False and "Saved" not in message.replies[0].text
    assert ctx.store.list("receipt_checker", "2", 10) == [] and ctx.store.list("receipt_checker", "1", 10) == []
    update_, _, _ = press("a:" + review_id, chat=1)
    run(bot.on_button(update_, context))
    assert len(ctx.store.list("receipt_checker", "1", 10)) == 1


@pytest.mark.parametrize("data", ["", "x:abc", "a:", "garbage"])
def test_a_malformed_button_does_nothing(data) -> None:
    context, _, _ = make_context()
    update_, query, message = press(data)
    run(bot.on_button(update_, context))
    assert message.replies == [] and query.cleared is False


# ---- edit by reply ------------------------------------------------------------------------------
def test_a_reply_with_path_equals_value_edits_the_review_and_checks_again() -> None:
    context, ctx, _ = make_context([LINE_SUM])
    review_id, shown = start_review(context)
    assert "\u2716 Error" in shown.text
    flat = dict(flatten(ctx.sessions.get(review_id).claims))
    fixed = send_text(context, f"subtotal = {flat['subtotal']}\ntotal = {flat['total']}", reply_to=shown)
    assert fixed.replies and callback_data(fixed.replies[0])[0] == "a:" + review_id
    edited = send_text(context, "store = Warung Baru", reply_to=fixed.replies[0].message)
    assert "store = Warung Baru" in edited.replies[0].text
    assert ctx.sessions.get(review_id).claims["store"] == "Warung Baru"
    assert ctx.store.list("receipt_checker", "1", 10) == []


def test_clearing_a_value_with_an_empty_right_hand_side() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, shown = start_review(context)
    send_text(context, "tax =", reply_to=shown)
    assert ctx.sessions.get(review_id).claims["tax"] is None


def test_a_bad_edit_line_is_explained_and_changes_nothing() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, shown = start_review(context)
    before = ctx.sessions.get(review_id).claims
    bad = send_text(context, "no equals sign here", reply_to=shown)
    assert "Use path = value" in bad.replies[0].text and bad.replies[0].markup is None
    assert ctx.sessions.get(review_id).claims == before


def test_an_edit_that_breaks_the_schema_shows_the_pipeline_error() -> None:
    context, ctx, _ = make_context([CLEAN])
    review_id, shown = start_review(context)
    wrong = send_text(context, "currency = EUR", reply_to=shown)
    assert wrong.replies and wrong.replies[0].markup is None
    assert ctx.sessions.get(review_id).claims["currency"] == "IDR"


def test_a_reply_to_another_chats_review_cannot_edit_it() -> None:
    context, ctx, _ = make_context([CLEAN, CLEAN])
    review_id, shown = start_review(context, chat=1)
    context.bot_data["reviews"][(2, shown.message_id)] = review_id  # even if the mapping were guessed
    send_text(context, "total = 1", chat=2, reply_to=shown)
    assert ctx.sessions.get(review_id).claims["total"] == "101200"


def test_a_reply_to_an_unknown_message_is_read_as_a_new_receipt() -> None:
    context, _, client = make_context([CLEAN])
    send_text(context, "another receipt", reply_to=FakeMessage(text="hello"))
    assert client.calls[0].text == "another receipt"


# ---- parsing helpers ------------------------------------------------------------------------------
def test_parse_edits_reads_lines_and_empty_values() -> None:
    assert parse_edits("total = 5\n\nitems.0.name=Rice \ntax =") == {"total": "5", "items.0.name": "Rice", "tax": None}
    for bad in ("", "  \n ", "=5", "abc"):
        with pytest.raises(ValueError):
            parse_edits(bad)


@settings(max_examples=60, deadline=None)
@given(st.dictionaries(st.from_regex(r"[a-z][a-z0-9_.]{0,15}", fullmatch=True), st.from_regex(r"[A-Za-z0-9][A-Za-z0-9 ]{0,10}[A-Za-z0-9]", fullmatch=True), min_size=1, max_size=5))
def test_parse_edits_round_trips_what_the_bot_prints(changes) -> None:
    text = "\n".join(f"{path} = {value}" for path, value in changes.items())
    assert parse_edits(text) == changes


def test_flatten_gives_the_same_paths_the_edit_stage_takes() -> None:
    rows = dict(flatten({"a": "1", "items": [{"n": "x"}, {"n": None}]}))
    assert rows == {"a": "1", "items.0.n": "x", "items.1.n": ""}


# ---- structure ----------------------------------------------------------------------------------------
def test_the_adapter_has_no_pipeline_logic() -> None:
    allowed = {"core.config", "core.errors", "core.models", "core.pack", "core.pipeline", "core.transcribe"}
    for name in ("bot.py", "messages.py"):
        source = (Path(bot.__file__).parent / name).read_text(encoding="utf-8")
        used = set(re.findall(r"^(?:from|import) (core[\w.]*)", source, re.M))
        assert used <= allowed, used - allowed
        assert not re.search(r"\b(extract|verify|rules)\b\(", source)


def test_main_needs_a_token_and_a_valid_pack(capsys) -> None:
    assert bot.main({}) == 1 and "TELEGRAM_TOKEN" in capsys.readouterr().err
    assert bot.main({"TELEGRAM_TOKEN": "t", "TELEGRAM_PACK": "../x"}) == 2
    assert bot.main({"TELEGRAM_TOKEN": "t", "TELEGRAM_PACK": "no_such_pack"}) == 2


def test_main_reports_a_bad_rate_limit_and_does_not_poll(monkeypatch, capsys) -> None:
    monkeypatch.setattr(bot.Application, "run_polling", lambda self: pytest.fail("polling started"))
    env = {"TELEGRAM_TOKEN": "123:abc", "LLM_API_KEY": "k", "DATABASE_URL": "sqlite://", "RATE_LIMIT_PER_VISITOR": "0"}
    assert bot.main(env) == 2 and "Configuration error" in capsys.readouterr().err


def test_the_application_has_all_handlers_and_starts_with_the_pack() -> None:
    app = bot.build_application("123:abc", None, "receipt_checker")
    assert app.bot_data == {"ctx": None, "pack": "receipt_checker"}
    kinds = sorted(type(h).__name__ for h in app.handlers[0])
    assert kinds == ["CallbackQueryHandler", "CommandHandler", "MessageHandler", "MessageHandler", "MessageHandler"]
