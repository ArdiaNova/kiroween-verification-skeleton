# The public demo: the Receipt Checker web page on port 7860 (Hugging Face Spaces).
# RepoNecromancer needs Docker for its sandbox, so it is not enabled here.
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=7860 \
    ENABLED_PACKS=receipt_checker \
    LLM_MODEL=gemini-3.1-flash-lite \
    TRUSTED_PROXY_HEADER=X-Forwarded-For
RUN mkdir -p /home/user/app  # owned by the user, so pip and SQLite can write here
WORKDIR /home/user/app

# Dependencies first, so a code change does not reinstall them.
COPY --chown=user pyproject.toml README.md ./
RUN pip install --no-cache-dir --user ".[server]"

COPY --chown=user . .
EXPOSE 7860
CMD ["python", "-m", "adapters.web"]
