# Image for the RepoNecromancer sandbox. Build once (needs network):
#   docker build -t repo-necromancer-sandbox:1 apps/repo_necromancer/sandbox
# Runs never get network access. Tests run as an unprivileged user.
FROM python:3.12-slim
RUN pip install --no-cache-dir hypothesis
WORKDIR /work
