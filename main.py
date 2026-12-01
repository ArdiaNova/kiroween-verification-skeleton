"""Entry point for serverless hosts such as Vercel: the web app as `app`.

Settings come from the environment, as for `python -m adapters.web`. On a host without
a writable disk, set DATABASE_URL to a hosted database (PostgreSQL).
"""

import os

from fastapi import FastAPI

from adapters.web.__main__ import app_from_env


def build_app() -> FastAPI:
    """The app for the current environment. Vercel needs a plain `app = ...` assignment."""
    built, _ctx = app_from_env(os.environ)
    return built


app = build_app()
