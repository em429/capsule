import hashlib
import hmac
import io
import math
import os
import re
import secrets
import time
import sqlite3
from datetime import date
from itertools import groupby

from flask import Flask, Response, g, render_template, jsonify, abort, request, url_for, redirect, send_file, session, get_template_attribute
from werkzeug.exceptions import HTTPException
from werkzeug.security import safe_join
from config import Config
from app import context as book_context, export as exporting, freeform as freeform_store, login_limit, push, related as related_words
from app.migrate import migrate_row_ids
from app.models import (
    get_random_annotations,
    get_books_with_annotations,
    get_book_annotations,
    book_order,
    group_by_position,
    get_favorited_annotations,
    get_archived_annotations,
    get_freeform_annotations,
    get_focus_sequence,
    get_recent_books,
    check_library,
    get_flashback_annotations,
    get_highlights_with_notes,
    search_annotations,
    get_review_stats,
    get_reading_history,
    get_review_info,
    count_tagged,
    get_tag_counts,
    get_trash_items,
    count_awaiting_calibre,
    get_tagged_annotations,
    get_due_annotations,
    count_due,
    count_reviewable,
    get_review_walk,
    pick_review_ids,
    get_review_queue,
    get_adjacent_digest_days,
    get_digest_annotations,
    get_digest_flashback,
    get_highlight_source,
    get_saved_place,
    get_context_books,
    get_book_info,
    get_export_books,
    get_book_sections,
    get_related_annotations,
    DUE_PAGE_LIMIT,
    start_index_builder,
)
from app.review import BASE_INTERVAL_DAYS, MAX_INTERVAL_DAYS, MIN_WEIGHT, UNREAD_WEIGHT
from app.utils import MAX_TAG_LENGTH, add_tags, all_tags, clean_tags, delete_tag, find_tag, load_state, remove_tag, rename_tag, set_tags, read_tags, digest_today, exact_time, fold_text, forget_state, save_place, time_ago, toggle_archived, toggle_favorite, to_datetime, generate_calibre_url, undo_last_read, update_last_read, split_matches, read_setting, file_version, save_settings, parse_setting, NUMBER_SETTINGS, SETTINGS, VOCABULARY_TAG

PAGE_SIZE = 50  # highlights on each page of a long list
NOTE_LIMIT = 20000  # characters
TRASH_OLD_DAYS = 30
STATIC_MAX_AGE = 365 * 86400  # for a static file asked for by its current version

app = Flask(__name__)
app.config.from_object(Config)
app.jinja_env.filters["to_datetime"] = to_datetime
app.jinja_env.filters["time_ago"] = time_ago
app.jinja_env.filters["exact_time"] = exact_time
app.jinja_env.filters["generate_calibre_url"] = generate_calibre_url
app.jinja_env.filters["split_matches"] = split_matches
app.jinja_env.filters["split_shared"] = related_words.mark


# {path: (file_version, hash of its contents)}. Entries are only ever replaced whole.
_static_versions = {}


def static_version(filename):
    """A short hash of a static file's contents, or None if there is no such file."""
    path = safe_join(app.static_folder, filename)
    if path is None or not os.path.isfile(path):
        return None
    version = file_version(path)
    known = _static_versions.get(path)
    if known is None or known[0] != version:
        with open(path, "rb") as f:
            known = (version, hashlib.sha256(f.read()).hexdigest()[:12])
        _static_versions[path] = known
    return known[1]


@app.url_defaults
def version_static_urls(endpoint, values):
    """Every url_for of a static file names its contents, so it can be cached for long."""
    if endpoint == "static" and "filename" in values:
        version = static_version(values["filename"])
        if version:
            values.setdefault("v", version)


@app.after_request
def cache_versioned_static(response):
    # Only for the version that is really being sent: during a deploy, a page from one
    # release can ask the other for a file, which must not be kept under that address.
    asked = request.args.get("v")
    if request.endpoint == "static" and asked and response.status_code in (200, 304) \
            and asked == static_version(request.view_args["filename"]):
        response.cache_control.no_cache = None
        response.cache_control.public = True
        response.cache_control.max_age = STATIC_MAX_AGE
        response.cache_control.immutable = True
    return response


def csrf_token():
    """Per-session token. Pages embed it in a meta tag; POST requests must send it back."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


def has_context(book_id):
    """Whether a tap on this book's highlights can open the context view. Looked up once per request."""
    if "context_books" not in g:
        g.context_books = get_context_books()
    return book_id in g.context_books


app.jinja_env.globals["has_context"] = has_context


def known_tags():
    """Every tag in use, offered when typing one."""
    return all_tags(load_state())


app.jinja_env.globals["known_tags"] = known_tags
app.jinja_env.globals["setting"] = read_setting


def book_info(book_id):
    """(title, authors) of a highlight's book, for its share image. Looked up once per request."""
    if "book_info" not in g:
        g.book_info = get_book_info()
    return g.book_info[book_id]


app.jinja_env.globals["book_info"] = book_info


