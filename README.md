# Econ Conference Calendar

A curated calendar of economics conferences, workshops and summer schools across fields (applied micro, macro, IO, trade, labor, public, energy, environment and more).

The site itself is two files:

- `index.html`: the web app (Calendar, Browse and About views). No build step.
- `conferences.json`: the event data. Edit this to add or update events.

## Previewing locally & hosting on GitHub Pages

To preview on your computer, run `python3 -m http.server` in this folder and open http://localhost:8000 (opening `index.html` directly via `file://` won't load `conferences.json`).

To deploy your own copy on GitHub Pages:

1. Fork or push this repository to GitHub.
2. Go to **Settings → Pages**. Under "Build and deployment", choose **Deploy from a branch**, branch `main`, folder `/ (root)`, and save.
3. Update `REPO_URL` in `index.html` to point to your repository so the "Suggest a conference" link on the About page opens issues in the right place.

## Adding or editing an event

Each event is one object in `conferences.json`:

| Key | Required | Meaning |
| --- | --- | --- |
| `id` | yes | Short unique name, such as `aere-summer` |
| `name` | yes | Full name |
| `fields` | yes | One or more of `Applied micro`, `Macro`, `IO`, `Trade`, `Labor`, `Public`, `Development`, `Finance`, `Econometrics`, `Energy`, `Environment`, `Health`, `Urban`, `Political economy`, `Theory`, `History`, `General`. List every field the event covers, most central first: the first sets the color, and the event shows under each field's filter |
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

To add a field, add it to `FIELDS` in `index.html` (with a color), `FIELDS` in `scripts/suggestions.py`, and the options in `.github/ISSUE_TEMPLATE/suggest-conference.yml`. A field's filter appears on the site once an event uses it.

When the organizer posts the real dates, replace the estimate and remove `deadline_est`.

For an event that does not happen every year, add `"every": 2` (or 4) so its estimates jump the right number of years.

## Weekly automatic check

Every Monday, `.github/workflows/weekly-update.yml` runs `scripts/update.py`, which:

1. **Rolls forward** events that are over: their entry becomes next year's edition, with dates and deadline estimated from this year's (drawn dashed on the site).
2. **Watches each official page**: it keeps the lines that mention dates, deadlines or calls for papers in `snapshots/<id>.txt`. When a page changes, that file changes.

If anything changed, it opens one pull request called "Weekly conference check". Its description lists what rolled forward and which pages changed, and the "Files changed" tab shows the changed lines of each page. If a page now shows real dates, edit `conferences.json` in that pull request, then merge. The site updates a minute after you merge. Nothing goes live without your approval.

The first run only saves a snapshot of every page, so it has nothing to compare yet. To run it without waiting for Monday: Actions tab → Weekly conference check → Run workflow.

Some sites block automatic visits; they are listed under "Could not read" in the pull request, so check those by hand now and then.

## Claude fills in dates and finds new pages (optional)

If the repository has an `ANTHROPIC_API_KEY` secret, `scripts/ai_update.py` runs after the check. For each event whose dates are still estimated or missing:

1. **Read**: if its page changed (or wasn't read for 4 weeks), Claude reads it and pulls out the coming edition's dates, deadline, location, what to submit and funding.
2. **Find**: if that gives nothing, and the deadline is within about 5 months or the link is dead, Claude searches the web for the new edition's official page and switches the link (the old one is kept as `previous_url`).

A value is written into `conferences.json` only if Claude quotes the lines it came from and those quotes are found on the page, and the dates make sense (in the future, deadline before the event). Everything else appears under "Suggestions to check by hand". All of it arrives in the weekly pull request, so nothing goes live until you merge.

Setup: get an API key at https://console.anthropic.com (add a few dollars of credit), then in the repository go to Settings → Secrets and variables → Actions → New repository secret, name `ANTHROPIC_API_KEY`. Cost is capped by `MAX_READS` (default 40 page reads a week) and `MAX_FINDS` (default 6 web searches a week), which you can change under the Variables tab. Without the secret, this step is skipped.

## Suggestions become pull requests

People suggest events with the form on the About page, which opens an issue labeled `suggestion`. On Mondays and Thursdays, `.github/workflows/suggestions.yml` runs `scripts/suggestions.py`, which for each new suggestion:

- **new event**: Claude reads the official page (or searches for it), writes a full entry, and opens a pull request "Add: …" that says how the event fares against the inclusion rules;
- **correction**: opens a pull request "Update: …" for the listed event;
- **already listed** or **too vague**: comments on the issue and labels it `duplicate` or `needs-info`.

Dates are kept only if Claude's quotes for them are on the official page. Merging the pull request publishes the event and closes the issue; closing it rejects the suggestion. To handle a `needs-info` issue again after the person adds details, remove the label. Uses the same `ANTHROPIC_API_KEY` secret; at most `MAX_ISSUES` (default 5) suggestions per run.

To test the roll-forward on your own computer, without fetching pages: `TODAY=2027-08-01 python3 scripts/update.py --no-fetch` (then discard the changes).
