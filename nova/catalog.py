"""Discovers Nuclear Option mods on GitHub, sorts them into categories and parses README content."""
from __future__ import annotations

import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from .github import RAW, GitHub, NotFound

REGISTRY_URL = f"{RAW}/KopterBuzz/NOMNOM/main/manifest/manifest.json"

CATEGORIES = [
    ("all", "ALL"),
    ("planes", "PLANES"),
    ("ships", "SHIPS"),
    ("maps", "MAPS"),
    ("missions", "MISSIONS"),
    ("weapons", "WEAPONS"),
    ("gameplay", "GAMEPLAY"),
    ("singleplayer", "SINGLE PLAYER ONLY"),
    ("sandbox", "SANDBOX"),
    ("toys", "TOYS"),
    ("tools", "TOOLS"),
]
CATEGORY_LABEL = dict(CATEGORIES) | {"liveries": "LIVERY"}
SOURCE_LABEL = {"github": "GITHUB", "nexus": "NEXUS", "workshop": "WORKSHOP", "local": "LOCAL"}

# Search queries run against GitHub. Repos must still pass `_is_relevant`.
SEARCH_QUERIES = [
    '"nuclear option" in:name,description,topics',
    "nuclearoption in:name,description,topics",
    "topic:nuclear-option",
    "topic:nuclearoption",
    '"nuclear option" bepinex in:readme',
    '"nuclear option" mod in:readme',
    "blueprinter nuclear",
]

_GAME_TERMS = ("nuclear option", "nuclearoption", "nuclear-option", "nuclear_option")
_MOD_TERMS = ("bepinex", "mod", "plugin", "blueprint", "nobp", "harmony", "shockfront")
_OTHER_GAMES = ("factorio", "minecraft", "kerbal", "ksp", "rimworld", "stellaris", "hearts of iron",
                "hoi4", "civilization", "arma 3", "fallout", "terraria", "garry", "gmod", "roblox",
                "space engineers", "stormworks", "europa universalis", "victoria 3", "skyrim", "valheim", "sea power", "dcs world", "war thunder")

# keyword -> weight; scored against name/topics/tags (x3) and description (x1)
_CATEGORY_KEYWORDS: dict[str, dict[str, int]] = {
    "planes": {"aircraft": 3, "plane": 3, "jet": 2, "fighter": 3, "bomber": 3, "helicopter": 3,
               "heli": 2, "airframe": 3, "blueprinter": 2, "nobp": 3, "cockpit": 1, "livery": 2,
               "mig-": 3, "mig29": 3, "su-": 2, "sukhoi": 3, "f-14": 3, "f-15": 3, "f-16": 3,
               "f-22": 3, "f-35": 3, "a-10": 3, "b-52": 3, "b52": 3, "tornado": 2, "eurofighter": 3,
               "rafale": 3, "gripen": 3, "hangar": 1, "vtol": 2, "drone": 1, "awacs": 2, "tanker": 1},
    "ships": {"ship": 3, "ships": 3, "naval": 3, "navy": 3, "boat": 3, "boats": 2, "vessel": 3,
              "warship": 3, "carrier": 2, "destroyer": 3, "frigate": 3, "cruiser": 3, "corvette": 3,
              "battleship": 3, "submarine": 3, "patrol boat": 3, "fleet": 2, "lha": 2, "amphibious": 2},
    "maps": {"map": 3, "maps": 3, "terrain": 3, "island": 2, "airfield": 2, "airbase": 2,
             "theater": 2, "theatre": 2, "scenery": 2, "heightmap": 3, "custommaps": 3},
    "missions": {"mission": 3, "missions": 3, "campaign": 3, "scenario": 3, "briefing": 2,
                 "objective": 1, "coop": 1},
    "weapons": {"weapon": 3, "weapons": 3, "missile": 3, "bomb": 3, "munition": 3, "gun": 2,
                "cannon": 2, "rocket": 2, "ordnance": 3, "warhead": 3, "nuke": 2, "payload": 1,
                "pod": 1, "armament": 3, "loadout": 2, "torpedo": 3, "laser": 1},
    "sandbox": {"sandbox": 4, "editor": 2, "spawn": 3, "spawner": 3, "creative": 2, "freeflight": 3,
                "free flight": 3, "debug": 1},
    "toys": {"toy": 4, "toys": 4, "fun": 2, "meme": 3, "silly": 3, "joke": 3, "funny": 3,
             "easter egg": 3, "music": 2, "radio": 2, "cosmetic": 2, "mirror": 2, "mirrors": 2,
             "voice pack": 2, "voicepack": 2, "sound": 1, "paint": 1, "skin": 1},
    "tools": {"library": 4, "framework": 4, "api": 2, "lib": 2, "manager": 3, "registry": 3,
              "tool": 2, "tools": 2, "utility": 2, "template": 3, "sdk": 3, "launcher": 3,
              "configurationmanager": 3, "manifest": 2, "modding": 1, "unity explorer": 3},
    "gameplay": {"gameplay": 4, "ai": 1, "hud": 2, "autopilot": 3, "physics": 2, "balance": 2,
                 "difficulty": 2, "realism": 2, "realistic": 2, "vr": 2, "camera": 2, "radar": 2,
                 "ui": 1, "multiplayer": 2, "server": 1, "overhaul": 2, "flight model": 2,
                 "gauges": 2, "instrument": 2, "damage": 1, "fuel": 1, "keybind": 1, "tweak": 1},
}