# Pages listed under another page's navigation link.
NAV_SECTIONS = {"book_annotations": "books_list", "freeform_edit": "freeform", "review_session": "due", "tag_page": "tags",
                "rename_tag_route": "tags", "delete_tag_route": "tags"}


def nav_section():
    """The endpoint of the navigation link to mark on this page, or None."""
    if request.endpoint == "focused_view":
        if request.args.get("archived", type=int):
            return "archived"
        return "books_list" if request.args.get("book_id", type=int) else None
    if request.endpoint == "review_session" and "tag" in request.args:
        return "tags"
    if request.endpoint == "review_session" and "book_id" in request.args:
        return "books_list"
    return NAV_SECTIONS.get(request.endpoint, request.endpoint)


app.jinja_env.globals["nav_section"] = nav_section


def _credentials_ok(given_user, given_pass):
    password = app.config["AUTH_PASSWORD"]
    user_ok = hmac.compare_digest(given_user.encode(), app.config["AUTH_USERNAME"].encode())
    pass_ok = hmac.compare_digest(given_pass.encode(), password.encode())
    return user_ok and pass_ok


def _login_stamp():
    """What a logged-in session holds. It changes with the username or password, which ends
    every older session. Keyed with SECRET_KEY because whoever has the cookie can read it,
    and a plain hash of the password could be guessed from it offline."""
    credentials = f"{app.config['AUTH_USERNAME']}\0{app.config['AUTH_PASSWORD']}"
    return hmac.new(app.config["SECRET_KEY"].encode(), credentials.encode(), hashlib.sha256).hexdigest()


def logged_in():
    """Whether this browser's session comes from the login form, with the current password."""
    return hmac.compare_digest(session.get("login", ""), _login_stamp())


app.jinja_env.globals["logged_in"] = logged_in


@app.before_request
def require_login():
    """Login for every page except static files (icons, manifest, CSS, JS) and /healthz.

    Browsers get a login form that sets a long-lived session cookie. That is what
    lets the home-screen app stay logged in and lets Passwords autofill the form.
    Scripts (the iOS Shortcut, tests) send HTTP basic auth on each request instead.
    Registered before the CSRF check, so it runs first.
    """
    if not app.config.get("AUTH_PASSWORD"):
        app.logger.error("AUTH_PASSWORD is not set; refusing request")
        abort(503)
    if request.endpoint in ("static", "login", "service_worker", "health"):
        return None  # the login view checks its own form; the others are public
    if logged_in():
        return None
    auth = request.authorization
    if auth and auth.type == "basic":
        address = login_limit.client_address()
        wait = login_limit.seconds_blocked(address)
        if wait:
            return Response("Too many wrong passwords", 429, {"Retry-After": str(wait)})
        if _credentials_ok(auth.username or "", auth.password or ""):
            return None
        login_limit.record_failure(address)
    if request.method == "GET" and "text/html" in request.headers.get("Accept", ""):
        return redirect(url_for("login", next=request.full_path.rstrip("?")))
    return Response(
        "Login required", 401, {"WWW-Authenticate": 'Basic realm="Capsule"'}
    )


@app.route("/healthz")
def health():
    """For Fly's health check, which has no login. Says nothing about the library."""
    try:
        check_library()
    except sqlite3.Error:
        app.logger.exception("health check: can't read the library")
        return Response("library unreadable", 503, mimetype="text/plain")
    return Response("ok", mimetype="text/plain")


@app.errorhandler(HTTPException)
def error_page(error):
    """Our own page for browsers, with a way back: the home-screen app has no back button.
    Scripts and fetches keep the plain response."""
    if "text/html" not in request.headers.get("Accept", ""):
        return error
    return render_template("error.html", code=error.code, name=error.name), error.code


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", next=request.args.get("next", "/"), error=None)

    address = login_limit.client_address()
    wait = login_limit.seconds_blocked(address)
    if wait:
        minutes = math.ceil(wait / 60)
        error = f"Too many wrong passwords. Try again in {minutes} minute{'' if minutes == 1 else 's'}."
        page = render_template("login.html", next=request.form.get("next", "/"), error=error)
        return page, 429, {"Retry-After": str(wait)}
    if not _credentials_ok(request.form.get("username", ""), request.form.get("password", "")):
        login_limit.record_failure(address)
        return render_template(
            "login.html", next=request.form.get("next", "/"), error="Wrong username or password."
        ), 401
    session["login"] = _login_stamp()
    session.permanent = True
    # Only follow in-app paths, so the login form can't redirect to another site.
    target = request.form.get("next", "/")
    # Browsers drop tabs and line breaks from an address, so "/\t/host" would mean "//host".
    if not target.startswith("/") or target.startswith("//") or "\\" in target or not target.isprintable():
        target = "/"
    return redirect(target)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.before_request
