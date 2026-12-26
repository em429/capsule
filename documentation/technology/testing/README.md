# Testing: Capsule

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

## Test Strategy

| Test Type | Scope | Tool | Notes |
|-----------|-------|------|-------|
| Unit and route tests | `app/`, `tools/`, `deploy.sh`, the hook | `unittest` | Fixture database, stand-ins for remote services |
| Browser smoke | Real flows in Chromium | `.claude/skills/run-capsule/driver.mjs` | Not part of the pre-push gate |

There is no coverage tool and no JavaScript unit test, so changes to `app/static/js/` are checked with the browser smoke.

## Documents

- [Commands](commands.md)
- [Infrastructure](infrastructure.md)
- [Security](security.md)
- [Agent rules](agent-rules.md)
- [Final gate](final-gate.md)

## Related

- [Testing conventions](../standards/testing-conventions.md)
- [Architecture](../architecture/README.md)