# NOMNOM tags map straight to a category
_REGISTRY_TAG_CATEGORY = {"aircraft": "planes", "vehicle": "planes", "ship": "ships", "ships": "ships",
                          "naval": "ships", "boat": "ships",
                          "map": "maps", "maps": "maps", "terrain": "maps",
                          "mission": "missions", "missions": "missions", "campaign": "missions",
                          "weapon": "weapons", "weapons": "weapons", "missile": "weapons",
                          "sandbox": "sandbox", "cheat": "singleplayer",
                          "voicepack": "toys", "cosmetic": "toys", "flavor": "toys", "flavour": "toys",
                          "fun": "toys", "toy": "toys",
                          "library": "tools", "framework": "tools", "tool": "tools", "utility": "tools",
                          "gameplay": "gameplay", "qol": "gameplay", "hud": "gameplay"}
_TAG_PRIORITY = ["singleplayer", "ships", "planes", "maps", "missions", "weapons", "sandbox", "toys", "tools",
                 "gameplay"]

# Mods that give an advantage over other players. They're filed under SINGLE PLAYER ONLY and every match is shown
# on the mod, so players know what it does (cheat, god mode, trainer...) before installing it.
_ADVANTAGE = [
    (r"cheat(s|ing|er)?", "CHEAT"),
    (r"god ?mode", "GOD MODE"),
    (r"(?<!jet )(?<!advanced )(?<!basic )trainer(?! (jet|aircraft|plane)s?)", "TRAINER"),
    (r"(infinite|unlimited) (ammo|ammunition|missiles|weapons|munitions)", "UNLIMITED AMMO"),
    (r"(infinite|unlimited) fuel", "UNLIMITED FUEL"),
    (r"(infinite|unlimited) (money|funds|cash|credits|points)", "UNLIMITED FUNDS"),
    (r"(infinite|unlimited) (flares|chaff|countermeasures)", "UNLIMITED COUNTERMEASURES"),
    (r"invincib\w*|invulnerab\w*|takes? no damage|(player|aircraft|plane) (is |becomes )?indestructible",
     "INVINCIBLE"),
    (r"aim ?bot|auto[- ]?aim", "AIMBOT"),
    (r"auto[- ]?lock(ing)?", "AUTO LOCK"),
    (r"wall ?hack|see enemies|reveal (all )?(enemies|targets|units)", "REVEALS ENEMIES"),
    (r"speed ?hack", "SPEED HACK"),
    (r"unlock (all|every)", "UNLOCK ALL"),
    (r"spawn (any|anything|unlimited)", "SPAWN ANYTHING"),
]
_SOURCE_HOSTS = ("github.com/", "gitlab.com/", "codeberg.org/", "bitbucket.org/", "sourcehut.org/", "sr.ht/")


