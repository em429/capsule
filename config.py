import os
import secrets
from datetime import timedelta


class Config:
    DEFAULT_DB_PATH = "data/metadata.db"
    DB_PATH = os.getenv("BOOKS_DB_PATH", DEFAULT_DB_PATH)
    STATE_FILE = os.getenv("HIGHLIGHTS_STATE_FILE", "data/state.json")
    # Highlights that aren't in Calibre. The app writes this one, so deploy.sh leaves it alone.
    FREEFORM_DB = os.getenv("FREEFORM_DB", "data/freeform.db")
    # Text of highlighted books, for the context view. Built by tools/extract_context.py
    # on the machine with the library; the app only reads it.
    CONTEXT_DB = os.getenv("CONTEXT_DB", "data/context.db")
    # Each highlight's closest others by meaning, for the related highlights. Built by
    # tools/embed_related.py on the machine with the library; the app only reads it.
    RELATED_DB = os.getenv("RELATED_DB", "data/related.db")
    # Which highlights each day's digest picked. Written once per day, on the first request.
    DIGEST_FILE = os.getenv("DIGEST_FILE", "data/digests.json")
    # A digest is per calendar day in this zone, and dates are shown in it, so neither
    # depends on the server's clock.
    DIGEST_TIMEZONE = os.getenv("DIGEST_TIMEZONE", "Europe/Paris")
    # Push notifications: the server's key pair, subscribed devices, last day sent.
    PUSH_FILE = os.getenv("PUSH_FILE", "data/push.json")
    # What the settings page saves.
    SETTINGS_FILE = os.getenv("SETTINGS_FILE", "data/settings.json")
    # When the daily notification goes out (HH:MM in DIGEST_TIMEZONE).
    PUSH_TIME = os.getenv("PUSH_TIME", "08:00")
    # Off by default, so dev servers and tests don't send. fly.toml turns it on.
    PUSH_SCHEDULER = os.getenv("PUSH_SCHEDULER") == "1"
    # Build the in-memory indexes (related highlights, search) on a thread at startup and
    # after a change, not during a page view. Off by default for tests. fly.toml turns it on.
    BACKGROUND_INDEX = os.getenv("BACKGROUND_INDEX") == "1"
    # Contact for the push service, sent with each message: an https: or mailto: URL.
    VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "https://capsul.fly.dev")
    # If SECRET_KEY is unset, use a random key generated at startup. Sessions then end on
    # restart: every browser is logged out and "favorites only" is off. Set it to keep them.
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    # HTTP basic auth for every route. If AUTH_PASSWORD is unset, the app refuses
    # all requests (fails closed) rather than serving the library openly.
    AUTH_USERNAME = os.getenv("AUTH_USERNAME", "capsule")
    AUTH_PASSWORD = os.getenv("AUTH_PASSWORD") or None
    # Wrong passwords per address, to slow down guessing (app/login_limit.py).
    LOGIN_FAILURES_FILE = os.getenv("LOGIN_FAILURES_FILE", "data/login_failures.json")
    # On Fly the visitor's address is in a header its proxy sets; FLY_APP_NAME says we're there.
    TRUST_FLY_CLIENT_IP = bool(os.getenv("FLY_APP_NAME"))
    # Browser logins last a year, so the home-screen app doesn't ask again.
    PERMANENT_SESSION_LIFETIME = timedelta(days=365)
    # Not sent with other sites' requests, and on Fly (always https) never over plain http.
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = bool(os.getenv("FLY_APP_NAME"))
