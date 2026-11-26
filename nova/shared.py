"""The shared NOVA mod list.

A scheduled job (.github/workflows/catalog.yml) runs the full scan every few hours and publishes the result to
the public nova-catalog repo. Every NOVA downloads that list instead of searching GitHub itself, and pack codes
refer to mods by the permanent numbers the list hands out.
"""
from __future__ import annotations

import base64
import json
import secrets
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import catalog
from . import sources as S
from .catalog import Mod
from .github import API, RAW, USER_AGENT, GitHub
from .installer import release_packages
from .pack import _B32, PUBLISHED_PREFIX, norm_version

CATALOG_REPO = "UrFavOperator/nova-catalog"
CATALOG_URL = f"{RAW}/{CATALOG_REPO}/main/catalog.json"
PACKS_URL = f"{RAW}/{CATALOG_REPO}/main/packs.json"
FORMAT = 1


def scan(gh: GitHub, extra_queries=(), use_registry: bool = True, force: bool = False, log=print) -> list[Mod]:
    """Everything NOVA lists: GitHub mods, Nexus mods and the most subscribed Workshop items."""
    mods = catalog.discover(gh, extra_queries, use_registry, force=force, log=log)
    ttl = 0 if force else 6 * 3600
    log("Scanning Nexus Mods")
    try:
        mods += S.nexus_mods(gh, ttl=ttl)
    except Exception as e:  # one source being down shouldn't sink the scan
        log(f"  ! Nexus: {e}")
    log("Scanning the Steam Workshop (most subscribed)")
    for page in (1, 2, 3):
        try:
            items, _ = S.workshop_query(gh, page, excluded=(S.LIVERY_TAG,), sort="totaluniquesubscribers",
                                        ttl=ttl or 6 * 3600)
        except Exception as e:
            log(f"  ! Workshop: {e}")
            break
        mods += items
    return mods


def _versions(gh: GitHub, mod: Mod) -> list[str]:
    """Every version a mod has published, oldest first."""
    if mod.source == "nexus":
        files = S.nexus_details(gh, mod).get("files", [])
        found = [f.get("version") or "" for f in sorted(files, key=lambda f: int(f.get("date") or 0))]
    else:
        found = [p.version for p in reversed(release_packages(mod, gh.releases(mod.owner, mod.repo)))]
    return list(dict.fromkeys(v for v in map(norm_version, found) if v))


def _ref(m: Mod) -> dict:
    """What a pack code needs to find a mod again, even after it drops out of the scan."""
    ref = {"id": m.id, "s": m.source, "n": m.name}
    if m.source == "nexus":
        ref["x"] = m.ext_id
    else:
        ref |= {"o": m.owner, "r": m.repo}
    return ref


def build(gh: GitHub, previous: dict | None, overrides: dict[str, str], log=print) -> dict:
    """Scan everything and number it. Numbers and version positions never change once handed out."""
    previous = previous or {}
    index: dict[str, dict] = previous.get("index", {})        # "number" -> mod ref, never reused
    numbers = {ref["id"]: int(n) for n, ref in index.items()}
    versions: dict[str, list[str]] = previous.get("versions", {})
    mods = scan(gh, use_registry=True, force=True, log=log)
    for m in mods:
        if m.id in overrides:
            m.category = overrides[m.id]
    codable = [m for m in mods if m.source in ("github", "nexus")]
    next_no = max(map(int, index), default=0) + 1
    for m in sorted(codable, key=lambda m: m.created_at or m.updated_at or "~"):
        if m.id not in numbers:
            numbers[m.id] = next_no
            next_no += 1
        index[str(numbers[m.id])] = _ref(m)

    log(f"Reading versions for {len(codable)} mods")

    def versions_of(m):
        try:
            return m.id, _versions(gh, m)
        except Exception as e:
            log(f"  ! versions for {m.id}: {e}")
            return m.id, []

    with ThreadPoolExecutor(max_workers=8) as pool:
        for mid, found in pool.map(versions_of, codable):
            known = versions.setdefault(mid, [])
            known += [v for v in found if v not in known]  # append only: positions are part of old codes
    return {"format": FORMAT, "generated_at": int(time.time()),
            "mods": [m.to_dict() for m in mods], "index": index, "versions": versions}


def fetch(gh: GitHub, ttl: float = 3600) -> dict:
    data = gh.get_json(CATALOG_URL, ttl=ttl)
    if data.get("format") != FORMAT:
        raise ValueError("This NOVA is too old for the shared mod list — update NOVA.")
    return data


def fetch_packs(gh: GitHub, ttl: float = 300) -> dict:
    return gh.get_json(PACKS_URL, ttl=ttl)


def mods_from(data: dict) -> list[Mod]:
    return [Mod.from_dict(d) for d in data.get("mods", [])]


# ---------------------------------------------------------------- developer publishing

def _contents(token: str, path: str, method: str = "GET", body: dict | None = None) -> dict:
    req = urllib.request.Request(f"{API}/repos/{CATALOG_REPO}/contents/{path}", method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
                                          "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise RuntimeError(f"GitHub refused ({e.code}). The developer token needs Contents: read and write on "
                               f"{CATALOG_REPO}.") from None
        raise


def _update_json(token: str, path: str, change, message: str):
    """Read a JSON file from the catalog repo, change it, write it back (retrying if someone else wrote first)."""
    for _ in range(3):
        cur = _contents(token, path)
        data = json.loads(base64.b64decode(cur["content"]))
        result = change(data)
        body = {"message": message, "sha": cur["sha"],
                "content": base64.b64encode((json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode()).decode()}
        try:
            _contents(token, path, "PUT", body)
            return result
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise
    raise RuntimeError("The shared list kept changing underneath us — try again.")


def publish_pack(token: str, pack: dict) -> str:
    """Store `pack` in packs.json and return its short code, e.g. NOVA-K7QX."""
    def add(packs):
        while True:
            key = "".join(secrets.choice(_B32) for _ in range(4))
            if key not in packs:
                packs[key] = pack | {"published_at": int(time.time())}
                return f"{PUBLISHED_PREFIX}-{key}"
    return _update_json(token, "packs.json", add, f"Publish {pack.get('title') or 'mod pack'}")


def publish_overrides(token: str, overrides: dict[str, str]) -> None:
    _update_json(token, "overrides.json", lambda data: data.update(overrides),
                 f"Category fixes ({len(overrides)})")
