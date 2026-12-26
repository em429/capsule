# Testing: Agent Rules

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

- Never read, print or write anything under `data/`; it is the owner's personal data.
- Never run `deploy.sh`, `git push` or `fly` against the real app.
- Drive the app with the browser smoke, not `./dev.sh` (which opens an ngrok tunnel) or a server on real data.
- Rebuild the CSS after changing a class (see the [design system](../standards/design-system.md)).
- To cover something the driver doesn't, add a step to `smoke` in `driver.mjs`.

## Related

- [Commands](commands.md)
