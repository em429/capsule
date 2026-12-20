import os


class Config:
    DEFAULT_DB_PATH = "data/metadata.db"
    DB_PATH = os.getenv("BOOKS_DB_PATH", DEFAULT_DB_PATH)
    STATE_FILE = os.getenv("HIGHLIGHTS_STATE_FILE", "data/state.json")
    SECRET_KEY = os.getenv("SECRET_KEY", "secret")