"""Logging in and out, and the checks made before every request."""
import hashlib
import hmac
import math
import secrets

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app import login_limit


bp = Blueprint("auth", __name__)


def _credentials_ok(given_user, given_pass):
    password = current_app.config["AUTH_PASSWORD"]
    user_ok = hmac.compare_digest(given_user.encode(), current_app.config["AUTH_USERNAME"].encode())
    pass_ok = hmac.compare_digest(given_pass.encode(), password.encode())
    return user_ok and pass_ok


def _login_stamp():
    """What a logged-in session holds. It changes with the username or password, which ends
    every older session. Keyed with SECRET_KEY because whoever has the cookie can read it,
    and a plain hash of the password could be guessed from it offline."""
    credentials = f"{current_app.config['AUTH_USERNAME']}\0{current_app.config['AUTH_PASSWORD']}"
    return hmac.new(current_app.config["SECRET_KEY"].encode(), credentials.encode(), hashlib.sha256).hexdigest()


def logged_in():
    """Whether this browser's session comes from the login form, with the current password."""
    return hmac.compare_digest(session.get("login", ""), _login_stamp())


def csrf_token():
    """Per-session token. Pages embed it in a meta tag; POST requests must send it back."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@bp.before_app_request
def require_login():
    """Login for every page except static files (icons, manifest, CSS, JS) and /healthz.

    Browsers get a login form that sets a long-lived session cookie. That is what
    lets the home-screen app stay logged in and lets Passwords autofill the form.
    Scripts (the iOS Shortcut, tests) send HTTP basic auth on each request instead.
    Registered before the CSRF check, so it runs first.
    """
    if not current_app.config.get("AUTH_PASSWORD"):
        current_app.logger.error("AUTH_PASSWORD is not set; refusing request")
        abort(503)
    if request.endpoint in ("static", "auth.login", "system.service_worker", "system.health"):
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
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    return Response(
        "Login required", 401, {"WWW-Authenticate": 'Basic realm="Capsule"'}
    )


@bp.before_app_request
def check_csrf_token():
    if request.method != "POST":
        return
    # Compare bytes: compare_digest raises TypeError on non-ASCII str, which would be a 500.
    # The login form sends the token as a field, since it can't set headers.
    sent = (request.headers.get("X-CSRFToken") or request.form.get("csrf_token", "")).encode()
    expected = session.get("csrf_token", "").encode()
    if not expected or not hmac.compare_digest(sent, expected):
        abort(403)


@bp.route("/login", methods=["GET", "POST"])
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


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
