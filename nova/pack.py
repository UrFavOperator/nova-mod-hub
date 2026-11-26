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


def norm_version(v: str) -> str:
    return (v or "").strip().lstrip("vV")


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


# ---------------------------------------------------------------- short codes
#
# A code lists mods by their permanent number in the shared mod list (nova.shared), so it only holds numbers:
#   10-bit checksum | format (3 bits) | username | mod count | gaps between sorted mod numbers | version picks
# Numbers use Elias gamma coding (small numbers take few bits), then the bits are written in Crockford base32
# (no I, L, O or U, so codes survive being read out loud) in groups of four: NOVA-XXXX-XXXX-...

CODE_PREFIX = "NOVA"
PUBLISHED_PREFIX = "PACK"  # developer-published packs stored in the shared list
_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_B32_IN = {c: i for i, c in enumerate(_B32)} | {"O": 0, "I": 1, "L": 1}
_NAME_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 _"
_CODE_FORMAT = 1
_PUBLISHED_RE = re.compile(rf"\b{PUBLISHED_PREFIX}-([0-9A-Za-z]{{4,8}})\b", re.I)
_CODE_RE = re.compile(r"\b(?:NOVA|NV)((?:-[0-9A-Za-z]{1,5})+)", re.I)  # NV-XXXXX: early test codes


def _gamma(n: int) -> str:
    b = bin(n)[2:]
    return "0" * (len(b) - 1) + b


class _Bits:
    def __init__(self, bits: str):
        self.bits, self.pos = bits, 0

    def read(self, n: int) -> int:
        if self.pos + n > len(self.bits):
            raise ValueError("That code is cut off.")
        v = int(self.bits[self.pos:self.pos + n], 2)
        self.pos += n
        return v

    def gamma(self) -> int:
        zeros = 0
        while self.read(1) == 0:
            zeros += 1
            if zeros > 32:
                raise ValueError("That code is damaged.")
        return (1 << zeros) | (self.read(zeros) if zeros else 0)


def _check(bits: str) -> int:
    return zlib.crc32(bits.encode()) & 0x3FF


def clean_name(name: str) -> str:
    return "".join(c for c in name if c in _NAME_CHARS)[:24].strip()


def to_code(pack: dict, shared: dict) -> str | None:
    """Short code for `pack`, or None when a mod or version is newer than the shared list (use the link)."""
    numbers = {ref["id"]: int(n) for n, ref in shared.get("index", {}).items()}
    versions = shared.get("versions", {})
    picks = []
    for e in pack["mods"]:
        mid = entry_id(e)
        if mid not in numbers:
            return None
        v = norm_version(e.get("v", ""))
        if v.startswith("source@"):
            v = ""  # a repository snapshot, not a release: the friend gets the latest
        known = versions.get(mid, [])
        if v and v not in known:
            return None
        picks.append((numbers[mid], known.index(v) + 1 if v else 0))
    picks.sort()
    name = clean_name(pack.get("by", ""))
    bits = format(_CODE_FORMAT, "03b") + _gamma(len(name) + 1)
    bits += "".join(format(_NAME_CHARS.index(c), "06b") for c in name)
    bits += _gamma(len(picks) + 1)
    prev = 0
    for no, _ in picks:
        bits += _gamma(no - prev)  # numbers are unique and >= 1, so every gap is >= 1
        prev = no
    bits += "".join(_gamma(vi + 1) for _, vi in picks)
    bits += "0" * (-(len(bits) + 10) % 5)
    bits = format(_check(bits), "010b") + bits
    chars = "".join(_B32[int(bits[i:i + 5], 2)] for i in range(0, len(bits), 5))
    return "-".join([CODE_PREFIX] + [chars[i:i + 4] for i in range(0, len(chars), 4)])


def from_code(code: str, shared: dict) -> dict:
    m = _CODE_RE.search(code)
    if not m:
        raise ValueError("That isn't a NOVA pack code.")
    try:
        bits = "".join(format(_B32_IN[c], "05b") for c in m.group(1).replace("-", "").upper())
    except KeyError as e:
        raise ValueError(f"'{e.args[0]}' can't be in a pack code — check for typos.") from None
    if len(bits) < 15 or int(bits[:10], 2) != _check(bits[10:]):
        raise ValueError("That code has a typo — double-check it against the original.")
    r = _Bits(bits[10:])
    if r.read(3) != _CODE_FORMAT:
        raise ValueError("That code was made by a newer NOVA — update NOVA.")
    name = "".join(_NAME_CHARS[r.read(6)] for _ in range(r.gamma() - 1))
    count = r.gamma() - 1
    nos, prev = [], 0
    for _ in range(count):
        prev += r.gamma()
        nos.append(prev)
    index, versions = shared.get("index", {}), shared.get("versions", {})
    mods = []
    for no in nos:
        vi = r.gamma() - 1
        ref = index.get(str(no))
        if ref is None:
            raise ValueError("That code uses mods your mod list doesn't have yet — rescan, then try again.")
        known = versions.get(ref["id"], [])
        if vi > len(known):
            raise ValueError("That code uses versions your mod list doesn't have yet — rescan, then try again.")
        e = {k: ref[k] for k in ("s", "n", "o", "r", "x") if k in ref}
        e["v"] = known[vi - 1] if vi else ""
        mods.append(e)
    return {"v": 1, "title": pack_title(name), "by": name, "mods": mods}


def published_code(text: str) -> str | None:
    m = _PUBLISHED_RE.search(text)
    return m.group(1).upper() if m else None


def code_kind(text: str) -> str:
    """'link', 'file', 'published', 'code' or '' for whatever was pasted into the import box."""
    t = text.strip()
    if t.startswith("{"):
        return "file"
    if LINK_PREFIX in t:
        return "link"
    if published_code(t):
        return "published"
    if _CODE_RE.search(t):
        return "code"
    return ""
