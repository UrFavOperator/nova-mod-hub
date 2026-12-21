"""Community reports: players flag mods as malicious or as having known bugs.

Each report is an issue on the public nova-catalog repo, so it needs a GitHub account (one vote per account,
per mod, per kind) and anyone can read what was said. A workflow in nova-catalog tallies the open issues into
reports.json whenever one is opened, edited, closed or labelled, and every NOVA reads that file.

Maintainers moderate with labels and by closing issues:
  * `confirmed` on a malicious report marks the mod CONFIRMED MALICIOUS (it stays flagged even when closed).
  * closing an issue without `confirmed` retracts it (false report, or the bug was fixed).
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .github import API, RAW, USER_AGENT, GitHub

CATALOG_REPO = "UrFavOperator/nova-catalog"
REPORTS_URL = f"{RAW}/{CATALOG_REPO}/main/reports.json"
NEW_ISSUE_URL = f"https://github.com/{CATALOG_REPO}/issues/new"
ISSUES_URL = f"https://github.com/{CATALOG_REPO}/issues"
FORMAT = 1

KINDS = {"malicious": "Malicious", "bug": "Known bug"}
CONFIRMED = "confirmed"
# a single report could be a grudge; this many separate accounts makes the warning loud
LOUD_AT = 3
_MARKER = re.compile(r"<!--\s*nova-report\s*(\{.*?\})\s*-->", re.S)
_MAX_ITEMS = 25


# ------------------------------------------------------------------ writing a report

def _body(mod_id: str, name: str, kind: str, version: str, details: str, url: str) -> str:
    meta = json.dumps({"id": mod_id, "kind": kind, "version": version}, ensure_ascii=False)
    what = ("This mod contains malicious code or does something harmful"
            if kind == "malicious" else "This mod has a known bug")
    return (f"<!-- nova-report {meta} -->\n"
            f"**Mod:** {name} (`{mod_id}`)\n"
            f"**Version:** {version or 'not specified'}\n"
            f"**Source:** {url or 'n/a'}\n"
            f"**Report:** {what}\n\n"
            f"### What happens\n\n{details.strip() or '_(please describe what you saw)_'}\n\n"
            "---\n_Sent from NOVA. Keep the hidden line at the top so NOVA can count this report. "
            "Close the issue to take your report back._\n")


def title(name: str, kind: str) -> str:
    return f"[{KINDS[kind].upper()}] {name}"


def issue_url(mod_id: str, name: str, kind: str, version: str = "", details: str = "", url: str = "") -> str:
    """A pre-filled 'new issue' page: works for anyone signed in to GitHub, no token needed."""
    q = urllib.parse.urlencode({"title": title(name, kind),
                                "body": _body(mod_id, name, kind, version, details[:3000], url)})
    return f"{NEW_ISSUE_URL}?{q}"


def submit(token: str, mod_id: str, name: str, kind: str, version: str = "", details: str = "",
           url: str = "") -> str:
    """File the report through the API with the user's token. Returns the issue's web URL."""
    body = json.dumps({"title": title(name, kind),
                       "body": _body(mod_id, name, kind, version, details, url)}).encode()
    req = urllib.request.Request(f"{API}/repos/{CATALOG_REPO}/issues", data=body, method="POST",
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
                                          "Authorization": f"Bearer {token}",
                                          "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())["html_url"]
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404, 410, 422):
            raise PermissionError(f"GitHub refused the report ({e.code})") from None
        raise


# ------------------------------------------------------------------ reading reports

def parse(issue: dict) -> dict | None:
    """The report an issue carries, or None if it isn't one."""
    if issue.get("pull_request"):
        return None
    m = _MARKER.search(issue.get("body") or "")
    if not m:
        return None
    try:
        meta = json.loads(m.group(1))
    except ValueError:
        return None
    if meta.get("kind") not in KINDS or not isinstance(meta.get("id"), str) or not meta["id"]:
        return None
    labels = {(lb.get("name") if isinstance(lb, dict) else str(lb)).lower() for lb in issue.get("labels", [])}
    return {"id": meta["id"], "kind": meta["kind"], "version": str(meta.get("version") or "")[:40],
            "user": ((issue.get("user") or {}).get("login") or "").lower(),
            "open": issue.get("state") == "open", "confirmed": CONFIRMED in labels,
            "title": (issue.get("title") or "")[:140], "url": issue.get("html_url", ""),
            "at": issue.get("created_at", ""), "number": issue.get("number", 0)}


def tally(issues: list[dict]) -> dict:
    """reports.json: per mod, unique accounts per kind, a confirmed flag, and the latest reports to read."""
    mods: dict[str, dict] = {}
    voters: dict[tuple[str, str], set[str]] = {}
    for issue in issues:
        r = parse(issue)
        # closed = retracted, rejected or fixed; only a confirmed malicious report outlives its issue
        if not r or not (r["open"] or (r["confirmed"] and r["kind"] == "malicious")):
            continue
        entry = mods.setdefault(r["id"], {"malicious": 0, "bug": 0, "confirmed": False, "items": []})
        if r["kind"] == "malicious" and r["confirmed"]:
            entry["confirmed"] = True
        who = voters.setdefault((r["id"], r["kind"]), set())
        if r["user"] not in who:
            who.add(r["user"])
            entry[r["kind"]] += 1
        entry["items"].append({k: r[k] for k in ("kind", "version", "title", "url", "at", "confirmed", "open")})
    for entry in mods.values():
        entry["items"].sort(key=lambda i: i["at"], reverse=True)
        del entry["items"][_MAX_ITEMS:]
    return {"format": FORMAT, "generated_at": int(time.time()), "mods": mods}


def all_issues(token: str = "", log=print) -> list[dict]:
    """Every issue in nova-catalog (open and closed), through the API."""
    out, page = [], 1
    while True:
        req = urllib.request.Request(
            f"{API}/repos/{CATALOG_REPO}/issues?state=all&per_page=100&page={page}",
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     **({"Authorization": f"Bearer {token}"} if token else {})})
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch = json.loads(resp.read())
        out += batch
        if len(batch) < 100 or page >= 50:
            break
        page += 1
    log(f"Read {len(out)} issues")
    return out


def fetch(gh: GitHub, ttl: float = 900) -> dict[str, dict]:
    data = gh.get_json(REPORTS_URL, ttl=ttl)
    return data.get("mods", {}) if data.get("format") == FORMAT else {}


# ------------------------------------------------------------------ what the app shows

def level(entry: dict | None) -> str:
    """"confirmed" | "malicious" (3+ accounts) | "suspect" (1-2) | "bugs" | "" for a mod's reports."""
    if not entry:
        return ""
    if entry.get("confirmed"):
        return "confirmed"
    n = entry.get("malicious", 0)
    if n >= LOUD_AT:
        return "malicious"
    if n:
        return "suspect"
    return "bugs" if entry.get("bug") else ""


def summary(entry: dict | None) -> str:
    if not entry:
        return ""
    bits = []
    if entry.get("confirmed"):
        bits.append("CONFIRMED MALICIOUS by the NOVA maintainers")
    n = entry.get("malicious", 0)
    if n:
        bits.append(f"reported malicious by {n} player{'s' if n != 1 else ''}")
    b = entry.get("bug", 0)
    if b:
        bits.append(f"{b} open bug report{'s' if b != 1 else ''}")
    return " · ".join(bits)
