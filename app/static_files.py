"""Static files are addressed by a hash of their contents, and cached for long."""
import hashlib
import os

from flask import Blueprint, current_app, request
from werkzeug.security import safe_join

from app.utils import file_version


bp = Blueprint("static_files", __name__)
STATIC_MAX_AGE = 365 * 86400  # for a static file asked for by its current version
# {path: (file_version, hash of its contents)}. Entries are only ever replaced whole.
_static_versions = {}


def static_version(filename):
    """A short hash of a static file's contents, or None if there is no such file."""
    path = safe_join(current_app.static_folder, filename)
    if path is None or not os.path.isfile(path):
        return None
    version = file_version(path)
    known = _static_versions.get(path)
    if known is None or known[0] != version:
        with open(path, "rb") as f:
            known = (version, hashlib.sha256(f.read()).hexdigest()[:12])
        _static_versions[path] = known
    return known[1]


@bp.app_url_defaults
def version_static_urls(endpoint, values):
    """Every url_for of a static file names its contents, so it can be cached for long."""
    if endpoint == "static" and "filename" in values:
        version = static_version(values["filename"])
        if version:
            values.setdefault("v", version)


@bp.after_app_request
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
