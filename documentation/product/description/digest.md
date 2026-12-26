# Daily digest (optional)

Each day Capsule picks three highlights (the number is on the settings page) and shows them at `/digest/today`. It can push a daily notification to your phone, or an iOS Shortcut can fetch the digest instead.

## Push notifications

No account or third-party service is needed. The app sends straight to the browser's push service (Apple's, for an iPhone), encrypted so that service can't read it. The key pair is generated on first use and stored in `PUSH_FILE` ([configuration](../../technology/architecture/configuration.md)).

1. Deploy (`./deploy.sh`). On iPhone you need iOS 16.4 or later.
2. Open Capsule in Safari, tap **Share**, then **Add to Home Screen**.
3. Open it from the home screen, go to **digest**, tap **Enable notifications**, and allow them.
4. Tap **Send a test** to check that it arrives.

The notification shows the start of the first highlight; tapping it opens that day's digest. The phone saves the latest digest when the notification arrives, so it also opens without a connection (marking and favoriting need one). Opening the app from the home screen without a connection shows it too. It goes out at the time saved on the settings page, or else at `PUSH_TIME` (`fly.toml` sets 14:00). If the app is down at that moment, it is sent when it comes back the same day.

The sender is a thread inside the app, so the machine has to stay running: `fly.toml` turns auto-stop off, which means it is billed around the clock. If you already use the Shortcut below, turn off its automation to avoid two notifications.

How the three are chosen:

- Due highlights first, weighted the same way as the random picks. Unread highlights count as due.
- If fewer than three are due, the rest come from read highlights that aren't due yet.
- Archived and `vocabulary` highlights are never picked, and are dropped from past digests.
- Digests ignore **favorites only**, because the Shortcut can't set it.
- The first request of the day stores the picks in `DIGEST_FILE`. After that the page and the Shortcut show the same three, even if you mark them read. If you archive one of today's picks, or tag it `vocabulary`, another takes its place the next time the digest is loaded. Opening a digest never marks anything read.
- Under the picks is one more highlight, a flashback: saved within three days of the digest's date in an earlier year, or, if nothing was, any highlight at least a year old. It is the same all day, and isn't stored, so an import or an archive can change what a past day shows.
- "Today" is the date in `DIGEST_TIMEZONE`.

Routes (all need the login):

- `/digest/today`: the page, with the full highlight cards.
- `/digest/today.txt`: plain text for the Shortcut.
- `/digest/2026-12-21` and `/digest/2026-12-21.txt`: a past day's stored digest. Days with no stored digest, and future days, return 404. The digest page links to the previous and next stored day, so days you never opened are skipped.

## Alternative: an iOS Shortcut (iPhone)

The Shortcut stores your login password, so keep the phone locked with a passcode and don't share the Shortcut.

1. Open the **Shortcuts** app and tap **+** to create a shortcut. Name it **Capsule digest**.
2. Add a **Text** action with `capsule:YOUR_PASSWORD` (your `AUTH_USERNAME` and `AUTH_PASSWORD`, separated by a colon).
3. Add a **Base64 Encode** action after it. Its input is the Text result. Leave it set to encode.
4. Add a **Text** action containing `Basic ` (with a trailing space) followed by the **Base64 Encode** result. Tap the variable chip to insert it.
5. Add a **Get Contents of URL** action:
   - URL: `https://capsul.fly.dev/digest/today.txt`
   - Tap **Show More**, then **Headers**, and add a header named `Authorization` whose value is the Text result from step 4.
6. Add a **Show Notification** action. Set the body to the **Contents of URL** result. Set the title to "Capsule".
7. Test it by tapping the shortcut. You should see a notification with the day's highlights, the flashback and a link. A "Login required" message means the header is wrong. Check that the username and password match your Fly secrets.
8. Go to the **Automation** tab, tap **+**, and choose **Time of Day**. Set 8:00 AM, Daily, and select the shortcut. Choose **Run Immediately** and turn off **Notify When Run**, so it doesn't ask each morning. Allow notifications for Shortcuts in Settings if they're off.

The text is built on the server, so the date is correct even if your phone is in another time zone. If the notification is truncated, open `/digest/today` in Safari instead, which shows the full cards.

On Fly.io, `fly.toml` already puts `DIGEST_FILE`, `PUSH_FILE` and `SETTINGS_FILE` on the volume so they survive deploys.

## Related

- [Overview](overview.md)
- [Deployment](../../technology/architecture/deployment.md)
