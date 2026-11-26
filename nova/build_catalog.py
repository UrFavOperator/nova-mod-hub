"""python -m nova.build_catalog <nova-catalog checkout>: rebuild catalog.json there (run by the scheduled job)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .github import GitHub
from .shared import build


def _load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def main(argv: list[str]) -> int:
    out = Path(argv[1] if len(argv) > 1 else ".")
    target = out / "catalog.json"
    previous = _load(target, None)
    data = build(GitHub(os.environ.get("GITHUB_TOKEN", "")), previous, _load(out / "overrides.json", {}),
                 _load(out / "extras.json", {}))
    before = len((previous or {}).get("mods", []))
    if before and len(data["mods"]) < before * 0.6:
        # a GitHub or Nexus outage, not hundreds of mods vanishing: keep the old list
        print(f"Scan found {len(data['mods'])} mods, down from {before} — not publishing.", file=sys.stderr)
        return 1
    target.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    for name in ("packs.json", "overrides.json", "extras.json"):
        if not (out / name).exists():
            (out / name).write_text("{}\n", encoding="utf-8")
    print(f"Published {len(data['mods'])} mods, {len(data['index'])} numbered.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
