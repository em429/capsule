# Configuration

Deployment settings are environment variables. What the owner picks on the settings page (theme, text size, counts, notification time, the Calibre library folder name) is stored in `SETTINGS_FILE` instead.

| Variable | Default | Purpose |
| --- | --- | --- |
| `BOOKS_DB_PATH` | `data/metadata.db` | Path to Calibre's `metadata.db`. Opened read-only. |
| `HIGHLIGHTS_STATE_FILE` | `data/state.json` | JSON file holding favorites, tags, archived flags, read timestamps and the log of reads. |
| `FREEFORM_DB` | `data/freeform.db` | Highlights that aren't in Calibre, notes written in Capsule, and the trash. |
| `CONTEXT_DB` | `data/context.db` | Text of the highlighted books, for the context view. |
| `RELATED_DB` | `data/related.db` | Each highlight's closest others by meaning. |
| `DIGEST_FILE` | `data/digests.json` | Which highlights each day's digest picked. |
| `DIGEST_TIMEZONE` | `Europe/Paris` | Time zone dates are shown in, and that decides what "today" is for the digest. |
| `PUSH_FILE` | `data/push.json` | The push key pair, subscribed devices, and the last day sent. Keep it private. |
| `SETTINGS_FILE` | `data/settings.json` | What the settings page saves. |
| `PUSH_TIME` | `08:00` | When the daily notification goes out, in `DIGEST_TIMEZONE`, until a time is saved on the settings page. |
| `PUSH_SCHEDULER` | off | Set to `1` to send the daily notification. `fly.toml` sets it. |
| `BACKGROUND_INDEX` | off | Set to `1` to build the search and related-highlight indexes at startup and after a change, not during a page view. `fly.toml` sets it. |
| `VAPID_SUBJECT` | `https://capsul.fly.dev` | Contact sent to the push service: an `https:` or `mailto:` URL. |
| `SECRET_KEY` | random at startup | Signs the Flask session cookie. Set a fixed value for any deployment, or every browser is logged out, and "favorites only" reset, on every restart. |
| `AUTH_PASSWORD` | none | Password for the login form. If unset, Capsule refuses every request (503). Use a long random value. See the [security standard](../standards/security.md) for how logins end and for the wrong-password limit. |
| `LOGIN_FAILURES_FILE` | `data/login_failures.json` | Recent wrong passwords per address. Delete it to lift a block at once. |
| `AUTH_USERNAME` | `capsule` | Username for the login form and for basic auth (used by the Shortcut). |
| `HOST` | `127.0.0.1` | Address `run.py` binds to. Use `0.0.0.0` to accept connections from other devices. |
| `FLY_APP_NAME` | set by Fly | When present, the session cookie is `Secure` and the client address is taken from `Fly-Client-IP`. |
| `DATA_DIR` | `/data` | The directory `docker-entrypoint.sh` hands to the app's user. |
| `FLASK_DEBUG` | off | Set to `1` to turn on auto-reload and the Werkzeug debugger in `run.py`. Don't use it on a network you don't control. |
| `FLASK_DEBUGGER` | `1` | Set to `0` to keep auto-reload but turn off the debugger. `dev.sh` does this when the ngrok tunnel is up. |

## Related

- [Data and state](data-and-state.md)
- [Deployment](deployment.md)
