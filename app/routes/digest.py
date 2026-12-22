"""The digest and its notifications."""
import re
from datetime import date

from flask import Blueprint, Response, abort, render_template, request, url_for

from app import push
from app.models.digest import get_adjacent_digest_days, get_digest_annotations, get_digest_flashback
from app.utils import digest_today


bp = Blueprint("digest", __name__)


DIGEST_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _digest_day(text):
    """Canonical YYYY-MM-DD for "today" or a date in the URL. None if it is neither."""
    if text == "today":
        return digest_today()
    if not DIGEST_DAY.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _digest_link(day, today):
    """URL and label for a previous or next day link, or None if there is no such day."""
    if day is None:
        return None
    if day == today:
        return {"url": url_for("digest.digest", day="today"), "label": "Today"}
    return {"url": url_for("digest.digest", day=day), "label": date.fromisoformat(day).strftime("%a %d %b %Y")}


@bp.route("/digest/<day>", methods=["GET"])
def digest(day):
    # "/digest/today.txt" and "/digest/2026-12-21.txt" give plain text for the iOS Shortcut.
    as_text = day.endswith(".txt")
    if as_text:
        day = day[:-len(".txt")]
    resolved = _digest_day(day)
    if resolved is None:
        abort(404)
    # Only today's digest is created on request. Past days show what was stored, and
    # future days have no digest yet.
    today = digest_today()
    annotations = get_digest_annotations(resolved, create=resolved == today)
    if annotations is None:
        abort(404)

    flashback = get_digest_flashback(resolved, exclude=[a["id"] for a in annotations])
    flashback_label = flashback and (
        f"Flashback from {'same week ' if flashback['same_week'] else ''}"
        f"{flashback['years_ago']} year{'s' if flashback['years_ago'] > 1 else ''} ago"
    )

    day_label = date.fromisoformat(resolved).strftime("%A %d %B %Y")
    if as_text:
        lines = [day_label, ""]
        def add(annotation, number=None):
            lines.append(f"{number}. {annotation['text']}" if number else annotation["text"])
            chapter = f" · {annotation['chapter_name']}" if annotation["chapter_name"] else ""
            lines.extend([f"   {annotation['book_title']}{chapter}", ""])

        for number, annotation in enumerate(annotations, start=1):
            add(annotation, number)
        if not annotations:
            lines.extend(["No highlights to show yet.", ""])
        if flashback:
            lines.append(flashback_label)
            add(flashback)
        lines.append(url_for("digest.digest", day=resolved, _external=True))
        return Response("\n".join(lines) + "\n", mimetype="text/plain")

    previous_day, next_day = get_adjacent_digest_days(resolved, today)
    page = render_template(
        "digest.html",
        day_label=day_label,
        previous_link=_digest_link(previous_day, today),
        next_link=_digest_link(next_day, today),
        annotations=annotations,
        flashback=flashback,
        flashback_label=flashback_label,
        push_public_key=push.public_key(),
    )
    # The service worker reads this to keep the latest digest for when there is no connection.
    return page, {"X-Digest-Day": resolved}


def _json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("endpoint"), str):
        abort(400)
    return body


@bp.route("/push/subscribe", methods=["POST"])
def push_subscribe():
    body = _json_body()
    keys = body.get("keys")
    if not body["endpoint"].startswith("https://") or not isinstance(keys, dict):
        abort(400)
    if not all(isinstance(keys.get(name), str) for name in ("p256dh", "auth")):
        abort(400)
    push.add_subscription({
        "endpoint": body["endpoint"],
        "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
    })
    return "", 204


@bp.route("/push/unsubscribe", methods=["POST"])
def push_unsubscribe():
    push.remove_subscription(_json_body()["endpoint"])
    return "", 204


@bp.route("/push/test", methods=["POST"])
def push_test():
    subscription = push.get_subscription(_json_body()["endpoint"])
    if subscription is None:
        abort(404)
    day = digest_today()
    annotations = get_digest_annotations(day, create=True)
    message = push.digest_message(day, annotations) if annotations else {
        "title": "Capsule digest", "body": "No highlights to show yet.", "url": f"/digest/{day}",
    }
    if not push.send(subscription, message):
        abort(502)
    return "", 204
