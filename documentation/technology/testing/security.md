# Testing: Security

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

Check these when a change touches the named area. The rules themselves are in the [security standard](../standards/security.md).

| Category | Check |
|---|---|
| Authentication | A new route refuses an anonymous request (302 to `/login`, or 401 for scripts) |
| CSRF | A new POST returns 403 without the token |
| Rate limit | Wrong passwords still lead to 429 |
| Output escaping | Highlight text, notes and tags are escaped, including in HTML returned to `script.js` |
| Read-only library | No new write path to `metadata.db` |
| Private data | No library content in code, tests, fixtures or logs |

## Related

- [Security standard](../standards/security.md)