def check_csrf_token():
    if request.method != "POST":
        return
    # Compare bytes: compare_digest raises TypeError on non-ASCII str, which would be a 500.
    # The login form sends the token as a field, since it can't set headers.
    sent = (request.headers.get("X-CSRFToken") or request.form.get("csrf_token", "")).encode()
    expected = session.get("csrf_token", "").encode()
    if not expected or not hmac.compare_digest(sent, expected):
        abort(403)


@app.before_request
def migrate_state():
    migrate_row_ids()


# The filter menu's choice is kept in the address of the page it was made on, so it
# stays there and doesn't follow to the other pages.
PAGE_FILTERS = {"fav": {"yes": True, "no": False}, "read": {"read": True, "unread": False}}


def page_filters():
    """(favorite_filter, read_filter) from the page's address. None means off."""
    return tuple(values.get(request.args.get(name)) for name, values in PAGE_FILTERS.items())


def filter_args():
    """The filters in the page's address, for links that stay on the page."""
    return {
        name: request.args[name]
        for name, values in PAGE_FILTERS.items()
        if request.args.get(name) in values
    }


def url_without_filters():
    """This page with its filters off, from the first page of results."""
    kept = {k: v for k, v in request.args.items() if k not in PAGE_FILTERS and k != "page"}
    return url_for(request.endpoint, **request.view_args, **kept)


app.jinja_env.globals["filter_args"] = filter_args
app.jinja_env.globals["url_without_filters"] = url_without_filters


def page_url(number):
    """This page of a long list, at another of its page numbers."""
    # url_for reads names starting with "_" as its own options.
    kept = {k: v for k, v in request.args.items() if v and not k.startswith("_") and k != "endpoint"}
    return url_for(request.endpoint, **{**kept, **request.view_args, "page": number})


app.jinja_env.globals["page_url"] = page_url


def paged(items):
    """(the items on the page the address asks for, {page, page_count}). Paged after the
    filters and sorting, so every page but the last is full."""
    page_count = max(1, math.ceil(len(items) / PAGE_SIZE))
    page = min(max(request.args.get("page", 1, type=int), 1), page_count)
    start = (page - 1) * PAGE_SIZE
    return items[start:start + PAGE_SIZE], {"page": page, "page_count": page_count}


def paged_books(books):
    """paged() for highlights grouped by book. A book that runs over a page break is
    headed on both pages."""
    shown, pages = paged([(book_id, a) for book_id, book in books.items() for a in book["annotations"]])
    on_page = {}
    for book_id, annotation in shown:
        on_page.setdefault(book_id, {**books[book_id], "annotations": []})["annotations"].append(annotation)
    return on_page, pages


def favorites_only_filter():
    """The favorite filter set by the star in the navigation bar."""
    return True if session.get("favorites_only") else None


def listing_filters():
    """page_filters() for the pages the star narrows too. It wins over the menu's
    favorite filter, so the two can't combine into a page that is always empty."""
    favorite_filter, read_filter = page_filters()
    return favorites_only_filter() or favorite_filter, read_filter


@app.route("/", methods=["GET"])
def index():
    annotations = get_random_annotations(*listing_filters())
    return render_template("index.html", annotations=annotations)


@app.route("/books", methods=["GET"])
def books_list():
    # "Books" and "Other items" share the list at the bottom; ?show=other picks the second.
    show = "other" if request.args.get("show") == "other" else "book"
    books = [b for b in get_books_with_annotations() if b["kind"] == show]
    recent_books = get_recent_books()
    flashback_data = get_flashback_annotations(favorites_only_filter())
    return render_template(
        "books.html",
        recent_books=recent_books,
        books=books,
        show=show,
        flashback_data=flashback_data
    )


@app.route("/book/<int(signed=True):book_id>", methods=["GET"])
def book_annotations(book_id):
    book_data = get_book_annotations(book_id, *listing_filters())
    if book_data is None:
        abort(404)
    # ?sort=position lists the highlights as they come in the book. Offered only
    # when something on the page has a position to sort by.
    groups = group_by_position(book_data["annotations"])
    sortable = groups is not None
    by_position = sortable and request.args.get("sort") == "position"
    if not by_position:
        groups = [("", book_data["annotations"])]
    shown, pages = paged([(heading, a) for heading, annotations in groups for a in annotations])
    groups = [(heading, [a for _, a in run]) for heading, run in groupby(shown, key=lambda item: item[0])]
    return render_template(
        "book.html", book_data=book_data, groups=groups, sortable=sortable, by_position=by_position,
        **pages,
        review_counts=count_reviewable(favorites_only_filter(), book_id=book_id),
    )


def _reject_row_id(annotation_id):
    # A page opened before the move to annot_id still posts row ids. Storing one would
    # let the migration attach it to whichever highlight has that row now.
    if annotation_id.isdigit():
        abort(404)


@app.route("/toggle_favorite/<annotation_id>", methods=["POST"])
def toggle_favorite_route(annotation_id):
    _reject_row_id(annotation_id)
    # Return the state the server actually stored, so a page open in two tabs
    # doesn't flip its button to the wrong value.
    return jsonify({"success": True, "is_favorite": toggle_favorite(annotation_id)})


