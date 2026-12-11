"""Turn "Suggest a conference" issues into pull requests.
Run by .github/workflows/suggestions.yml. Needs the ANTHROPIC_API_KEY secret.

For each open issue labelled `suggestion` that has not been handled yet:
  - a new event: Claude reads the official page (and searches the web if needed)
    and writes a full entry for conferences.json;
  - a correction: Claude rewrites the matching entry;
  - a duplicate: it says so on the issue.
Each one becomes its own pull request that closes the issue when merged.
Dates are kept only if Claude's quotes for them are found on the official page.
The pull request also says how the event fares against the site's inclusion rules,
so you can decide. Nothing goes live until you merge.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update import DATA, page_lines, pretty, today  # noqa: E402
from ai_update import MODEL, ask, norm, verified  # noqa: E402

MAX_ISSUES = int(os.environ.get("MAX_ISSUES") or 5)
# Keep in step with FIELDS in index.html and the issue form. An event can have several.
FIELDS = ["Applied micro", "Macro", "IO", "Trade", "Labor", "Public", "Development", "Finance", "Econometrics",
          "Energy", "Environment", "Health", "Urban", "Political economy", "Theory", "History", "General"]
TYPES = ["Conference", "Workshop", "Summer school", "NBER meeting", "Meeting sessions"]
RULES = """Inclusion criteria of the site:
- run by a known body: an association, NBER, CEPR, a research institute or a strong department;
- a visible scientific committee or selective program, with past programs available; or
- a PhD / early-career event hosted by a credible department."""
ENTRY = """Reply with one JSON object and nothing else:
{"action": "add" | "update" | "duplicate" | "unclear",
 "matches_id": "id of the listed event this is about, or null",
 "entry": {   // the full entry to write (for add or update), using only these keys
   "id": "short-lowercase-id", "name": "...", "fields": [every field that fits, most central first, from %s], "tags": [optional extra labels],
   "type": one of %s, "access": "Open call" | "Invitation" | "Application" | "Invitation + open submissions",
   "start": "YYYY-MM-DD" or null, "end": "YYYY-MM-DD" or null,
   "month": "YYYY-MM" or null,      // only if exact dates are unknown
   "deadline": "YYYY-MM-DD" or null,
   "location": "..." or null,       // concise: "Institution, City, Country" or "City, State, USA" (no street addresses)
   "submit": "..." or null,         // brief, e.g. "Paper", "Abstract"
   "funding": "..." or null,        // concise note on fees, discounts or grants; null if nothing notable
   "notes": "one or two plain, neutral sentences" or null, "url": "official page"},
 "evidence": ["short exact quotes from the official page that show each date"],
 "fit": "two or three sentences on how the event fits the inclusion criteria, naming the organizer",
 "reply": "a short, friendly note to the person who opened the issue"}
