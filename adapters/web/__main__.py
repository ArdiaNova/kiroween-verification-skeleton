"""Run the web adapter: python -m adapters.web

Needs uvicorn, which is a project dependency. Settings come from the
environment: ENABLED_PACKS, TRUSTED_PROXY_HEADER, WEB_HOST (default 127.0.0.1) and
WEB_PORT (default 8000). With LLM_API_KEY set (and optionally LLM_MODEL) the Gemini
provider is used for live extraction. With LLM_FALLBACK_API_KEY (and optionally
LLM_FALLBACK_MODEL) DeepSeek answers text input when Gemini fails. Without it only the bundled samples run.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping

from fastapi import FastAPI

from adapters.web.app import create_app, settings_from_env
from core.config import live_context_from_env
from core.pipeline import PipelineContext
from core.errors import StageError


def _address(env: Mapping[str, str]) -> tuple[str, int]:
    host = env.get("WEB_HOST") or "127.0.0.1"
    raw_port = env.get("WEB_PORT") or "8000"
    if not raw_port.isdecimal() or not 1 <= int(raw_port) <= 65535:
        raise ValueError("WEB_PORT must be a number from 1 to 65535.")
    return host, int(raw_port)


def app_from_env(env: Mapping[str, str]) -> tuple[FastAPI, PipelineContext | None]:
    """The web app and its live context (None without a model), built from settings.

    Raises ValueError or StageError for a bad setting.
    """
    settings = settings_from_env(env)
    ctx = live_context_from_env(env)
    app = create_app(ctx, enabled_packs=settings.enabled_packs, trusted_proxy_header=settings.trusted_proxy_header)
    return app, ctx


def main(environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    try:
        import uvicorn
    except ModuleNotFoundError:
        print("uvicorn is not installed, so the web server cannot start. Install uvicorn first.", file=sys.stderr)
        return 1
    try:
        host, port = _address(env)
        app, ctx = app_from_env(env)
    except (ValueError, StageError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    if ctx is None:
        print("Live extraction is off: LLM_API_KEY is not set. Only the bundled samples run.")
    else:
        print(f"Live extraction is on with Gemini model {ctx.client.model}.")
    uvicorn.run(app, host=host, port=port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