@dataclass
class Mod:
    id: str
    owner: str
    repo: str
    name: str
    description: str = ""
    stars: int = 0
    updated_at: str = ""
    created_at: str = ""       # first published; feeds the NEWEST sort
    topics: list[str] = field(default_factory=list)
    branch: str = "main"
    html_url: str = ""
    homepage: str = ""
    license: str = ""
    avatar: str = ""
    image: str = ""
    authors: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    category: str = "gameplay"
    registry: bool = False
    registry_id: str = ""
    artifacts: list[dict] = field(default_factory=list)
    downloads: int = 0
    ai_assisted: bool = False
    archived: bool = False
    source: str = "github"     # github | nexus | workshop | local
    ext_id: str = ""           # Nexus mod id / Workshop item id
    version: str = ""          # latest version as the source reports it (Nexus)
    aircraft: str = ""         # liveries: the plane they paint
    kind: str = ""             # workshop: livery | mission | item
    creator_id: str = ""       # workshop: SteamID64 of the author

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Mod":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def creator_key(mod: Mod) -> str:
    """Who made a mod, as NOVA remembers favorite/blocked creators: per site, since names differ across sites."""
    if mod.source == "local" or mod.id.startswith("local:"):
        return ""
    who = mod.creator_id if mod.source == "workshop" and mod.creator_id else mod.owner
    who = (who or "").strip().lower()
    return f"{mod.source}:{who}" if who else ""


def mod_id(owner: str, repo: str) -> str:
    return f"{owner}/{repo}".lower()


# ---------------------------------------------------------------- classification

def _haystack(*parts) -> str:
    return " ".join(p for p in parts if p).lower().replace("_", " ")


def advantages(mod: Mod) -> list[str]:
    """What a mod does that gives an edge over other players: ["CHEAT", "GOD MODE", ...] (empty if nothing)."""
    if mod.kind in ("livery", "mission"):
        return []
    text = _haystack(mod.name, mod.repo, mod.description, " ".join(mod.topics), " ".join(mod.tags))
    found = [lab for pat, lab in _ADVANTAGE if re.search(r"(?<![a-z])" + pat + r"(?![a-z])", text)]
    return list(dict.fromkeys(found))


def no_source(mod: Mod) -> bool:
    """A Nexus mod with no link to its source code (GitHub mods are their source; Workshop items are assets)."""
    if mod.source != "nexus":
        return False
    text = f"{mod.description} {mod.homepage} {mod.html_url if 'nexusmods' not in mod.html_url else ''}".lower()
    return not any(h in text for h in _SOURCE_HOSTS)


def categorize(mod: Mod) -> str:
    if advantages(mod):
        return "singleplayer"
    tagged = {_REGISTRY_TAG_CATEGORY.get(t.lower()) for t in mod.tags} - {None}
    for cat in _TAG_PRIORITY:
        if cat in tagged:
            return cat
    strong = _haystack(mod.name, mod.repo, " ".join(mod.topics), " ".join(mod.tags))
    weak = _haystack(mod.description)
    scores = {}
    for cat, words in _CATEGORY_KEYWORDS.items():
        s = 0
        for w, weight in words.items():
            pat = r"(?<![a-z])" + re.escape(w) + (r"" if w.endswith("-") else r"(?![a-z])")
            if re.search(pat, strong):
                s += weight * 3
            if re.search(pat, weak):
                s += weight
        scores[cat] = s
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "gameplay"


def _relevance(item: dict) -> str:
    """'yes', 'no', or 'check' (only the README mentions the game, so read it to decide)."""
    if item.get("fork") or item["name"].lower() == item["owner"]["login"].lower():
        return "no"  # forks and GitHub profile READMEs
    text = _haystack(item.get("name"), item.get("description"), " ".join(item.get("topics") or []))
    if any(g in text for g in _OTHER_GAMES) or item.get("name", "").lower().startswith("awesome"):
        return "no"
    if any(t in text for t in _GAME_TERMS):
        return "yes"
    return "check"


_NO_SIGNALS = ("bepinex", "blueprinter", ".nobp", "shockfront", "boscali", "heartland",
               "nuclearoption", "nuclear option mod", "nuclear option/")


def _readme_confirms(gh: GitHub, item: dict) -> bool:
    raw = gh.readme(item["owner"]["login"], item["name"], item.get("default_branch") or "main")
    md = raw.lower()
    # the proper noun, not the idiom "the nuclear option"
    if "Nuclear Option" not in raw and "nuclearoption" not in md and "nuclear-option" not in md:
        return False
    if not any(s in md for s in _NO_SIGNALS):
        return False
    # hubs/egg collections that list dozens of games
    return sum(md.count(g) for g in _OTHER_GAMES) < 3 and md.count("steam_appid") < 3


