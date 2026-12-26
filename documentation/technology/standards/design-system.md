# Design System Standard

> Established: 2026-12-26
> Applies to: `app/templates/`, `app/static/`

## Principle

Pages are server-rendered Tailwind that work on a phone in light and dark, and stay light enough to repeat a card hundreds of times.

## FORBIDDEN

| Forbidden | Use instead |
|---|---|
| Hand-written `prefers-color-scheme` queries | `dark:` variants |
| Highlight card markup copied into a template (the flashback and trash cards are separate, simpler ones) | The macros in `macros.html` |
| Hardcoded `/static/…` or `/book/…` addresses in new links | `url_for` |
| Extra buttons on a highlight card | An item in the card's "⋯" menu |

## Styling

- Styling is Tailwind utility classes with `dark:` variants. Keep light and dark modes both working. `dark:` follows the device unless `<html data-theme>` says otherwise (`darkMode` in `tailwind.config.js`), so don't write `prefers-color-scheme` queries by hand. The share image is the exception: it is drawn on a canvas, so `script.js` asks the device for its default theme.
- An element showing a highlight's passage has the class `passage-text`, which the text size setting styles.
- Whenever you add or change a class in a template or JS file, rebuild `output.css` (`npx tailwindcss -i ./app/static/css/input.css -o ./app/static/css/output.css`, or keep `npm run build-css` running). Tailwind only emits classes that exist at build time, so a stale build leaves new styles missing.
- Reuse macros in `macros.html` rather than duplicating highlight markup.
- Prefer `url_for` for new links.

## Components

- **Suggestions are a `<datalist>`, drawn by `script.js`.** It takes over every `input[list]`, because the browser's own drop-down can't ignore accents. `data-also` on an option is matched as well as its value.
- **A highlight card shows only favorite and "mark as read".** Other actions go in its "⋯" menu, each marked `data-menu-item` so choosing it closes the menu. The menu is on the page once (`card_menu_items` in `macros.html`, in a `<template>`): a card has only its button and the data the actions need (`card_menu`), and `fillCardMenu` in `script.js` copies the items in when it is first opened, so call it before pressing one from code. The card's icons are symbols in `components/icons.html`, used with the `icon` macro (the favorite button uses `<use>` directly). Keep per-card markup small: long lists repeat it hundreds of times. `script.js` closes every `details[data-menu]` (the nav's "more" too) on Escape or a tap elsewhere.
- **The navigation bar has two lists** in `base.html`: everyday links, and the ones behind "more". A new page marks its link through `nav_section()` in `app/templating.py` if its endpoint isn't the link's own.
- **Static files are linked with `url_for`**, which adds `?v=<content hash>`; a request with the current hash is cached for a year. A hardcoded `/static/…` address (`sw.js`, the manifest) is checked with the server every time, and the service worker matches by path, ignoring the hash.

## Related

- [Views and behaviour](../architecture/views-and-behaviour.md)
