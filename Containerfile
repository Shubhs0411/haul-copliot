# Haul Copilot API image, built for OpenShift's restricted SCC:
# runs as an arbitrary non-root UID with group 0 write access to app data.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/app \
    PORT=8080

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY demo ./demo
COPY data/regulations ./data/regulations
COPY data/mock ./data/mock

RUN pip install --upgrade pip \
 && pip install ".[lite,persist,mcp]" \
 && mkdir -p /app/data/chroma /app/evals/results \
 && chgrp -R 0 /app && chmod -R g=u /app

USER 1001
EXPOSE 8080
CMD ["sh", "-c", "uvicorn src.api.main:app --host 0.0.0.0 --port ${PORT}"]
