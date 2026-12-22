"""The settings page."""
from flask import Blueprint, redirect, render_template, request, url_for

from app.utils import NUMBER_SETTINGS, SETTINGS, parse_setting, read_setting, save_settings


bp = Blueprint("settings", __name__)


def _settings_page(values, error=None):
    return render_template(
        "settings.html", values=values, limits=NUMBER_SETTINGS, error=error,
        saved=request.args.get("saved"),
    ), 400 if error else 200


@bp.route("/settings", methods=["GET", "POST"])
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
    return redirect(url_for("settings.settings", saved=1))
