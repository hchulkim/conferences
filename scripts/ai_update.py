"""AI step of the weekly check. Runs after update.py, only when the repository
has an ANTHROPIC_API_KEY secret.

For each event whose dates are still estimated or missing:
1. READ: if its page was fetched this week (and it changed, or was not read in
   the last 4 weeks), Claude reads the page and pulls out the dates of the
   coming edition.
2. FIND: if that gives nothing, and the deadline is coming up or the page could
   not be read, Claude searches the web for the new edition's official page
   (conferences often move to a new site each year).

A value is written into conferences.json only if Claude quotes the line it came
from and that quote is found on the page it names. Everything else is listed in
the pull request for a human to check. Nothing goes live until you merge.

Limits (repository variables or env): MAX_READS (default 40), MAX_FINDS (default 6).
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from update import DATA, ROOT, page_lines, pretty, today  # noqa: E402

MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
CACHE = os.path.join(ROOT, ".cache")
MAX_READS = int(os.environ.get("MAX_READS") or 40)
MAX_FINDS = int(os.environ.get("MAX_FINDS") or 6)
FIND_WINDOW_DAYS = 150  # start searching this long before an estimated deadline

SCHEMA = """Reply with one JSON object and nothing else:
{"found": true or false,          // false if the page has no information on the edition asked about
 "year": 2027,                    // the year of the edition the details are for
 "url": "...",                    // the page the details come from
 "start": "YYYY-MM-DD" or null, "end": "YYYY-MM-DD" or null,
 "deadline": "YYYY-MM-DD" or null, // the submission deadline (paper or abstract), not registration
 "location": "..." or null,        // concise: "Institution, City, Country" or "City, State, USA" (no street addresses)
 "submit": "..." or null,          // brief, e.g. "Paper", "Abstract", "Paper or extended abstract" (not post-acceptance instructions)
 "funding": "..." or null,         // concise note on fees, discounts or grants; null if nothing notable is stated
 "evidence": ["...", "..."],      // short exact quotes, copied character for character from the page, that show each date
 "confidence": "high" | "medium" | "low"}
Only report dates that the page states for that edition. Never guess or carry dates over from another year."""


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def target_year(c, now):
    for k in ("start", "month", "deadline"):
        if c.get(k):
            return int(c[k][:4])
    return now.year + 1


def needs_info(c):
    if c.get("every", 1) > 1 and not c.get("start") and not c.get("month") and not c.get("deadline"):
        return False
    no_dl = c.get("deadline_text") in ("Passed", "—") or c.get("submit") == "—" or (
        c.get("access") == "Invitation" and not c.get("deadline") and not c.get("deadline_text")
    )
    need_dl = (not c.get("deadline") and not no_dl) or bool(c.get("deadline_est"))
    return not c.get("start") or need_dl


def ask(client, prompt, search=False):
    kw = dict(model=MODEL, max_tokens=1500, messages=[{"role": "user", "content": prompt}])
    if search:
        kw["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 4}]
    r = client.messages.create(**kw)
    text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    m = re.findall(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in reply")
    return json.loads(m[-1])


def verified(ans, page_text):
    """Every quote must be on the page, and each reported date's day number must appear in a quote."""
    # Compare letters and digits only: pages often split words across tags
    # ("21<sup>st</sup>" -> "21 st", Google Sites "orga<span>nized</span>").
    page = norm(page_text).replace(" ", "")
    quotes = [q for q in ans.get("evidence") or [] if isinstance(q, str) and len(q.strip()) >= 6]
    if not quotes or not all(norm(q).replace(" ", "") in page for q in quotes):
        return False
    joined = " " + norm(" ".join(quotes)) + " "
    for k in ("start", "deadline"):
        if ans.get(k):
            try:
                day = dt.date.fromisoformat(ans[k]).day
            except ValueError:
                return False
            if not re.search(rf"\b0?{day}(?:st|nd|rd|th)?\b", joined):
                return False
    return True


def sane(ans, c, now):
    y = target_year(c, now)
    try:
        s = dt.date.fromisoformat(ans["start"]) if ans.get("start") else None
        e = dt.date.fromisoformat(ans["end"]) if ans.get("end") else s
        dl = dt.date.fromisoformat(ans["deadline"]) if ans.get("deadline") else None
    except ValueError:
        return False
    if not (s or dl):
        return False
    if s and (s < now or s.year not in (y, y + 1) or (e and e < s)):
        return False
    if dl and s and dl > s:
        return False
    if dl and (now - dl).days > 7:
        return False
    return True


def apply(c, ans, now):
    changes = []
    if ans.get("start"):
        c["start"], c["end"] = ans["start"], ans.get("end") or ans["start"]
        for k in ("month", "dates_note"):
            c.pop(k, None)
        changes.append(f"dates {ans['start']} to {c['end']}")
    if ans.get("deadline"):
        c["deadline"] = ans["deadline"]
        c.pop("deadline_est", None)
        c["deadline_text"] = pretty(dt.date.fromisoformat(ans["deadline"]))
        changes.append(f"deadline {ans['deadline']}")
    for k in ("location", "submit", "funding"):
        if ans.get(k) and ans[k] != c.get(k):
            c[k] = ans[k]
            changes.append(k)
    if ans.get("url") and ans["url"] != c.get("url"):
        c["previous_url"] = c.get("url", "")
        c["url"] = ans["url"]
        changes.append("new official page")
    return changes