@app.route("/toggle_archived/<annotation_id>", methods=["POST"])
def toggle_archived_route(annotation_id):
    _reject_row_id(annotation_id)
    return jsonify({"success": True, "is_archived": toggle_archived(annotation_id)})


@app.route("/update_last_read/<annotation_id>", methods=["POST"])
def update_last_read_route(annotation_id):
    _reject_row_id(annotation_id)
    new_timestamp = update_last_read(annotation_id)
    # Format on the server so the displayed time matches the one rendered into the page.
    return jsonify({
        "success": True,
        "new_timestamp": new_timestamp,
        "display": time_ago(new_timestamp),
        "title": exact_time(new_timestamp),
    })


@app.route("/undo_last_read/<annotation_id>", methods=["POST"])
def undo_last_read_route(annotation_id):
    _reject_row_id(annotation_id)
    # The page names the mark it made, so a stale tab can't undo a newer one.
    marked_at = request.form.get("marked_at", type=float)
    if marked_at is None:
        abort(400)
    undone, last_read = undo_last_read(annotation_id, marked_at)
    if not undone:
        abort(409)
    return jsonify({
        "success": True,
        "last_read": last_read,
        "display": time_ago(last_read) if last_read else None,
        "title": exact_time(last_read) if last_read else None,
    })


def _tag_row(annotation_id, tags):
    """The answer to a tag change: the card's tag row as it now is, and every tag in use."""
    html = render_template("components/tags.html", tags=tags)
    return jsonify({"success": True, "html": html, "known_tags": known_tags()})


@app.route("/tags/add/<annotation_id>", methods=["POST"])
def add_tags_route(annotation_id):
    _reject_row_id(annotation_id)
    names = clean_tags(request.form.get("tags", ""))
    if not names or any(len(name) > MAX_TAG_LENGTH for name in names):
        abort(400)
    return _tag_row(annotation_id, add_tags(annotation_id, names))


@app.route("/tags/remove/<annotation_id>", methods=["POST"])
def remove_tag_route(annotation_id):
    _reject_row_id(annotation_id)
    return _tag_row(annotation_id, remove_tag(annotation_id, request.form.get("tag", "")))


@app.route("/tags", methods=["GET"])
def tags():
    return render_template("tags.html", tag_counts=get_tag_counts())


@app.route("/tag", methods=["GET"])
def tag_page():
    # The name is a query parameter, since a tag may hold "/" or be "..".
    asked = request.args.get("name", "")
    name, books = get_tagged_annotations(asked, favorites_only_filter())
    shown, pages = paged_books(books)
    return render_template(
        "tag.html", name=name or asked, in_use=name is not None, books=shown, all_books=books, **pages,
        review_counts=count_reviewable(favorites_only_filter(), tag=name) if name else (0, 0),
    )


def _tag_in_use(name):
    """The tag `name` means, as written. 404 if nothing has it."""
    return find_tag(load_state(), name) or abort(404)


def _tag_confirm(name, new_name=None):
    """Asks before a change to a tag that can't be taken back: deleting it, or with
    `new_name`, merging it into that one."""
    total, archived = count_tagged(name)
    return render_template(
        "tag_confirm.html", name=name, new_name=new_name, total=total, archived=archived,
        new_total=count_tagged(new_name)[0] if new_name else None,
    )


@app.route("/tag/rename", methods=["POST"])
def rename_tag_route():
    name = _tag_in_use(request.form.get("name", ""))
    names = clean_tags(request.form.get("new_name", ""))
    if len(names) != 1 or len(names[0]) > MAX_TAG_LENGTH:
        abort(400)
    target = find_tag(load_state(), names[0])
    if target and target != name and not request.form.get("merge"):
        return _tag_confirm(name, new_name=target)
    return redirect(url_for("tag_page", name=rename_tag(name, names[0])))


@app.route("/tag/delete", methods=["GET", "POST"])
def delete_tag_route():
    # A page of its own rather than a browser prompt, so the count is current.
    name = _tag_in_use(request.values.get("name", ""))
    if request.method == "GET":
        return _tag_confirm(name)
    delete_tag(name)
    return redirect(url_for("tags"))


@app.route("/note/<annotation_id>", methods=["POST"])
def save_note(annotation_id):
    """Add, edit or (with an empty note) remove a highlight's note. Kept in Capsule."""
    note = request.form.get("note")
    if note is None:
        abort(400)
    note = note.replace("\r\n", "\n").strip()
    if len(note) > NOTE_LIMIT:
        abort(400)
    highlight = get_highlight_source(annotation_id)
    if highlight is None:
        abort(404)
    if highlight["book_id"] < 0:
        freeform_store.set_note(annotation_id, note)
    else:
        freeform_store.save_note_edit(annotation_id, note, highlight["calibre_note"])
    # The card's new notes, so the page can change in place: a reload would draw
    # other highlights on the front page.
    saved = get_highlight_source(annotation_id)
    return jsonify({
        "success": True,
        "html": get_template_attribute("macros.html", "note_block")(saved),
        "note": saved["notes"] or "",
    })


