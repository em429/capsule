"""Slows down password guessing: after MAX_FAILURES wrong passwords from one address
within WINDOW_SECONDS, that address is refused until the oldest of them is that old.

Counted in a file, so that both gunicorn workers see the same count and a restart
keeps it. Sessions that are already logged in are never checked.
"""
import ipaddress
import math
import time

from flask import current_app, request

from app.utils import load_login_failures, update_login_failures

MAX_FAILURES = 10
WINDOW_SECONDS = 15 * 60
MAX_ADDRESSES = 1000  # The file is rewritten on each failure, so it is kept small.


def client_address():
    """Who is asking. An IPv6 address counts as its /64, which one machine can roam."""
    address = request.remote_addr or ""
    # Fly's proxy sets this header itself. Anywhere else a client could make it up.
    if current_app.config["TRUST_FLY_CLIENT_IP"]:
        address = request.headers.get("Fly-Client-IP", address)
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if parsed.version == 6:
        return str(ipaddress.ip_network(f"{parsed}/64", strict=False))
    return address


def _recent(times, now):
    return [at for at in times if now - at < WINDOW_SECONDS]


def seconds_blocked(address):
    """How long this address has to wait before trying a password, or 0."""
    now = time.time()
    times = _recent(load_login_failures().get(address, []), now)
    if len(times) < MAX_FAILURES:
        return 0
    return math.ceil(times[-MAX_FAILURES] + WINDOW_SECONDS - now)


def record_failure(address):
    def change(failures):
        now = time.time()
        times = _recent(failures.pop(address, []), now)
        for other in list(failures):
            if not _recent(failures[other], now):
                del failures[other]
        failures[address] = [*times, now]  # Last in the file, so the oldest go first.
        while len(failures) > MAX_ADDRESSES:
            del failures[next(iter(failures))]

    update_login_failures(change)