def _mod_from_search(item: dict) -> Mod:
    owner = item["owner"]["login"]
    return Mod(
        id=mod_id(owner, item["name"]), owner=owner, repo=item["name"],
        name=item["name"].replace("_", " ").replace("-", " ").strip(),
        description=item.get("description") or "", stars=item.get("stargazers_count", 0),
        updated_at=item.get("pushed_at") or item.get("updated_at") or "",
        created_at=item.get("created_at") or "",
        topics=item.get("topics") or [], branch=item.get("default_branch") or "main",
        html_url=item.get("html_url", ""), homepage=item.get("homepage") or "",
        license=(item.get("license") or {}).get("spdx_id") or "",
        avatar=item["owner"].get("avatar_url", ""), authors=[owner],
        archived=bool(item.get("archived")),
    )


def _merge_registry(mods: dict[str, Mod], entries: list[dict]) -> None:
    for e in entries:
        owner, repo = e.get("githubOwner"), e.get("githubRepoName")
        if not owner or not repo:
            continue
        key = mod_id(owner, repo)
        m = mods.get(key)
        if m is None:
            m = Mod(id=key, owner=owner, repo=repo, name=e.get("displayName") or repo,
                    html_url=f"https://github.com/{owner}/{repo}",
                    avatar=f"https://github.com/{owner}.png?size=80", authors=[owner])
            mods[key] = m
        m.registry = True
        m.registry_id = e.get("id", "")
        m.name = e.get("displayName") or m.name
        m.description = e.get("description") or m.description
        m.tags = [t for t in e.get("tags", []) if t.lower() != "mod"]
        m.artifacts = e.get("artifacts", [])
        m.downloads = int(e.get("downloadCount") or 0)
        m.image = e.get("imageUrl") or m.image
        m.ai_assisted = str(e.get("isAiAssisted", "")).lower() == "true"
        authors = [a for a in e.get("authors", []) if a]
        if authors:
            m.authors = list(dict.fromkeys([m.owner] + authors))


def _safe_confirm(gh: GitHub, item: dict) -> bool:
    try:
        return _readme_confirms(gh, item)
    except Exception:
        return False


def discover(gh: GitHub, extra_queries: list[str] = (), use_registry: bool = True,
             force: bool = False, log=print) -> list[Mod]:
    ttl = 0 if force else 6 * 3600
    mods: dict[str, Mod] = {}
    to_check: dict[str, dict] = {}
    errors: list[str] = []
    for q in list(SEARCH_QUERIES) + list(extra_queries):
        log(f"Scanning GitHub: {q}")
        try:
            items = gh.search_repos(q, ttl=ttl)
        except Exception as e:  # keep going with whatever we have
            errors.append(str(e))
            log(f"  ! {e}")
            continue
        for it in items:
            verdict = _relevance(it)
            if verdict == "yes":
                m = _mod_from_search(it)
                mods.setdefault(m.id, m)
            elif verdict == "check":
                to_check.setdefault(mod_id(it["owner"]["login"], it["name"]), it)
    to_check = {k: v for k, v in to_check.items() if k not in mods}
    if to_check:
        log(f"Verifying {len(to_check)} README-only matches")
        with ThreadPoolExecutor(max_workers=8) as pool:
            verdicts = pool.map(lambda it: _safe_confirm(gh, it), to_check.values())
            for it, ok in zip(to_check.values(), verdicts):
                if ok:
                    m = _mod_from_search(it)
                    mods[m.id] = m
    if use_registry:
        log("Merging NOMNOM registry metadata")
        try:
            _merge_registry(mods, gh.get_json(REGISTRY_URL, ttl=ttl or 3 * 3600))
        except Exception as e:
            errors.append(str(e))
            log(f"  ! registry: {e}")
    for m in mods.values():
        m.category = categorize(m)
    if not mods and errors:
        raise RuntimeError(errors[0])
    return sorted(mods.values(), key=lambda m: (-m.stars, m.name.lower()))


# ---------------------------------------------------------------- README parsing

_BADGE_HOSTS = ("shields.io", "badgen.net", "badge", "ko-fi.com", "travis-ci", "codecov",
                "/workflows/", "buymeacoffee", "discordapp.com/api/guilds", "githubusercontent.com/u/")
_MD_IMG = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)[^)]*\)")
_HTML_IMG = re.compile(r"<img[^>]*?src\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.I)
_REF_IMG = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+\.(?:png|jpe?g|gif|webp))", re.I | re.M)