@app.route("/favorites", methods=["GET"])
def favorites():
    books = get_favorited_annotations()
    shown, pages = paged_books(books)
    return render_template("favorites.html", favorited_annotations=shown, all_books=books, **pages)


@app.route("/archived", methods=["GET"])
def archived():
    shown, pages = paged_books(get_archived_annotations())
    return render_template("archived.html", archived_annotations=shown, **pages)


def _freeform_form():
    """The submitted add/edit fields, and what is wrong with them (or None)."""
    values = {
        name: request.form.get(name, "").replace("\r\n", "\n").strip()
        for name in ("kind", "title", "text", "notes", "tags")
    }
    if values["kind"] not in freeform_store.KINDS:
        return values, "Pick a type."
    if not values["title"] or not values["text"]:
        return values, "A title and some text are required."
    if len(values["title"]) > 500 or len(values["text"]) > 20000 or len(values["notes"]) > NOTE_LIMIT:
        return values, "That is too long."
    if any(len(name) > MAX_TAG_LENGTH for name in clean_tags(values["tags"])):
        return values, f"A tag can be at most {MAX_TAG_LENGTH} characters."
    return values, None


def _freeform_page(template, values, error):
    collections = get_freeform_annotations()
    listed = get_freeform_annotations(favorites_only_filter())
    return render_template(
        template,
        collections=listed,
        titles=sorted({c["book_title"] for c in collections.values()}),
        kinds=freeform_store.KINDS,
        values=values,
        error=error,
    ), 400 if error else 200


def _tag_vocabulary(highlight_id, title):
    """A highlight saved to the Vocabulary collection gets the tag of the same name."""
    if fold_text(title) == VOCABULARY_TAG:
        add_tags(highlight_id, [VOCABULARY_TAG])


@app.route("/freeform", methods=["GET", "POST"])
def freeform():
    if request.method == "GET":
        kept = {name: request.args.get(name, "") for name in ("kind", "title")}
        return _freeform_page("freeform.html", kept, None)
    values, error = _freeform_form()
    if error:
        return _freeform_page("freeform.html", values, error)
    tags = clean_tags(values.pop("tags"))
    highlight_id = freeform_store.add_highlight(**values)
    if tags:
        add_tags(highlight_id, tags)
    _tag_vocabulary(highlight_id, values["title"])
    # Keep the type and title filled in, for the next passage from the same source.
    return redirect(url_for("freeform", kind=values["kind"], title=values["title"]))


@app.route("/freeform/<highlight_id>/edit", methods=["GET", "POST"])
def freeform_edit(highlight_id):
    stored = freeform_store.get_highlight(highlight_id)
    if stored is None:
        abort(404)
    if request.method == "GET":
        stored["tags"] = ", ".join(read_tags(load_state(), highlight_id))
        return _freeform_page("freeform_edit.html", stored, None)
    values, error = _freeform_form()
    if error:
        return _freeform_page("freeform_edit.html", values, error)
    tags = clean_tags(values.pop("tags"))
    freeform_store.update_highlight(highlight_id, **values)
    # A request without the field leaves the tags alone; an empty field removes them.
    if "tags" in request.form:
        set_tags(highlight_id, tags)
    _tag_vocabulary(highlight_id, values["title"])
    return redirect(url_for("freeform"))


@app.route("/freeform/<highlight_id>/delete", methods=["POST"])
def freeform_delete(highlight_id):
    if freeform_store.get_highlight(highlight_id) is None:
        abort(404)
    freeform_store.trash_highlight(highlight_id)
    return redirect(url_for("freeform"))


def _trashed_before(items, cutoff):
    return [item for item in items if item["deleted_at"] < cutoff]


def _old_summary(items):
    """What the "delete old" button would remove, in words, such as "3 highlights" and
    "2 books"."""
    def count(number, noun):
        return f"{number} {noun}{'' if number == 1 else 's'}"

    places = [
        count(len(ids), noun)
        for kind, noun in (("book", "book"), ("other", "other item"))
        if (ids := {item["book_id"] for item in items if item["kind"] == kind})
    ]
    return count(len(items), "highlight"), " and ".join(places)


@app.route("/trash", methods=["GET"])
def trash():
    items = get_trash_items()
    # The cutoff goes with the form, so that no more is deleted than was counted here.
    cutoff = time.time() - TRASH_OLD_DAYS * 86400
    old = _trashed_before(items, cutoff)
    return render_template(
        "trash.html", items=items, kinds=freeform_store.KINDS, cutoff=cutoff, days=TRASH_OLD_DAYS,
        old=_old_summary(old) if old else None,
        old_in_calibre=sum(item["book_id"] > 0 for item in old), awaiting=count_awaiting_calibre(),
    )


def _delete_for_good(highlight_ids):
    gone = freeform_store.delete_trashed(highlight_ids)
    forget_state(gone)
    return gone


