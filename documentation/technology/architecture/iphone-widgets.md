# iPhone widgets

How the [favorites widget](../../product/description/widget.md) works, and how to make another widget for Capsule.

## Choosing a kind

A web app can't add a widget to the iPhone's Home Screen, so another app has to draw it.

| Kind | Login | Fresh data | Cost |
|---|---|---|---|
| **Claude widget with a daily task** (used here) | Network secret in a Claude cloud environment | Once a day | A Claude run a day |
| Claude widget, updated by hand | None | When you attach a new export in a chat | None between updates |
| Scriptable app | iOS Keychain | When iOS refreshes the widget | Another app; buttons open Scriptable |
| Own app with WidgetKit | iOS Keychain | When iOS refreshes the widget | Xcode, and signing again every 7 days without a paid developer account |

A Claude widget has nowhere safe to keep a password or token: its code and settings are readable text. So it never calls Capsule itself. Don't add a public route to get around that ([security standard](../standards/security.md)).

## How the favorites widget works

```
Capsule /export?format=json
      | scheduled Claude task, daily, in the "capsule" cloud environment
      |   (the environment's network secret adds the basic-auth login)
      v
data.json in the private widget artifact --> Claude app --> Home Screen
```

- **The artifact** (private, on claude.ai) holds `widget.js` (the drawing and the buttons), `widget.json` (name, hosts, how it updates), `preview.json` and `data.json` (the batch). It is the only copy of the code. None of it is in this repo, since `data.json` and `preview.json` contain highlights.
- **The environment** `capsule` holds the Capsule login as a network secret for `capsul.fly.dev`. The proxy adds it to requests; neither Claude nor the widget sees it. It is separate from the Default environment, so sessions for other projects don't get the login. After changing `AUTH_PASSWORD`, change it there too, or the runs get a 401.
- **The task** runs two fixed commands, a `curl` of the export and a short Python filter, then publishes `data.json`. Its prompt is stored on one line per step, so any code in it has to work without line breaks.
- **The links** are `/focused?annotation_id=<id>`. The export and that route are what the widget depends on: keep `id`, `text`, `favorite` and `archived` of a highlight, and `title` and `authors` of a book.

Limits that shaped it: `data.json` holds 16 KB, so a batch is a random part of the favorites; a widget can't scroll; it only opens `https://` links.

## Making another widget

1. Start a Claude chat or cloud session that has the `iphone-widget-builder` skill, and ask for a Home Screen widget. Say what it shows, which sizes matter and what a tap opens. The skill writes the files, checks each size and publishes the artifact.
2. Decide where the data comes from:
   - Public data: the widget fetches it itself.
   - Capsule data: a scheduled task writes `data.json`, as above. Name the route it reads (`/export?format=json`, `/digest/today.txt`) and run it in the `capsule` environment, which already has the login.
3. Work in a folder git ignores. Highlights must not reach this repo.
4. Test with a very short, a very long and an authorless highlight. Look at small and medium first: they have the least room.
5. Run the scheduled task once by hand and check that the artifact's `data.json` changed.
6. Add the widget to the Home Screen as in [setting it up](../../product/description/widget.md#setting-it-up).
7. Record it in [shipped features](../../product/requirements/shipped-features.md).

To change a widget, ask in a chat and link its artifact, so Claude updates it instead of making a second one. A change to what the task writes needs the task's prompt changed as well.

## Related

- [Favorites widget](../../product/description/widget.md)
- [Security standard](../standards/security.md)
- [Data and state](data-and-state.md)
