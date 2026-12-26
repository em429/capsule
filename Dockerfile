# Stage 1: build the Tailwind CSS. output.css is gitignored, so the image has to build it.
FROM node:20-slim AS css
WORKDIR /build
COPY package.json package-lock.json tailwind.config.js ./
RUN npm ci
# Tailwind scans these for class names, so they must be present.
COPY app/templates app/templates
COPY app/static app/static
RUN npm run build-css:prod

# Stage 2: Python dependencies in a virtualenv. Every pinned package ships a wheel or is
# pure Python (http_ece), so the slim image is enough (no compiler needed).
FROM python:3.13.18-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN python -m venv .venv
COPY requirements.txt ./
# pip is only needed for the install, so remove it from the venv that gets copied.
RUN .venv/bin/pip install -r requirements.txt \
    && .venv/bin/python -m pip uninstall -y pip

# Stage 3: the runtime image.
FROM python:3.13.18-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FLASK_APP=app
WORKDIR /app

# /data exists so the image also runs without a volume.
RUN useradd --system --create-home --user-group capsule \
    && mkdir /data

COPY --from=builder /app/.venv .venv/
# Copy only what the app imports at runtime. If you add a top-level file or folder
# the app needs, add it here too (see
# documentation/technology/architecture/deployment.md).
COPY app app
COPY config.py ./
COPY docker-entrypoint.sh ./
COPY --from=css /build/app/static/css/output.css app/static/css/output.css

EXPOSE 8080
# Starts as root only to hand the volume to the capsule user; gunicorn runs as that user.
# No USER line, so `fly ssh console` stays root unless given --user.
ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
# gunicorn, not the Flask dev server. One worker with threads keeps one copy of the
# related-words index on the small machine, and a slow page doesn't hold up the rest.
# State writes take a file lock, which holds between threads too. The control socket, for
# managing a running gunicorn, isn't used.
CMD ["/app/.venv/bin/gunicorn", "--bind=0.0.0.0:8080", "--workers=1", "--threads=4", "--access-logfile=-", "--no-control-socket", "app:app"]
