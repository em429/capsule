# Testing: Commands

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

## Unit and route tests

```bash
venv/bin/python -m unittest discover -s tests          # everything
venv/bin/python -m unittest tests.test_review          # one file
```

Expected: `OK`. A fresh checkout needs the CSS built first (`npm run build-css:prod`), or a login test fails. `npm test` runs the same suite with the system `python3`. The tests build their own small fixture database and a temporary state file, so they don't need your library and don't touch your favorites.

## Browser smoke

```bash
node .claude/skills/run-capsule/driver.mjs run
```

Expected output ends with `smoke: all checks passed`. Setup and the other commands are in the [run-capsule skill](../../../.claude/skills/run-capsule/SKILL.md).

## Related

- [Testing strategy](README.md)
- [Final gate](final-gate.md)
