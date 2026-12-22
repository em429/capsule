"""Keeps the in-memory indexes built, so that no page waits for them."""
import threading
import time

from app.models.db import folded_cache
from app.models.similar import related_cache


INDEX_CHECK_SECONDS = 5  # How often the background thread looks for a change to index.


def build_indexes():
    """Bring the in-memory indexes up to date, so that no page has to wait for them."""
    related_cache.get()
    folded_cache.get()


def start_index_builder(app):
    """Build the indexes now, and again after a change, on a background thread."""
    def run():
        while True:
            try:
                with app.app_context():
                    build_indexes()
            except Exception:
                app.logger.exception("Building the indexes failed")
            time.sleep(INDEX_CHECK_SECONDS)

    threading.Thread(target=run, name="index-builder", daemon=True).start()
