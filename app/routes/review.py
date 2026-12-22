"""The due page and review sessions."""
import secrets
import time

from flask import Blueprint, abort, redirect, render_template, request, url_for

from app.listing import favorites_only_filter
from app.models.books import get_book_info
from app.models.reviewing import (
    DUE_PAGE_LIMIT,
    count_due,
    get_due_annotations,
    get_review_queue,
    get_review_walk,
    pick_review_ids,
)
from app.utils import NUMBER_SETTINGS, find_tag, load_state, read_setting


bp = Blueprint("review", __name__)


@bp.route("/due", methods=["GET"])
def due():
    total_due, annotations = get_due_annotations(favorites_only_filter())
    return render_template(
        "due.html",
        annotations=annotations,
        total_due=total_due,
        limit=DUE_PAGE_LIMIT,
    )


def _review_scope():
    """(address arguments, name, page) of the book or tag a review is drawn from. The
    general review has no name, and belongs to the due page."""
    if "tag" in request.args:
        asked = request.args["tag"]
        in_use = find_tag(load_state(), asked)
        # A session under way outlives its tag: removing it from the last one isn't an error.
        if not in_use and not ({"ids", "seed"} & request.args.keys()):
            abort(404)
        name = in_use or asked
        return {"tag": name}, name, url_for("tags.tag_page", name=name)
    book_id = request.args.get("book_id", type=int)
    if book_id is not None:
        book = get_book_info().get(book_id) or abort(404)
        return {"book_id": book_id}, book[0], url_for("library.book_annotations", book_id=book_id)
    return {}, None, url_for("review.due")


@bp.route("/review", methods=["GET"])
def review_session():
    """Highlights one at a time: up to "review_session_size" due ones, or with `all`, every one of a book
    or tag. The session is in the URL, so it stays the same across reloads and nothing
    is stored on the server."""
    scope, scope_name, scope_url = _review_scope()
    favorite_filter = favorites_only_filter()
    page = {"scope_name": scope_name, "scope_url": scope_url, "in_book": "book_id" in scope,
            "restart_url": url_for("review.review_session", **scope), "start_url": url_for("review.review_session", **scope)}
    if scope and request.args.get("all"):
        return _review_all(scope, favorite_filter, page)
    if "ids" not in request.args:
        picked = pick_review_ids(favorite_filter, None, read_setting("review_session_size"), **scope)
        if not picked:
            return render_template("review.html", annotation=None, total=0, **page)
        return redirect(url_for("review.review_session", **scope, ids=",".join(picked)))

    # Capped at the longest a session can be, not the length now set: changing that
    # mustn't cut one that is under way.
    ids = request.args["ids"].split(",")[:NUMBER_SETTINGS["review_session_size"][2]]
    queue = get_review_queue(ids)
    # Highlights archived or deleted since the start are passed over. Positions stay as
    # they were, so the count doesn't shift under the user.
    live = [position for position, annotation_id in enumerate(ids) if annotation_id in queue]
    at = max(request.args.get("at", 0, type=int), 0)
    current = next((position for position in live if position >= at), None)

    def step(position):
        if position is None:
            return None
        return url_for("review.review_session", **scope, ids=request.args["ids"], at=position)

    previous = max((p for p in live if p < (len(ids) if current is None else current)), default=None)
    if current is None:
        return render_template(
            "review.html", annotation=None, total=len(ids),
            marked=sum(not a["is_due"] for a in queue.values()),
            still_due=count_due(favorite_filter, **scope),
            previous_url=step(previous),
            **page,
        )
    return render_template(
        "review.html",
        annotation=queue[ids[current]],
        position=current + 1,
        total=len(ids),
        previous_url=step(previous),
        next_url=step(current + 1),
        **page,
    )


def _review_all(scope, favorite_filter, page):
    """Every highlight of a book or tag. Steps name the highlight they lead to (`at`),
    not a position, since the list isn't in the address to hold positions still."""
    seed = request.args.get("seed")
    since = request.args.get("since", type=float)
    page["restart_url"] = url_for("review.review_session", **scope, all=1)
    if seed is None or since is None:
        return redirect(url_for(
            "review.review_session", **scope, all=1, seed=secrets.token_hex(4), since=time.time()
        ))

    ids, key, marked = get_review_walk(favorite_filter, seed, since, **scope)
    at = request.args.get("at")
    if at == "end":
        current = None
    else:
        current = next((i for i in ids if at is None or key(i) >= key(at)), None)

    def step(annotation_id):
        if annotation_id is None:
            return None
        return url_for("review.review_session", **scope, all=1, seed=seed, since=since, at=annotation_id)

    position = len(ids) if current is None else ids.index(current)
    previous = ids[position - 1] if position > 0 else None
    if current is None:
        return render_template(
            "review.html", annotation=None, total=len(ids), marked=marked,
            still_due=count_due(favorite_filter, **scope), previous_url=step(previous), **page,
        )
    return render_template(
        "review.html",
        annotation=get_review_queue([current])[current],
        position=position + 1,
        total=len(ids),
        previous_url=step(previous),
        next_url=step(ids[position + 1] if position + 1 < len(ids) else "end"),
        **page,
    )
