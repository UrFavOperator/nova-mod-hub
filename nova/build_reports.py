"""python -m nova.build_reports <nova-catalog checkout>: tally report issues into reports.json there.

Run by .github/workflows/reports.yml in nova-catalog whenever an issue changes. With GITHUB_TOKEN set it also
labels new reports (`report` plus `malicious` or `bug`) so maintainers can filter them.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

from .github import API, USER_AGENT
from .reports import CATALOG_REPO, all_issues, parse, tally


def _label(token: str, number: int, labels: list[str]) -> None:
    req = urllib.request.Request(f"{API}/repos/{CATALOG_REPO}/issues/{number}/labels", method="POST",
                                 data=json.dumps({"labels": labels}).encode(),
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
                                          "Authorization": f"Bearer {token}",
                                          "X-GitHub-Api-Version": "2022-11-28"})
    urllib.request.urlopen(req, timeout=30).close()


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else ".")
    token = os.environ.get("GITHUB_TOKEN", "")
    issues = all_issues(token)
    if token:
        for issue in issues:
            r = parse(issue)
            have = {lb.get("name", "").lower() for lb in issue.get("labels", [])}
            if r and r["open"] and not {"report", r["kind"]} <= have:
                try:
                    _label(token, r["number"], ["report", r["kind"]])
                except Exception as e:  # labels are a convenience; never fail the tally over them
                    print(f"  ! label #{r['number']}: {e}", file=sys.stderr)
    data = tally(issues)
    target = out / "reports.json"
    old = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    if old.get("mods") == data["mods"]:
        print("Reports unchanged.")
        return 0
    target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Reports for {len(data['mods'])} mods.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