Use the upcoming edition. Only give dates the official page states; never guess.""" % (FIELDS, TYPES)


def sh(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True).stdout.strip()


def form(body):
    """Read the answers of a GitHub issue form ("### Label" then the answer)."""
    out, label = {}, None
    for line in (body or "").splitlines():
        if line.startswith("### "):
            label = line[4:].strip()
            out[label] = ""
        elif label:
            out[label] += line + "\n"
    return {k: ("" if v.strip() == "_No response_" else v.strip()) for k, v in out.items()}


def clean(entry, page_text, ans, now):
    """Keep known keys, drop dates that the page does not back up."""
    keep = ["id", "name", "fields", "tags", "type", "access", "start", "end", "month", "deadline",
            "location", "submit", "funding", "notes", "url"]
    e = {k: entry[k] for k in keep if entry.get(k) not in (None, "", [])}
    e["id"] = re.sub(r"[^a-z0-9-]+", "-", e.get("id", e.get("name", "event")).lower()).strip("-")[:40]
    e["fields"] = [f for f in e.get("fields", []) if f in FIELDS] or ["General"]
    if e.get("type") not in TYPES:
        e["type"] = "Conference"
    dropped = []
    dates_ok = bool(page_text) and verified(ans, page_text)
    for k in ("start", "end", "deadline"):
        if k in e:
            try:
                ok = dates_ok and dt.date.fromisoformat(e[k]) >= now - dt.timedelta(days=1)
            except ValueError:
                ok = False
            if not ok:
                dropped.append(f"{k} {e.pop(k)}")
    if "start" in e:
        e.setdefault("end", e["start"])
        e.pop("month", None)
    elif "end" in e:
        e.pop("end")
    if "deadline" in e:
        e["deadline_text"] = pretty(dt.date.fromisoformat(e["deadline"]))
    return e, dropped


def write(data):
    with open(DATA, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in data) + "\n]\n")


def main():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("No ANTHROPIC_API_KEY: skipping suggestions.")
        return
    import anthropic

    client = anthropic.Anthropic()
    now = today()
    for name, color in (("suggestion", "0e8a16"), ("pr-opened", "1d76db"), ("needs-info", "fbca04"), ("duplicate", "cfd3d7")):
        sh("gh", "label", "create", name, "--color", color, "--force", check=False)
    # Issue forms only apply a label that already exists, so early issues may lack "suggestion":
    # also pick up open issues whose title starts with "Suggest:" and label them.
    issues = json.loads(sh("gh", "issue", "list", "--state", "open", "--limit", "100",
                           "--json", "number,title,body,labels"))
    todo = []
    for i in issues:
        names = {l["name"] for l in i["labels"]}
        if "suggestion" not in names:
            if not i["title"].lower().startswith("suggest:"):
                continue
            sh("gh", "issue", "edit", str(i["number"]), "--add-label", "suggestion", check=False)
        if not names & {"pr-opened", "needs-info", "duplicate"}:
            todo.append(i)
    print(f"{len(todo)} suggestion issue(s) to handle: {[i['number'] for i in todo]}")
    sh("git", "config", "user.name", "github-actions[bot]")
    sh("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")

    for issue in todo[:MAX_ISSUES]:
        n = issue["number"]
        sh("git", "checkout", "-q", "-B", f"suggest-{n}", "origin/main")
        with open(DATA, encoding="utf-8") as f_in:
            data = json.load(f_in)
        f = form(issue["body"])
        url = f.get("Official page", "").split()[0] if f.get("Official page") else ""
        page_text = ""
        if url.startswith("http"):
            try:
                page_text = page_lines(url)[1][:50000]
            except Exception:
                page_text = ""
        listed = [{"id": c["id"], "name": c["name"], "url": c.get("url")} for c in data]
        prompt = (f"Someone suggested an event for a curated calendar of economics conferences.\nToday is {now.isoformat()}.\n{RULES}\n\n"
                  f"ISSUE #{n}: {issue['title']}\n{issue['body']}\n\nEVENTS ALREADY LISTED: {json.dumps(listed)}\n\n"
                  + (f"TEXT OF THE OFFICIAL PAGE ({url}):\n{page_text}\n\n" if page_text else "The official page could not be opened; search the web for it.\n\n")
                  + ENTRY)
        try:
            ans = ask(client, prompt, search=not page_text)
        except Exception as e:
            print(f"#{n}: Claude failed ({e})")
            continue
        if not page_text and ans.get("entry", {}).get("url"):
            try:
                page_text = page_lines(ans["entry"]["url"])[1]
            except Exception:
                pass

        action = ans.get("action")
        if action in ("duplicate", "unclear") or not ans.get("entry"):
            label = "duplicate" if action == "duplicate" else "needs-info"
            note = ans.get("reply") or ("This event is already listed." if label == "duplicate" else "Could you add the official link and a few details?")
            sh("gh", "issue", "comment", str(n), "--body", f"{note}\n\n_(Automatic reply from the suggestion check.)_")
            sh("gh", "issue", "edit", str(n), "--add-label", label)
            continue

        entry, dropped = clean(ans["entry"], page_text, ans, now)
        ids = [c["id"] for c in data]
        target = ans.get("matches_id") if action == "update" and ans.get("matches_id") in ids else None
        if target:
            old = next(c for c in data if c["id"] == target)
            entry["id"] = target
            if "start" in entry:
                for k in ("month", "dates_note"):
                    old.pop(k, None)
            if "deadline" in entry:
                old.pop("deadline_est", None)
            old.update(entry)
            title = f"Update: {entry['name']}"
        else:
            entry.setdefault("deadline_text", "TBA")
            while entry["id"] in ids:
                entry["id"] += "-2"
            pos = next((i for i, c in enumerate(data) if c["name"].lower() > entry["name"].lower()), len(data))
            data.insert(pos, entry)  # alphabetical spot, so parallel pull requests rarely collide
            title = f"Add: {entry['name']}"
        write(data)
        sh("git", "add", "conferences.json")
        sh("git", "commit", "-q", "-m", f"{title} (#{n})")
        sh("git", "push", "-q", "-f", "origin", f"suggest-{n}")

        quotes = "; ".join(f"“{q}”" for q in (ans.get("evidence") or [])[:4]) or "none"
        body = "\n".join([
            f"From issue #{n}. Merge to publish, or close to reject.", "",
            "### Fit with the inclusion rules", ans.get("fit", "—"), "",
            "### Entry", "```json", json.dumps(entry, ensure_ascii=False, indent=2), "```",
            f"Source: {entry.get('url', '—')}  ", f"Evidence: {quotes}",
            *([f"Left out because the official page did not show them: {', '.join(dropped)}."] if dropped else []),
            "", f"Closes #{n}", "", f"_Written by {MODEL}. Check the entry before merging._"])
        existing = sh("gh", "pr", "list", "--head", f"suggest-{n}", "--json", "number", "--jq", ".[0].number", check=False)
        if not existing:
            pr = sh("gh", "pr", "create", "--head", f"suggest-{n}", "--base", "main", "--title", title, "--body", body)
            sh("gh", "issue", "comment", str(n), "--body", f"{ans.get('reply') or 'Thanks!'}\n\nA pull request is ready for review: {pr}\n\n_(Automatic reply from the suggestion check.)_")
        sh("gh", "issue", "edit", str(n), "--add-label", "pr-opened")
        print(f"#{n}: {title}")
    sh("git", "checkout", "-q", "main", check=False)


if __name__ == "__main__":
    main()
