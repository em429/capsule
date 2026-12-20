# Stage 1: build the Tailwind CSS. output.css is gitignored, so the image has to build it.
FROM node:20-slim AS css
WORKDIR /build
COPY package.json package-lock.json tailwind.config.js ./
RUN npm ci
# Tailwind scans these for class names, so they must be present.
COPY app/templates app/templates
COPY app/static app/static
RUN npm run build-css:prod

# Stage 2: Python dependencies in a virtualenv.
FROM python:3.12.6 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN python -m venv .venv
COPY requirements.txt ./
RUN .venv/bin/pip install -r requirements.txt

# Stage 3: the runtime image.
FROM python:3.12.6-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FLASK_APP=app
WORKDIR /app

COPY --from=builder /app/.venv .venv/
COPY . .
COPY --from=css /build/app/static/css/output.css app/static/css/output.css

EXPOSE 8080
# gunicorn, not the Flask dev server. The workers share state through the
# state file (locked) and sessions through SECRET_KEY, which Fly sets.
CMD ["/app/.venv/bin/gunicorn", "--bind=0.0.0.0:8080", "--workers=2", "--access-logfile=-", "app:app"]