@app.route("/trash/add/<annotation_id>", methods=["POST"])
def trash_add(annotation_id):
    """Put any highlight in the trash, from its card."""
    _reject_row_id(annotation_id)
    highlight = get_highlight_source(annotation_id)
    if highlight is None:
        abort(404)
    if highlight["book_id"] < 0:
        freeform_store.trash_highlight(annotation_id)
    else:
        freeform_store.trash_calibre_highlight(annotation_id)
    return jsonify({"success": True})


@app.route("/trash/<highlight_id>/restore", methods=["POST"])
def trash_restore(highlight_id):
    if not freeform_store.restore_highlight(highlight_id):
        abort(404)
    return redirect(url_for("trash"))


@app.route("/trash/<highlight_id>/delete", methods=["POST"])
def trash_delete(highlight_id):
    if not _delete_for_good([highlight_id]):
        abort(404)
    return redirect(url_for("trash"))


@app.route("/trash/delete_old", methods=["POST"])
def trash_delete_old():
    before = request.form.get("before", type=float)
    if before is None or not math.isfinite(before):
        abort(400)
    before = min(before, time.time() - TRASH_OLD_DAYS * 86400)
    old = _trashed_before(get_trash_items(), before)
    _delete_for_good([item["id"] for item in old])
    return redirect(url_for("trash"))


def _position(annotations, requested, one_book):
    """Where `requested` belongs in the list focused view steps through: the order of
    the book for one book, newest first for all of them."""
    if one_book:
        return sum(book_order(a) <= book_order(requested) for a in annotations)
    return sum(a["timestamp"] > requested["timestamp"] for a in annotations)


def _excerpt(annotation, earlier, later):
    """`annotation`, from get_highlight_source, in the surrounding text of its book.
    `problem` says why there is none."""
    view = {"paragraphs": [], "has_before": False, "has_after": False,
            "approximate": False, "problem": None}
    sections = get_book_sections(annotation["book_id"], annotation["format"])
    if annotation["book_id"] < 0:
        view["problem"] = "Context is only available for highlights from books in your Calibre library."
    elif not sections:
        view["problem"] = "This book's text hasn't been extracted yet. Deploy again, or run tools.extract_context."
    else:
        first, more = read_setting("context_chars"), read_setting("context_more_chars")
        found = book_context.locate(
            sections, annotation["text"], annotation["spine_index"], annotation["start_cfi"]
        )
        if found is None:
            view["problem"] = "Couldn't find this passage in the book's text. The file may have changed."
        else:
            view["paragraphs"], view["has_before"], view["has_after"] = book_context.excerpt(
                found,
                before=first + earlier * more,
                after=first + later * more,
            )
            view["approximate"] = not found["exact"]
    return view


