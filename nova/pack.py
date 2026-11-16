"""Mod packs: the mods you have installed, packed into a nova:// link (or .novapack file) a friend can import.

A pack only lists mods and versions; NOVA downloads each one from its original source when it's imported.
"""
from __future__ import annotations

import base64
import json
import re
import zlib

from .catalog import Mod, mod_id
from .installer import BEPINEX_ID
from .sources import NEXUS_DOMAIN

SCHEME = "nova"
LINK_PREFIX = f"{SCHEME}://pack/"
FILE_SUFFIX = ".novapack"
_LINK_RE = re.compile(r"nova://pack/([A-Za-z0-9_\-]+=*)")


def pack_title(username: str) -> str:
    username = username.strip()
    return f"{username}'s pack" if username else "NOVA mod pack"


def shareable(rec: dict) -> bool:
    """Installed records a friend can fetch: GitHub or Nexus mods, not hand-installed files or BepInEx."""
    m = rec.get("mod") or {}
    src = m.get("source") or "github"
    if src == "github":
        return bool(m.get("owner") and m.get("repo")) and mod_id(m["owner"], m["repo"]) != BEPINEX_ID
    return src == "nexus" and bool(m.get("ext_id"))


def build(installed: dict[str, dict], username: str, title: str = "") -> dict:
    mods = []
    for rec in installed.values():
        if not shareable(rec):
            continue
        m = rec["mod"]
        entry = {"s": m.get("source") or "github", "n": m.get("name") or m.get("repo") or "", "v": rec.get("version") or ""}
        if entry["s"] == "github":
            entry |= {"o": m["owner"], "r": m["repo"]}
        else:
            entry["x"] = m["ext_id"]
        mods.append(entry)
    mods.sort(key=lambda e: e["n"].lower())
    return {"v": 1, "title": title.strip() or pack_title(username), "by": username.strip(), "mods": mods}


def encode(pack: dict) -> str:
    raw = zlib.compress(json.dumps(pack, separators=(",", ":")).encode(), 9)
    return LINK_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(text: str) -> dict:
    """Read a pack from a nova:// link (anywhere in `text`) or from .novapack JSON. Raises ValueError."""
    text = text.strip()
    if text.startswith("{"):
        pack = json.loads(text)
    else:
        m = _LINK_RE.search(text)
        if not m:
            raise ValueError("No nova://pack/ link found.")
        data = m.group(1).rstrip("=")
        try:
            pack = json.loads(zlib.decompress(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))))
        except (ValueError, zlib.error) as e:
            raise ValueError("That pack link is damaged or cut off.") from e
    if not isinstance(pack, dict) or not isinstance(pack.get("mods"), list):
        raise ValueError("That isn't a NOVA mod pack.")
    pack["mods"] = [e for e in pack["mods"] if isinstance(e, dict) and e.get("s") in ("github", "nexus")
                    and (e.get("x") if e["s"] == "nexus" else e.get("o") and e.get("r"))]
    return pack


def entry_id(e: dict) -> str:
    return mod_id(e["o"], e["r"]) if e["s"] == "github" else f"nexus:{e['x']}"


def entry_mod(e: dict, known: dict[str, Mod]) -> Mod:
    """The catalog's Mod for a pack entry, or a minimal stand-in when this NOVA hasn't indexed it."""
    mid = entry_id(e)
    if mid in known:
        return known[mid]
    if e["s"] == "github":
        return Mod(id=mid, owner=e["o"], repo=e["r"], name=e.get("n") or e["r"],
                   html_url=f"https://github.com/{e['o']}/{e['r']}", authors=[e["o"]])
    return Mod(id=mid, owner="", repo="", name=e.get("n") or f"Nexus mod {e['x']}", source="nexus", ext_id=e["x"],
               html_url=f"https://www.nexusmods.com/{NEXUS_DOMAIN}/mods/{e['x']}")
