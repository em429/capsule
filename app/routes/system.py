"""The health check, error pages and the service worker."""
import sqlite3

from flask import Blueprint, Response, current_app, render_template, request
from werkzeug.exceptions import HTTPException

from app.models.db import check_library


bp = Blueprint("system", __name__)


@bp.route("/healthz")
def health():
    """For Fly's health check, which has no login. Says nothing about the library."""
    try:
        check_library()
    except sqlite3.Error:
        current_app.logger.exception("health check: can't read the library")
        return Response("library unreadable", 503, mimetype="text/plain")
    return Response("ok", mimetype="text/plain")


@bp.app_errorhandler(HTTPException)
def error_page(error):
    """Our own page for browsers, with a way back: the home-screen app has no back button.
    Scripts and fetches keep the plain response."""
    if "text/html" not in request.headers.get("Accept", ""):
        return error
    return render_template("error.html", code=error.code, name=error.name), error.code


@bp.route("/sw.js", methods=["GET"])
def service_worker():
    # Served from the root: a worker under /static/ could only control /static/ pages.
    response = current_app.send_static_file("js/sw.js")
    response.headers["Cache-Control"] = "no-cache"
    return response
