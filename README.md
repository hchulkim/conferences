# Econ Conference Calendar

A curated calendar of conferences, workshops and summer schools in IO, trade, energy and environmental economics.

The whole site is two files:

- `index.html`: the site (Calendar, Browse and About views). No build step.
- `conferences.json`: the data. Edit this to add or change events.

## Put it online with GitHub Pages

1. Create a new public repository on GitHub, for example `econ-conferences`.
2. Upload `index.html`, `conferences.json` and this README (Add file → Upload files), then commit.
3. Go to Settings → Pages. Under "Build and deployment", choose **Deploy from a branch**, branch `main`, folder `/ (root)`. Save.
4. After a minute the site is live at `https://<your-username>.github.io/econ-conferences/`.
5. Optional: in `index.html`, set `REPO_URL` to your repository's address. The About page then links to "Open an issue" for suggestions.

To preview on your own computer, run `python3 -m http.server` in this folder and open http://localhost:8000. Opening `index.html` directly from disk won't load the data.

## Adding or editing an event

Each event is one object in `conferences.json`:

| Key | Required | Meaning |
| --- | --- | --- |
| `id` | yes | Short unique name, such as `aere-summer` |
| `name` | yes | Full name |
| `fields` | yes | Any of `IO`, `Trade`, `Energy`, `Environment`, `Public`, `Development`, `General`. The first sets the colour |
| `tags` | no | Extra labels, such as `Digital` |
| `type` | yes | `Conference`, `Workshop`, `Summer school`, `NBER meeting` or `Meeting sessions` |
| `access` | yes | `Open call`, `Invitation`, `Application`, … |
| `start`, `end` | if known | Event dates, `YYYY-MM-DD` |
| `month` | if dates unknown | Expected month, `YYYY-MM`; shown as "expected this month" |
| `dates_note` | no | Text shown for the dates, such as "~Sep 2027 (est.; 2026 was Sep 10–12)" |
| `deadline` | if known | Submission deadline, `YYYY-MM-DD` |
| `deadline_est` | no | `true` if the deadline is projected from last year (drawn dashed) |
| `deadline_text` | no | Text shown for the deadline |
| `location`, `submit`, `funding`, `notes`, `url` | no | Shown in the event's details |

When the organizer posts the real dates, replace the estimate and remove `deadline_est`.
