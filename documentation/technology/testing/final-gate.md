# Testing: Final Gate

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

1. The [unit and route tests](commands.md#unit-and-route-tests) pass.
2. `node .claude/skills/run-capsule/driver.mjs run` passes, when templates, JS, CSS or routes changed. Look at the screenshots of the pages that changed, in light and dark.
3. `git status` shows no generated or private file (`output.css`, `data/`).
4. A shipped feature has its item in [shipped features](../../product/requirements/shipped-features.md); a fixed bug is marked done in the [backlog](../../backlog/README.md).

## Related

- [Commands](commands.md)