@app.route("/focused", methods=["GET"])
def focused_view():
    book_id = request.args.get("book_id", type=int)
    annotation_id = request.args.get("annotation_id")
    index = request.args.get("index", 0, type=int)
    # archived=1 (from the archived page) steps through archived highlights only.
    # None keeps it out of the URLs otherwise.
    archived = 1 if request.args.get("archived", type=int) else None
    # context=1 shows the highlight inside the text of its book. The arrows keep it.
    context = 1 if request.args.get("context", type=int) else None
    # Entering the view turns "favorites only" off. Links within it carry stay=1, so it
    # can be turned on there. The archive is never narrowed, and leaves it alone.
    if not archived and not request.args.get("stay"):
        session.pop("favorites_only", None)
    favorite_filter = None if archived else favorites_only_filter()
    # near=<id> starts at that highlight, or where it would be if it isn't in the list.
    near = request.args.get("near")

    if archived:
        books = get_archived_annotations()
        if book_id:
            book = books.get(book_id, {"book_title": "this book", "annotations": []})
            annotations, book_title = book["annotations"], book["book_title"]
        else:
            annotations = [a for book in books.values() for a in book["annotations"]]
            book_title = "All Books"
    elif book_id:
        book_data = get_book_annotations(book_id, favorite_filter)
        if book_data is None:
            abort(404)
        annotations = book_data["annotations"]
        book_title = book_data["book_title"]
    else:
        annotations = get_focus_sequence(favorite_filter)  # ids only, see below
        book_title = "All Books"
    # One book is stepped through as it reads; all books, newest first.
    if book_id:
        annotations = sorted(annotations, key=book_order)

    if annotation_id:
        index = next((i for i, a in enumerate(annotations) if a["id"] == annotation_id), None)
        if index is None:
            # Asked for by name, so shown even if the archive leaves it out.
            requested = get_highlight_source(annotation_id)
            if requested is None:
                abort(404)
            index = _position(annotations, requested, one_book=bool(book_id))
            annotations = [*annotations[:index], requested, *annotations[index:]]
    elif near:
        index = next((i for i, a in enumerate(annotations) if a["id"] == near), None)
        if index is None:
            source = get_highlight_source(near)
            index = _position(annotations, source, one_book=bool(book_id)) if source else 0
    elif book_id and not archived and "index" not in request.args:
        # A book opens where stepping through it last stopped.
        saved = get_saved_place(book_id)
        if saved:
            index = next((i for i, a in enumerate(annotations) if a["id"] == saved["id"]), None)
            if index is None:
                index = _position(annotations, saved, one_book=True)  # the one after it

    def star_next(highlight):
        """Where pressing the star leads: this view again, at the same place."""
        if archived:
            return None
        return url_for("focused_view", book_id=book_id, near=highlight, context=context, stay=1)

    if not annotations:
        return render_template(
            "focused_empty.html", book_title=book_title, archived=archived, star_next=star_next(near),
        )

    total = len(annotations)
    index = max(0, min(index, total - 1))
    current_annotation = annotations[index]
    if "text" not in current_annotation:  # from get_focus_sequence
        current_annotation = get_highlight_source(current_annotation["id"])

    # Only stepping moves the place in a book: a glance at one highlight, from a search
    # result or a related passage, leaves it where it was.
    keeps_place = bool(book_id) and not archived
    if keeps_place and request.args.get("moved") and current_annotation["book_id"] == book_id:
        save_place(current_annotation["id"])

    # The arrows name highlights, not positions: a position shifts when a highlight
    # leaves the list, or when the one on screen was never part of it.
    steps = {"first": 0, "prev": max(index - 1, 0), "next": min(index + 1, total - 1), "last": total - 1}
    arrows = {
        name: url_for("focused_view", book_id=book_id, archived=archived,
                      annotation_id=annotations[step]["id"], context=context,
                      moved=1 if keeps_place else None, stay=1)
        for name, step in steps.items()
    }

    excerpt = None
    if context:
        # How many times each side has been widened.
        steps_out = {side: max(0, min(request.args.get(side, 0, type=int), book_context.MAX_MORE))
                     for side in ("earlier", "later")}
        excerpt = _excerpt(get_highlight_source(current_annotation["id"]), **steps_out)
        here = {"book_id": book_id, "archived": archived, "annotation_id": current_annotation["id"], "stay": 1}
        excerpt["hide_url"] = url_for("focused_view", **here)
        for side, has_side in (("earlier", "has_before"), ("later", "has_after")):
            wider = {name: n or None for name, n in steps_out.items()}
            wider[side] = steps_out[side] + 1
            excerpt[f"{side}_url"] = (
                url_for("focused_view", **here, context=1, **wider)
                if excerpt[has_side] and steps_out[side] < book_context.MAX_MORE else None
            )

    related = get_related_annotations(current_annotation["id"], favorite_filter)

    return render_template(
        "focused.html",
        related=related,
        # The highlight in focus colors the words it shares as the cards do.
        word_colors=related[0]["word_colors"] if related else {},
        star_next=star_next(current_annotation["id"]),
        annotation=current_annotation,
        review=get_review_info(current_annotation["id"]),
        index=index,
        total=total,
        arrows=arrows,
        excerpt=excerpt,
        context=context,
        book_id=book_id,
        book_title=book_title,
        archived=archived,
    )


@app.route("/focus/<annotation_id>", methods=["GET"])
def focus_annotation(annotation_id):
    book_id = request.args.get("book_id", type=int)
    archived = request.args.get("archived", type=int)
    stay = request.args.get("stay", type=int)
    return redirect(
        url_for("focused_view", book_id=book_id, annotation_id=annotation_id, archived=archived, stay=stay)
    )


@app.route("/highlights_with_notes", methods=["GET"])
def highlights_with_notes():
    shown, pages = paged_books(get_highlights_with_notes(*listing_filters()))
    return render_template("highlights_with_notes.html", annotations=shown, **pages)


@app.route("/due", methods=["GET"])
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
        return {"tag": name}, name, url_for("tag_page", name=name)
    book_id = request.args.get("book_id", type=int)
    if book_id is not None:
        book = get_book_info().get(book_id) or abort(404)
        return {"book_id": book_id}, book[0], url_for("book_annotations", book_id=book_id)
    return {}, None, url_for("due")


