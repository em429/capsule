# Testing Conventions Standard

> Established: 2026-12-26
> Applies to: `tests/`

## Principle

Tests need no real library and must not touch `data/`: tests that need one build a Calibre-shaped fixture and temporary files.

## FORBIDDEN

| Forbidden | Use instead |
|---|---|
| Using a real library or anything under `data/` | The fixture in `tests/helpers.py` |
| Importing a test class that has tests from another test file (they run twice) | Share through `tests.helpers` |
| Calling Fly, a push service or another remote | A stand-in (fake `fly` on `PATH`, mocked `webpush`) |

## Layout

One `tests/test_<feature>.py` per feature, `unittest` only. `tests/helpers.py` has the Calibre-shaped SQLite fixture and `CapsuleTestCase`, which builds it with a temp state file in `setUpClass`; import from it as `tests.helpers`.

## Writing a test

```python
from tests.helpers import CapsuleTestCase


class StarTest(CapsuleTestCase):
    def test_star_is_pressed(self):
        response = self.favorites_only()  # sends the CSRF header
        self.assertLess(response.status_code, 400)
```

- `self.client` already sends basic auth.
- `self.csrf_headers()` is needed for every POST.
- `self.get_unmarked(url)` strips search marks before matching text.
- Use `PushTestCase` for anything that sends a notification.

## Related

- [Testing](../testing/README.md)
