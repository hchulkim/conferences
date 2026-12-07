"""Weekly upkeep for conferences.json. Run by .github/workflows/weekly-update.yml.

1. Roll forward: once an event is over, its entry becomes next year's edition,
   with dates and deadline estimated from this year's and marked as estimates.
2. Watch pages: fetch each conference's official page, keep only the lines that
   mention dates, deadlines or calls for papers, and save them in snapshots/<id>.txt.
   When a page changes, the pull request's diff of that file shows what changed.

It writes report.md, which becomes the pull request's description.
No AI and no paid services are used.
"""
import datetime as dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "conferences.json")
SNAP = os.path.join(ROOT, "snapshots")
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
KEEP = re.compile(
    r"\b(19|20)\d\d\b|deadline|submission|submit|call for (papers|abstracts)|registration|"
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d",
    re.I,
)


def today():
    # TODAY=2027-08-01 can be set to test the roll-forward.
    return dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else dt.date.today()


def d(s):
    return dt.date.fromisoformat(s)


def plus_years(day, n):
    try:
        return day.replace(year=day.year + n)
    except ValueError:  # Feb 29
        return day.replace(year=day.year + n, day=28)


def pretty(day):
    return f"{MON[day.month - 1]} {day.day}, {day.year}"


def roll_forward(c, now):
    """Return a sentence describing the change, or None."""
    n = int(c.get("every", 1))
    if c.get("start"):
        end = d(c.get("end") or c["start"])
        if end >= now:
            return None
        start = d(c["start"])
        new = plus_years(start, n)
        if start == end:
            last = pretty(start)
        elif start.month == end.month:
            last = f"{MON[start.month-1]} {start.day}–{end.day}, {end.year}"
        else:
            last = f"{MON[start.month-1]} {start.day}–{pretty(end)}"
        c["month"] = new.strftime("%Y-%m")
        c["dates_note"] = f"~{MON[new.month-1]} {new.year} (est.; last edition was {last})"
        c.pop("start", None)
        c.pop("end", None)
    elif c.get("month"):
        y, m = map(int, c["month"].split("-"))
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)  # first day of the following month
        if nxt > now:
            return None
        c["month"] = f"{y + n}-{m:02d}"
        c["dates_note"] = f"~{MON[m-1]} {y + n} (est.; last edition was {MON[m-1]} {y})"
    elif c.get("deadline") and (now - d(c["deadline"])).days > 30:
        pass  # no event dates: roll the deadline alone, below
    else:
        return None
    if c.get("deadline") and d(c["deadline"]) < now:
        old = d(c["deadline"])
        new = plus_years(old, n)
        c["deadline"] = new.isoformat()
        c["deadline_est"] = True
        c["deadline_text"] = f"~{pretty(new)} (est.; last was {pretty(old)})"
    elif not c.get("deadline"):
        c["deadline_text"] = "TBA"  # last year's wording no longer applies
    return f"Rolled forward to the next edition: now {c.get('dates_note', 'dates TBA')}; deadline {c.get('deadline_text', 'TBA')}."


def page_lines(url):
    import requests
    from bs4 import BeautifulSoup

    r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 (econ-conference-calendar weekly check)"})
    r.raise_for_status()
    if "html" not in r.headers.get("content-type", "html").lower():
        raise ValueError(f"not a web page ({r.headers.get('content-type')})")
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        t.decompose()
    seen, out, every = set(), [], []
    for line in soup.get_text("\n").splitlines():
        line = " ".join(line.split())
        if line:
            every.append(line)
        if 6 <= len(line) <= 400 and KEEP.search(line) and line not in seen:
            seen.add(line)
            out.append(line)
    return out, "\n".join(every)


def main():
    now = today()
    with open(DATA, encoding="utf-8") as f:
        data = json.load(f)
    os.makedirs(SNAP, exist_ok=True)
    rolled, changed, new, failed = [], [], [], []

    for c in data:
        msg = roll_forward(c, now)
        if msg:
            rolled.append(f"- **{c['name']}**: {msg}")

    cache = os.path.join(ROOT, ".cache", "pages")  # full page text for the AI step; not committed
    os.makedirs(cache, exist_ok=True)
    status = {"changed": [], "failed": []}
    if "--no-fetch" not in sys.argv:
        for c in data:
            if not c.get("url"):
                continue
            path = os.path.join(SNAP, f"{c['id']}.txt")
            try:
                lines, full = page_lines(c["url"])
            except Exception as e:  # keep the old snapshot when a page can't be read
                status["failed"].append(c["id"])
                failed.append(f"- {c['name']}: {type(e).__name__} {str(e)[:120]} ({c['url']})")
                continue
            with open(os.path.join(cache, f"{c['id']}.txt"), "w", encoding="utf-8") as f:
                f.write(full)
            text = "\n".join(lines) + "\n"
            old = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    old = f.read()
            if old == text:
                continue
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            if old is not None:
                status["changed"].append(c["id"])
            (new if old is None else changed).append(f"- [{c['name']}]({c['url']}): see `snapshots/{c['id']}.txt` in this pull request's file changes")

    with open(os.path.join(ROOT, ".cache", "status.json"), "w") as f:
        json.dump(status, f)
    with open(DATA, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in data) + "\n]\n")

    parts = [f"Weekly check, {pretty(now)}.\n"]
    if changed:
        parts += ["## Pages that changed", "Look at the diff of each snapshot. If the organizer posted new dates or a deadline, edit `conferences.json` in this pull request (remove `deadline_est` once a date is confirmed).", *changed, ""]
    if rolled:
        parts += ["## Rolled forward", "These events are over, so they now show next year's estimated dates.", *rolled, ""]
    if new:
        parts += ["## First snapshot saved", "Nothing to check yet; these pages will be compared from next week on.", *new, ""]
    if failed:
        parts += ["## Could not read", "Check these by hand, or replace the link.", *failed, ""]
    with open(os.path.join(ROOT, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    print("\n".join(parts))


if __name__ == "__main__":
    main()