@app.route("/review", methods=["GET"])
def review_session():
    """Highlights one at a time: up to "review_session_size" due ones, or with `all`, every one of a book
    or tag. The session is in the URL, so it stays the same across reloads and nothing
    is stored on the server."""
    scope, scope_name, scope_url = _review_scope()
    favorite_filter = favorites_only_filter()
    page = {"scope_name": scope_name, "scope_url": scope_url, "in_book": "book_id" in scope,
            "restart_url": url_for("review_session", **scope), "start_url": url_for("review_session", **scope)}
    if scope and request.args.get("all"):
        return _review_all(scope, favorite_filter, page)
    if "ids" not in request.args:
        picked = pick_review_ids(favorite_filter, None, read_setting("review_session_size"), **scope)
        if not picked:
            return render_template("review.html", annotation=None, total=0, **page)
        return redirect(url_for("review_session", **scope, ids=",".join(picked)))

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
        return url_for("review_session", **scope, ids=request.args["ids"], at=position)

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
    page["restart_url"] = url_for("review_session", **scope, all=1)
    if seed is None or since is None:
        return redirect(url_for(
            "review_session", **scope, all=1, seed=secrets.token_hex(4), since=time.time()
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
        return url_for("review_session", **scope, all=1, seed=seed, since=since, at=annotation_id)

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
        return {"url": url_for("digest", day="today"), "label": "Today"}
    return {"url": url_for("digest", day=day), "label": date.fromisoformat(day).strftime("%a %d %b %Y")}


@app.route("/digest/<day>", methods=["GET"])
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
        lines.append(url_for("digest", day=resolved, _external=True))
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


@app.route("/sw.js", methods=["GET"])
def service_worker():
    # Served from the root: a worker under /static/ could only control /static/ pages.
    response = app.send_static_file("js/sw.js")
    response.headers["Cache-Control"] = "no-cache"
    return response


def _json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("endpoint"), str):
        abort(400)
    return body


@app.route("/push/subscribe", methods=["POST"])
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


@app.route("/push/unsubscribe", methods=["POST"])
def push_unsubscribe():
    push.remove_subscription(_json_body()["endpoint"])
    return "", 204


@app.route("/push/test", methods=["POST"])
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


@app.route("/stats", methods=["GET"])
def stats():
    # Unfiltered on purpose: the page describes the whole library.
    return render_template(
        "stats.html",
        vocabulary_tag=VOCABULARY_TAG,
        stats=get_review_stats(),
        history=get_reading_history(),
        base_interval=BASE_INTERVAL_DAYS,
        max_interval=MAX_INTERVAL_DAYS,
        unread_weight=UNREAD_WEIGHT,
        min_weight=MIN_WEIGHT,
    )


EXPORT_FORMATS = {"md": "text/markdown", "json": "application/json"}


@app.route("/export", methods=["GET"])
def export():
    """A file of every highlight, or with book_id or tag, of that book's or tag's."""
    extension = request.args.get("format")
    if extension not in EXPORT_FORMATS:
        abort(400)
    book_id = request.args.get("book_id", type=int)
    tag = request.args.get("tag")
    books = get_export_books(book_id, tag)
    if not books and (book_id is not None or tag is not None):
        abort(404)
    zone, now = app.config["DIGEST_TIMEZONE"], time.time()
    if extension == "json":
        content = exporting.to_json(books, zone, now)
    else:
        content = exporting.to_markdown(books, zone)
    about = tag or (books[0]["title"] if book_id is not None else "")
    return send_file(
        io.BytesIO(content.encode()), mimetype=EXPORT_FORMATS[extension], as_attachment=True,
        download_name=exporting.filename(extension, about, now, zone),
    )


def _settings_page(values, error=None):
    return render_template(
        "settings.html", values=values, limits=NUMBER_SETTINGS, error=error,
        saved=request.args.get("saved"),
    ), 400 if error else 200


@app.route("/settings", methods=["GET", "POST"])
def settings():
    current = {name: read_setting(name) for name in SETTINGS}
    if request.method == "GET":
        return _settings_page(current)
    typed = {name: request.form[name] for name in SETTINGS if name in request.form}
    values = {name: parse_setting(name, text) for name, text in typed.items()}
    if None in values.values():
        return _settings_page(
            {**current, **typed}, "Nothing was saved. Check that each value is within its limits."
        )
    save_settings(values)
    return redirect(url_for("settings", saved=1))


@app.route("/search", methods=["GET"])
def search():
    query = request.args.get("q", "").strip()[:200]
    book_title = request.args.get("book", "").strip()[:200]
    match_authors = request.args.get("authors") == "1"

    books = get_books_with_annotations()
    book_id = None
    if book_title:
        # Titles come from the autocomplete list, or are typed, perhaps without accents.
        # The exact title wins over one that only matches once accents are dropped.
        matches = [b for b in books if fold_text(b["book_title"]) == fold_text(book_title)]
        exact = [b for b in matches if b["book_title"].casefold() == book_title.casefold()]
        book_id = next((b["book_id"] for b in exact + matches), None)

    searched = bool(query or book_title)
    book_not_found = bool(book_title) and book_id is None
    results = []
    if searched and not book_not_found:
        results = search_annotations(query, book_id, *listing_filters(), match_authors)

    shown, pages = paged(results)

    return render_template(
        "search.html",
        query=query,
        book_title=book_title,
        match_authors=match_authors,
        books=books,
        searched=searched,
        book_not_found=book_not_found,
        results=shown,
        result_count=len(results),
        **pages,
    )


@app.route("/favorites_only", methods=["POST"])
def favorites_only():
    if request.form.get("on") == "1":
        session["favorites_only"] = True
    else:
        session.pop("favorites_only", None)
    return "", 204


if app.config["PUSH_SCHEDULER"]:
    push.start_scheduler(app)
if app.config["BACKGROUND_INDEX"]:
    start_index_builder(app)
