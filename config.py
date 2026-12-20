import os
import secrets


class Config:
    DEFAULT_DB_PATH = "data/metadata.db"
    DB_PATH = os.getenv("BOOKS_DB_PATH", DEFAULT_DB_PATH)
    STATE_FILE = os.getenv("HIGHLIGHTS_STATE_FILE", "data/state.json")
    # If SECRET_KEY is unset, use a random key generated at startup. Sessions then
    # reset on restart (only the filter settings are lost). Set SECRET_KEY to keep them.
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    # HTTP basic auth for every route. If AUTH_PASSWORD is unset, the app refuses
    # all requests (fails closed) rather than serving the library openly.
    AUTH_USERNAME = os.getenv("AUTH_USERNAME", "capsule")
    AUTH_PASSWORD = os.getenv("AUTH_PASSWORD") or None