def _resolve(url: str, mod: Mod) -> str | None:
    url = url.strip()
    if not url or url.startswith(("data:", "#")):
        return None
    low = url.lower()
    if any(b in low for b in _BADGE_HOSTS) or low.endswith(".svg"):
        return None
    if low.startswith("//"):
        url = "https:" + url
    if url.startswith(("http://", "https://")):
        m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/(.+)", url)
        if m:
            return f"{RAW}/{m.group(1)}/{m.group(2)}/{m.group(3)}".split("?")[0]
        return url
    path = url.split("#")[0].split("?")[0].lstrip("./").lstrip("/")
    return f"{RAW}/{mod.owner}/{mod.repo}/{mod.branch}/{urllib.parse.quote(path)}"


def readme_images(md: str, mod: Mod) -> list[str]:
    found = _MD_IMG.findall(md) + _HTML_IMG.findall(md) + _REF_IMG.findall(md)
    out = []
    for u in found:
        r = _resolve(u, mod)
        if r and r not in out:
            out.append(r)
    return out[:12]


def readme_for_display(md: str) -> str:
    md = _MD_IMG.sub("", md)
    md = _HTML_IMG.sub("", md)
    md = re.sub(r"<(/?)(p|div|picture|source|a)[^>]*>", "", md, flags=re.I)
    md = re.sub(r"\[\s*\]\([^)]*\)", "", md)  # links left empty after image removal
    return md.strip()


_SPEC_KEYS = ("speed", "mach", "thrust", "weight", "mass", "mtow", "range", "ceiling", "altitude",
              "engine", "crew", "armament", "weapons", "hardpoint", "pylon", "wingspan", "span",
              "length", "height", "payload", "fuel", "climb", "role", "faction", "rank", "cost",
              "g limit", "g-limit", "radar", "rcs", "stealth", "cruise", "manufacturer", "gun",
              "first flight", "afterburner", "turn rate", "stall", "seats", "rotor")
_SPEC_LINE = re.compile(r"^\s*(?:[-*+]|\d+\.)?\s*\**_?([A-Za-z][A-Za-z0-9 /().'-]{1,32}?)_?\**\s*[:：]\s*\**\s*(.+?)\s*$")


def _clean(s: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"<[^>]+>", "", s)
    return s.replace("**", "").replace("__", "").replace("`", "").strip(" |*_")


def _is_spec_key(k: str) -> bool:
    k = k.lower()
    return any(s in k for s in _SPEC_KEYS)


def readme_specs(md: str) -> list[tuple[str, str]]:
    specs: list[tuple[str, str]] = []
    seen = set()

    def add(k, v):
        k, v = _clean(k), _clean(v)
        if k and v and len(v) < 120 and k.lower() not in seen:
            seen.add(k.lower())
            specs.append((k, v))

    lines = md.splitlines()
    in_spec_section = False
    i = 0
    while i < len(lines):
        line = lines[i]
        h = re.match(r"^\s*#{1,6}\s*(.+)", line)
        if h:
            in_spec_section = bool(re.search(r"spec|stat|performance|characteristic|data|loadout",
                                             h.group(1), re.I))
        if line.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            if len(header) == 2 and (in_spec_section or any(_is_spec_key(r[0]) for r in rows if r)):
                for r in rows:
                    if len(r) >= 2 and (in_spec_section or _is_spec_key(r[0])):
                        add(r[0], r[1])
            elif len(rows) == 1 and sum(_is_spec_key(c) for c in header) >= 2:
                for k, v in zip(header, rows[0]):
                    add(k, v)
            i = j
            continue
        m = _SPEC_LINE.match(line)
        if m and (_is_spec_key(m.group(1)) or (in_spec_section and len(m.group(1)) < 24)):
            add(m.group(1), m.group(2))
        i += 1
    return specs[:24]


def fetch_details(gh: GitHub, mod: Mod) -> dict:
    md = gh.readme(mod.owner, mod.repo, mod.branch)
    try:
        releases = gh.releases(mod.owner, mod.repo)
    except NotFound:
        releases = []
    except Exception as e:
        releases = []
        err = str(e)
    else:
        err = ""
    images = ([mod.image] if mod.image else []) + readme_images(md, mod)
    # release notes and image assets (Blueprinter mods often attach a *.preview.jpg)
    for rel in releases[:3]:
        images += readme_images(rel.get("body") or "", mod)
        images += [a["browser_download_url"] for a in rel.get("assets", [])
                   if a["name"].lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))]
    return {
        "readme": readme_for_display(md),
        "images": list(dict.fromkeys(images))[:16],
        "specs": readme_specs(md),
        "releases": releases,
        "release_error": err,
    }
