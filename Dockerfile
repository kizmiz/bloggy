# syntax=docker/dockerfile:1

# 1. Build the web UI
FROM node:22-alpine AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# 2. Runtime: Python 3.13 + Manim + ffmpeg, serving the built web UI
FROM python:3.13-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BLOGGY_HOME=/data \
    HOME=/home/bloggy

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        build-essential \
        pkg-config \
        libcairo2-dev \
        libpango1.0-dev \
        libgdk-pixbuf-2.0-dev \
        libffi-dev \
        libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md uv.lock alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY web/dist ./web/dist
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Editable install keeps PROJECT_ROOT at /app so migrations and web/dist resolve.
RUN pip install -e ".[render]" \
    && useradd --create-home --shell /bin/bash bloggy \
    && mkdir -p /data \
    && chown -R bloggy:bloggy /app /data \
    && chmod +x /usr/local/bin/docker-entrypoint.sh

USER bloggy
EXPOSE 7373
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7373/health', timeout=3)"

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["bloggy", "serve", "--host", "0.0.0.0", "--port", "7373"]
