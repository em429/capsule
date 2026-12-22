"""Web Push: the VAPID key, stored subscriptions, and the daily digest notification.

Messages go straight from this app to the push service the browser names (Apple's,
for an iPhone), encrypted so that service can't read them. No account is needed:
the VAPID key pair that identifies this server is generated on first use.

The push file holds {"vapid_private_key": str, "subscriptions": {endpoint: subscription},
"last_sent_day": "YYYY-MM-DD"}.
"""
import base64
import fcntl
import json
import os
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from flask import current_app
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from app.migrate import migrate_row_ids
from app.models import get_digest_annotations
from app.utils import load_push, read_setting, update_push

CHECK_SECONDS = 60
# How long the push service keeps a message for a phone that is off or offline.
TTL_SECONDS = 12 * 60 * 60
SEND_TIMEOUT_SECONDS = 15
BODY_LIMIT = 160


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _private_key():
    """The server's VAPID private key, created and stored the first time it is needed."""
    stored = load_push().get("vapid_private_key")
    if stored is None:
        vapid = Vapid()
        vapid.generate_keys()
        der = vapid.private_key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        # setdefault keeps the first writer's key if two requests raced.
        stored = update_push(lambda data: data.setdefault("vapid_private_key", _b64url(der)))
    return stored


def public_key():
    """The key the browser needs in order to subscribe (base64url, uncompressed point)."""
    vapid = Vapid.from_string(_private_key())
    return _b64url(vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    ))


def add_subscription(subscription):
    def change(data):
        data.setdefault("subscriptions", {})[subscription["endpoint"]] = subscription

    update_push(change)


def remove_subscription(endpoint):
    update_push(lambda data: data.get("subscriptions", {}).pop(endpoint, None))


def get_subscription(endpoint):
    return load_push().get("subscriptions", {}).get(endpoint)


def send(subscription, message):
    """Send one notification. True if the push service accepted it.

    A subscription the service reports as gone (404 or 410) is deleted.
    """
    try:
        webpush(
            subscription_info=subscription,
            data=json.dumps(message),
            vapid_private_key=_private_key(),
            # A new dict each time: webpush adds the audience and expiry to it.
            vapid_claims={"sub": current_app.config["VAPID_SUBJECT"]},
            ttl=TTL_SECONDS,
            timeout=SEND_TIMEOUT_SECONDS,
        )
    except WebPushException as error:
        status = getattr(error.response, "status_code", None)
        if status in (404, 410):
            remove_subscription(subscription["endpoint"])
        current_app.logger.warning("Push failed (status %s): %s", status, error)
        return False
    except Exception:  # network errors, malformed keys
        current_app.logger.exception("Push failed")
        return False
    return True


def digest_message(day, annotations):
    """The notification for a day's digest: the start of the first highlight."""
    first = annotations[0]
    text = " ".join(first["text"].split())
    if len(text) > BODY_LIMIT:
        text = text[:BODY_LIMIT].rstrip() + "…"
    return {
        "title": "Capsule digest",
        "body": f"{text}\n{first['book_title']}",
        "url": f"/digest/{day}",
    }


def send_digest_if_due(now=None):
    """Send today's digest if the send time has passed and it hasn't gone out yet.

    Called every minute in each worker process. The non-blocking lock lets only one
    of them send. The day is recorded only after a push is accepted (or when there is
    nothing to send), so a network failure is retried on the next check.
    """
    config = current_app.config
    now = now or datetime.now(ZoneInfo(config["DIGEST_TIMEZONE"]))
    day = now.date().isoformat()
    send_at = datetime.strptime(read_setting("push_time"), "%H:%M").time()
    if now.time() < send_at:
        return

    path = config["PUSH_FILE"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".send.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        migrate_row_ids()  # the digest may be picked here before any page is requested
        data = load_push()
        if data.get("last_sent_day") == day:
            return

        subscriptions = list(data.get("subscriptions", {}).values())
        annotations = get_digest_annotations(day, create=True) if subscriptions else []
        if annotations:
            message = digest_message(day, annotations)
            results = [send(subscription, message) for subscription in subscriptions]
            # Retry later only if every send failed and someone is still subscribed.
            if not any(results) and load_push().get("subscriptions"):
                return
        # With no subscribers the day still counts as done, so subscribing in the
        # afternoon doesn't push the morning's digest a minute later.
        update_push(lambda stored: stored.update(last_sent_day=day))


def start_scheduler(app):
    """Check for a due digest every minute, on a background thread."""
    # Fail at startup on a typo, not silently inside the thread.
    datetime.strptime(app.config["PUSH_TIME"], "%H:%M")
    ZoneInfo(app.config["DIGEST_TIMEZONE"])

    def run():
        while True:
            try:
                with app.app_context():
                    send_digest_if_due()
            except Exception:
                app.logger.exception("Daily push check failed")
            time.sleep(CHECK_SECONDS)

    threading.Thread(target=run, name="daily-push", daemon=True).start()
