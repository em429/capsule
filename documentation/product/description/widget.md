# iPhone widget: a random favorite

A Home Screen widget that shows one favorite highlight at a time. It runs in the Claude app, not in Capsule, so Capsule has no code for it. How it is built, and how to make another one, is in [iPhone widgets](../../technology/architecture/iphone-widgets.md).

## What it does

- Shows the passage with its title and author. The text gets the largest size at which the whole passage fits. If none fits, it is cut at a word with "…"; the larger the widget, the more it shows.
- Moves to another favorite every two hours. iOS decides the exact moment.
- **‹** goes back to the favorite shown before. **›** goes on to another one; the small size has no room for it.
- Tapping the passage opens that favorite in focused view. In the large sizes a short passage has a second favorite under it, which opens itself.
- Highlights without text, archived ones and your notes are left out.

## Where the favorites come from

A scheduled Claude task, **Widget: Capsule Favorites**, runs every morning at about 5 (Paris time). It downloads the [export](highlights.md#export), picks a random batch of favorites that fits the widget's size limit and saves it to the widget. A new favorite can show up from the next run on, if it is picked. If the runs stop, the widget keeps its last batch and, after two days, says how old it is.

## Setting it up

1. You need iOS 26.4 or later and the newest Claude app, signed in to the account that owns the widget.
2. In the Claude app, open **Capsule Favorites** under **Artifacts**. Tap **Review** or **Allow** if it shows.
3. Add Claude's **Widgets** to the Home Screen, touch and hold it, choose **Edit Widget** and pick **Capsule Favorites**.
4. Tap a passage once and log in to Capsule if it asks. The login lasts a year.

Open the Claude app at least once a week: after seven days without it the widget gets no new data.

## Known limits

- **A tap opens the phone's default browser, not the home-screen app** (tested on an iPhone, December 2026). The browser needs its own login, once. A widget can only open `https://` links, and iOS has no documented way to send such a link to a web app on the Home Screen. It is in the [backlog](../../backlog/README.md) as something to watch (I-008).
- Each run of the task counts toward the Claude plan. To stop it, delete the task under **Scheduled** in Claude; removing the widget from the Home Screen is not enough.

## Related

- [iPhone widgets](../../technology/architecture/iphone-widgets.md)
- [Daily digest](digest.md)