def main():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("No ANTHROPIC_API_KEY: skipping the AI step.")
        return
    import anthropic

    client = anthropic.Anthropic()
    now = today()
    with open(DATA, encoding="utf-8") as f:
        data = json.load(f)
    status_path = os.path.join(CACHE, "status.json")
    if os.path.exists(status_path):
        with open(status_path, encoding="utf-8") as f:
            status = json.load(f)
    else:
        status = {"changed": [], "failed": []}
    filled, review, nothing = [], [], []
    reads = finds = 0

    results = {}  # id -> (answer, how, page_text)

    # 1. READ: pages fetched this week that changed, or were not read for 4 weeks.
    for c in data:
        if not needs_info(c) or reads >= MAX_READS:
            continue
        cached = os.path.join(CACHE, "pages", f"{c['id']}.txt")
        last = c.get("last_checked")
        stale = not last or (now - dt.date.fromisoformat(last)).days >= 28
        if not os.path.exists(cached) or not (c["id"] in status["changed"] or stale):
            continue
        reads += 1
        with open(cached, encoding="utf-8") as f:
            page_text = f.read()[:60000]
        current = {k: c.get(k) for k in ("name", "start", "end", "month", "deadline", "deadline_est", "location", "url")}
        try:
            ans = ask(client, f"This is the text of the official page of an economics conference.\nConference: {c['name']}\nWhat we have now: {json.dumps(current)}\nToday is {now.isoformat()}. We want the {target_year(c, now)} edition (or the next upcoming one).\n\n{SCHEMA}\n\nPAGE TEXT ({c['url']}):\n{page_text}")
            ans["url"] = c["url"]  # a read can only confirm the page it read
            results[c["id"]] = (ans, "read its page", page_text)
        except Exception as e:
            review.append(f"- **{c['name']}**: could not read the page with Claude ({type(e).__name__}).")
        c["last_checked"] = now.isoformat()

    # 2. FIND: search the web where reading gave nothing and it is time to look.
    #    Dead links first, then the soonest deadlines.
    def due(c):
        got = c["id"] in results and results[c["id"]][0].get("found")
        if not needs_info(c) or got:
            return None
        dead = c["id"] in status["failed"] or not c.get("url")
        days = (dt.date.fromisoformat(c["deadline"]) - now).days if c.get("deadline") else 9999
        last = c.get("last_checked")
        recently = last and (now - dt.date.fromisoformat(last)).days < 28 and c["id"] not in results
        if dead or days <= FIND_WINDOW_DAYS or (not c.get("deadline") and c["id"] in results):
            return None if recently and not dead else (0 if dead else 1, days)
        return None
    queue = sorted((p, c["id"]) for c in data if (p := due(c)) is not None)
    byid = {c["id"]: c for c in data}
    for _, cid in queue[:MAX_FINDS]:
        c = byid[cid]
        finds += 1
        current = {k: c.get(k) for k in ("name", "start", "end", "month", "deadline", "deadline_est", "location", "url")}
        try:
            ans = ask(client, f"Find the official web page for the {target_year(c, now)} edition of this economics conference, and its dates.\nConference: {c['name']}\nWhat we have now (may be last year's page): {json.dumps(current)}\nToday is {now.isoformat()}. Prefer the organizer's own site over listings and aggregators.\n\n{SCHEMA}", search=True)
            page_text = ""
            if ans.get("found") and ans.get("url"):
                try:
                    page_text = page_lines(ans["url"])[1]
                except Exception:
                    pass
            results[cid] = (ans, "searched the web", page_text)
        except Exception as e:
            review.append(f"- **{c['name']}**: web search failed ({type(e).__name__}).")
        c["last_checked"] = now.isoformat()

    # 3. Apply what checks out; list the rest for a human.
    for cid, (ans, how, page_text) in results.items():
        c = byid[cid]
        if not ans.get("found"):
            nothing.append(f"- {c['name']}: no {target_year(c, now)} details yet ({how}).")
            continue
        quotes = "; ".join(f"“{q}”" for q in (ans.get("evidence") or [])[:3])
        src = ans.get("url") or c.get("url")
        ok_quotes = bool(page_text) and verified(ans, page_text)
        if ok_quotes and sane(ans, c, now) and ans.get("confidence") in ("high", "medium"):
            changes = apply(c, ans, now)
            if changes:
                filled.append(f"- **{c['name']}** ({how}): {', '.join(changes)}. Source: {src}. Evidence: {quotes}")
        else:
            why = ("the page could not be opened to check" if not page_text else "the quoted lines were not found on the page" if not ok_quotes
                   else "the dates did not pass the checks" if not sane(ans, c, now) else "Claude was not confident")
            review.append(f"- **{c['name']}** ({how}): suggests start {ans.get('start')}, deadline {ans.get('deadline')}, page {src}. Not applied because {why}. Evidence: {quotes}")

    with open(DATA, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in data) + "\n]\n")

    parts = []
    if filled:
        parts += ["## Filled in by Claude", "Already written into `conferences.json` in this pull request. Each was checked against a quote from the page; open the source if anything looks off.", *filled, ""]
    if review:
        parts += ["## Suggestions to check by hand", "Not applied. Edit `conferences.json` in this pull request if a suggestion is right.", *review, ""]
    if nothing:
        parts += ["<details><summary>Checked, nothing new yet</summary>", "", *nothing, "", "</details>", ""]
    parts.append(f"_AI step: {reads} pages read, {finds} web searches, model {MODEL}._\n")
    rp = os.path.join(ROOT, "report.md")
    old = ""
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f:
            old = f.read()
    head, _, rest = old.partition("\n")
    with open(rp, "w", encoding="utf-8") as f:
        f.write(head + "\n\n" + "\n".join(parts) + "\n" + rest)
    print("\n".join(parts))


if __name__ == "__main__":
    main()
