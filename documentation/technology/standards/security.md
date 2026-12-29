# Security Standard

> Established: 2026-12-26
> Applies to: routes, templates, deployment

## Principle

One owner, one shared login. Every page is private, every change needs proof it came from a page Capsule served, and nothing from the library reaches the public repo.

## FORBIDDEN

| Forbidden | Use instead |
|---|---|
| Accounts, roles, sign-up or per-user state | The single shared login |
| A POST without the CSRF token | `postHeaders()` or a `csrf_token` form field |
| A new public route | Leave `require_login` covering it |
| Library titles, counts, ids or findings in the repo | `data/ISSUES.md` |
| Running a tool as root against `/data` | `fly ssh console --user capsule` |

## Rules

- **Every page needs a login, except `/login`, `/static/`, `/sw.js` and `/healthz`** (Fly's health check, set in `fly.toml`). `require_login` in `app/routes/auth.py` accepts either a session cookie (`login`, set by the `/login` form, lasts a year; a keyed fingerprint of the username and password, so changing either ends old sessions; `POST /logout` clears it) or HTTP basic auth with `AUTH_USERNAME` / `AUTH_PASSWORD`. Browsers are redirected to `/login`. Scripts get a 401 and send basic auth, as the iOS Shortcut and the [widget's daily task](../architecture/iphone-widgets.md) do. Static files (icons, manifest, CSS, JS) are public because iOS fetches the home-screen icon without cookies. Wrong passwords are counted per address in `LOGIN_FAILURES_FILE` (`app/login_limit.py`); ten in 15 minutes and that address gets 429, logged-in sessions excepted. With `AUTH_PASSWORD` unset it returns 503, so local runs need it exported. Tests set it in `CapsuleTestCase.setUpClass`; the basic-auth header is sent from `setUp`.
- **Every POST needs the CSRF token.** The token lives in the session and is embedded in the `csrf-token` meta tag in `base.html`. Send it as the `X-CSRFToken` header (`postHeaders()` in `script.js`), or as a `csrf_token` form field (the login form). Without it the route returns 403.
- **The session holds only the login, `favorites_only` and the CSRF token.** Favorites and read marks live in the state file, so they survive a restart. If `SECRET_KEY` changes (it's random per process when unset), the cookie stops verifying: every browser is logged out and favorites only resets to off; a page still open gets 401 on favorite/read clicks (403 if it uses basic auth) until it's reloaded. Set `SECRET_KEY` in production with `fly secrets set`.

## Related

- [Deployment](../architecture/deployment.md)
- [Security testing](../testing/security.md)
