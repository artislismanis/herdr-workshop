## The upload of dashboards

Set a `[dashboards]` table in the config to turn this on. The tick then uploads each changed `telemetry/*-dashboard.json` to Grafana, with no release step. Without the table, upload it by hand.

## Set it up

1. In Grafana, make a folder. Note its uid, from the address of the folder.
2. Move the dashboards you imported by hand into that folder. The token can't see one outside it.
3. Open **Administration** and then **Users and access**. Make a service account with no role.
4. On the folder, pick **Manage permissions** and give that account `Edit`. It can then read, create and write in that folder alone.
5. Add a token to the account. Save it in a file and run `chmod 600` on it.
6. Add the table, then run `workshop doctor`.

```toml
[dashboards]
url = "http://localhost:3000"
folder = "your-folder-uid"
token_file = "~/.config/workshop/grafana-token"
ca_file = "~/.config/workshop/grafana-ca.pem"  # only for a private certificate
```

`workshop doctor` fails on a key that is missing or in the wrong form. It fails on a token file that others can read. It gives a note where it can't read the folder. Read the notes.

Deny rules [keep each agent from the token file](../../../../docs/reference/safety.md#what-an-agent-is-kept-from).

## What goes out

The tick reads each file from git, as committed in the installed clone. An edit you haven't committed stays here. A copy that herdr installed from GitHub uploads nothing, and nor does any other checkout.

The tick sends a file that differs from the last one sent. One tick spends 5 seconds on the upload at most. The next tick takes the files left over.

Each upload logs a `dashboard_uploaded` event.

`workshop upload-dashboards` does the same at once. It also tries the files that failed.

## When Grafana keeps its own

Workshop sends a file where one of these holds:

- Grafana has no dashboard with its `uid`. Workshop creates it in `folder`.
- The live one is the last upload, at the same version.

Workshop counts a live dashboard as sent where it equals the file, apart from `id` and `version`. Workshop treats any other live one as changed by someone else, and leaves it. That includes an old import of yours that differs from the file. Before each upload, it saves the live one in `dashboards/` in its state folder.

To send over such a change, compare the two first. Then run `workshop upload-dashboards --replace <uid>`. It prints where the copy is.

A file goes out where it is JSON with a `uid`, a `title` and a panel. The `uid` takes up to 40 letters, digits, `-` or `_`. Workshop leaves both of two files with one `uid`.

## A failed upload

A failure doesn't stop the tick or hold an install. Where Grafana is down or gives a 5xx, the next tick tries again. After an hour of that, [`workshop focus`](focus.md#the-lines-worst-first) gives one line.

`workshop focus` gives a line at once for these. The tick then leaves the file until it, the token or the table changes:

- A 4xx or a redirect
- A faulty file
- A change by someone else

A 403 can mean the dashboard is outside `folder`.

## Go back

Revert the file in git, and the tick sends the older one. Or restore an older version in Grafana. Workshop then leaves it alone until you run `--replace`.

To stop the uploads, take the table out of the config.
