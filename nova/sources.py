"""Mods from Nexus Mods and the Steam Workshop, plus what Steam has already downloaded locally."""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from pathlib import Path

from .catalog import Mod, categorize, fetch_details
from .config import APP_VERSION, STEAM_APP_ID, steam_libraries
from .github import GitHub

NEXUS_GAME_ID = "8893"
NEXUS_DOMAIN = "nuclearoption"
NEXUS_GQL = "https://api.nexusmods.com/v2/graphql"
NEXUS_V1 = "https://api.nexusmods.com/v1"

WORKSHOP_BROWSE = "https://steamcommunity.com/workshop/browse/"
WORKSHOP_ITEM = "https://steamcommunity.com/sharedfiles/filedetails/?id="
STEAM_DETAILS = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
LIVERY_TAG = "Aircraft Livery"
MISSION_TAG = "Mission"

# The Workshop's own aircraft tags; modded planes show up as free-form tags on top of these.
WORKSHOP_AIRCRAFT = ["CI-22 Cricket", "T/A-30 Compass", "VT-7 Vagrant", "UH-90 Ibis", "SAH-46 Chicane",
                     "A-19 Brawler", "FS-12 Revoker", "FS-20 Vortex", "VL-49 Tarantula", "KR-67 Ifrit",
                     "EW-25 Medusa", "SFB-81 Darkreach", "Alkyon AB-4"]
_NON_AIRCRAFT_TAGS = {LIVERY_TAG.lower(), MISSION_TAG.lower(), "mod required", "boscali", "primeva",
                      "pvp", "pve", "heartland", "ignus archipelago"}

# NOVA sort key -> Workshop browsesort
WORKSHOP_SORTS = {"stars": "toprated", "newest": "mostrecent", "updated": "lastupdated", "downloads": "totaluniquesubscribers",
                  "name": "trend"}


# ---------------------------------------------------------------- Nexus Mods

_NEXUS_FIELDS = ("modId name summary author uploader { name memberId } pictureUrl thumbnailUrl version "
                 "downloads endorsements updatedAt createdAt modCategory { name } adultContent")


def _nexus_mod(n: dict) -> Mod:
    mid = n["modId"]
    author = n.get("author") or (n.get("uploader") or {}).get("name") or "unknown"
    uploader = (n.get("uploader") or {}).get("name") or author
    cat = (n.get("modCategory") or {}).get("name") or ""
    m = Mod(id=f"nexus:{mid}", owner=uploader, repo="", name=n.get("name") or f"Nexus mod {mid}",
            description=html.unescape(n.get("summary") or ""), stars=int(n.get("endorsements") or 0),
            downloads=int(n.get("downloads") or 0), updated_at=n.get("updatedAt") or "",
            created_at=n.get("createdAt") or "",
            html_url=f"https://www.nexusmods.com/{NEXUS_DOMAIN}/mods/{mid}",
            image=n.get("pictureUrl") or n.get("thumbnailUrl") or "",
            authors=list(dict.fromkeys([author, uploader])), tags=[cat] if cat else [],
            source="nexus", ext_id=str(mid), version=n.get("version") or "")
    m.category = categorize(m)
    return m


def nexus_mods(http: GitHub, ttl: float = 6 * 3600) -> list[Mod]:
    out, offset = [], 0
    while True:
        q = (f'{{ mods(filter:{{gameId:[{{value:"{NEXUS_GAME_ID}"}}]}}, count:50, offset:{offset}) '
             f'{{ totalCount nodes {{ {_NEXUS_FIELDS} }} }} }}')
        data = http.post_json(NEXUS_GQL, {"query": q}, ttl=ttl)["data"]["mods"]
        out += [_nexus_mod(n) for n in data["nodes"]]
        offset += 50
        if offset >= data["totalCount"] or not data["nodes"]:
            return out


def nexus_details(http: GitHub, mod: Mod) -> dict:
    q = (f'{{ mod(modId:{mod.ext_id}, gameId:"{NEXUS_GAME_ID}") {{ description }} '
         f'modFiles(modId:{mod.ext_id}, gameId:"{NEXUS_GAME_ID}") '
         f'{{ fileId name version category date sizeInBytes uri description }} }}')
    data = http.post_json(NEXUS_GQL, {"query": q}, ttl=2 * 3600)["data"]
    files = [f for f in data.get("modFiles") or [] if f.get("category") not in ("REMOVED", "DELETED")]
    order = {"MAIN": 0, "UPDATE": 1, "OPTIONAL": 2, "MISCELLANEOUS": 3, "OLD_VERSION": 4, "ARCHIVED": 5}
    files.sort(key=lambda f: (order.get(f.get("category"), 6), -int(f.get("date") or 0)))
    desc = (data.get("mod") or {}).get("description") or mod.description
    return {"readme_html": bbcode_to_html(desc), "images": [mod.image] if mod.image else [],
            "specs": [], "releases": [], "files": files}


def nexus_file_page(mod: Mod, file_id) -> str:
    return f"https://www.nexusmods.com/{NEXUS_DOMAIN}/mods/{mod.ext_id}?tab=files&file_id={file_id}"


def nexus_download_urls(http: GitHub, api_key: str, mod: Mod, file_id) -> list[str]:
    """Direct CDN links. Nexus only hands these out to Premium accounts; others get HTTP 403."""
    url = f"{NEXUS_V1}/games/{NEXUS_DOMAIN}/mods/{mod.ext_id}/files/{file_id}/download_link.json"
    links = json.loads(http.get_bytes(url, cache=False, headers={
        "apikey": api_key, "Accept": "application/json",
        "Application-Name": "NOVA", "Application-Version": APP_VERSION}))
    return [l["URI"] for l in links if l.get("URI")]


# ---------------------------------------------------------------- Steam Workshop

def _find(obj, pred):
    if isinstance(obj, dict):
        if pred(obj):
            return obj
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            hit = _find(v, pred)
            if hit is not None:
                return hit
    return None


def _ssr_state(page: str):
    m = re.search(r'<script type="application/json" id="valve-ssr-data"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise RuntimeError("Steam changed the Workshop page layout; NOVA can't read it right now.")

    def expand(v):  # the page nests JSON documents inside JSON strings
        if isinstance(v, str) and v[:1] in "{[":
            try:
                return expand(json.loads(v))
            except ValueError:
                return v
        if isinstance(v, dict):
            return {k: expand(x) for k, x in v.items()}
        if isinstance(v, list):
            return [expand(x) for x in v]
        return v
    return expand(json.loads(m.group(1)))


def item_aircraft(tags: list[str]) -> str:
    """The plane a livery is for: the first tag that isn't a type/faction/mode tag."""
    for t in tags:
        if t in WORKSHOP_AIRCRAFT:
            return t
    for t in tags:
        if t.lower() not in _NON_AIRCRAFT_TAGS:
            return t
    return ""


def _workshop_mod(it: dict, names: dict[str, str]) -> Mod:
    tags = [t.get("tag", "") for t in it.get("tags") or [] if t.get("tag")]
    is_livery = LIVERY_TAG in tags
    creator = str(it.get("creator") or "")
    author = names.get(creator) or "Steam user"
    m = Mod(id=f"workshop:{it['publishedfileid']}", owner=author, repo="", name=it.get("title") or "Untitled",
            description=it.get("short_description") or it.get("description") or "",
            stars=int(it.get("lifetime_favorited") or it.get("favorited") or 0),
            downloads=int(it.get("lifetime_subscriptions") or it.get("subscriptions") or 0),
            updated_at=_iso(it.get("time_updated")),
            created_at=_iso(it.get("time_created")), html_url=WORKSHOP_ITEM + str(it["publishedfileid"]),
            image=it.get("preview_url") or "", authors=[author], tags=tags, source="workshop",
            ext_id=str(it["publishedfileid"]), creator_id=creator,
            kind="livery" if is_livery else "mission" if MISSION_TAG in tags else "item")
    m.aircraft = item_aircraft(tags) if is_livery else ""
    m.category = "liveries" if is_livery else "missions" if m.kind == "mission" else categorize(m)
    return m


def _iso(ts) -> str:
    import time
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))
    except (TypeError, ValueError):
        return ""


def workshop_query(http: GitHub, page: int = 1, search: str = "", required=(), excluded=(),
                   sort: str = "trend", ttl: float = 3600) -> tuple[list[Mod], int]:
    """One page (30 items) of Workshop results and the total number of matches."""
    params = [("appid", STEAM_APP_ID), ("section", "readytouseitems"), ("p", page), ("numperpage", 30)]
    if search:
        params += [("searchtext", search), ("browsesort", "textsearch")]
    else:
        params += [("browsesort", sort), ("actualsort", sort), ("days", -1)]
    params += [("requiredtags[]", t) for t in required]
    params += [("excludedtags[]", t) for t in excluded]
    url = WORKSHOP_BROWSE + "?" + urllib.parse.urlencode(params)
    page_html = http.get_bytes(url, ttl=ttl).decode("utf-8", errors="replace")
    states = _ssr_state(page_html)
    res = _find(states, lambda d: "results" in d and "total_count" in d)
    if res is None:
        return [], 0
    people = _find(states, lambda d: "creator_player_link_details" in d)
    names = {}
    for p in (people or {}).get("creator_player_link_details") or []:
        pub = p.get("public_data") or {}
        if pub.get("steamid"):
            names[str(pub["steamid"])] = pub.get("persona_name") or ""
    return [_workshop_mod(it, names) for it in res.get("results") or []], int(res.get("total_count") or 0)


def workshop_items(http: GitHub, ids: list[str], ttl: float = 24 * 3600) -> dict[str, Mod]:
    """Metadata for specific items (e.g. ones already subscribed), 100 per request, no API key."""
    out = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        form = {"itemcount": len(chunk), **{f"publishedfileids[{k}]": v for k, v in enumerate(chunk)}}
        data = http.post_json(STEAM_DETAILS, form, ttl=ttl, form=True)
        for it in data.get("response", {}).get("publishedfiledetails", []):
            if str(it.get("result")) == "1":
                m = _workshop_mod(it, {})
                out[m.ext_id] = m
    return out


def workshop_details(http: GitHub, mod: Mod) -> dict:
    page = http.get_bytes(mod.html_url, ttl=6 * 3600).decode("utf-8", errors="replace")
    imgs = [mod.image] if mod.image else []
    imgs += re.findall(r"https://images\.steamusercontent\.com/ugc/\d+/[0-9A-F]+/", page)
    desc = ""
    m = re.search(r'<div class="workshopItemDescription" id="highlightContent">(.*?)</div>\s*</div>', page, re.S)
    if m:
        desc = re.sub(r"https://steamcommunity\.com/linkfilter/\?u=([^\"&]+)",
                      lambda x: urllib.parse.unquote(x.group(1)), m.group(1))
    author = re.search(r'class="friendBlockContent">\s*([^<]+?)\s*<br', page)
    if author and mod.owner == "Steam user":
        mod.owner = html.unescape(author.group(1))
        mod.authors = [mod.owner]
    specs = []
    if mod.aircraft:
        specs.append(("Aircraft", mod.aircraft))
    faction = next((t for t in mod.tags if t in ("Boscali", "Primeva")), "")
    if faction:
        specs.append(("Faction", faction))
    for t in mod.tags:
        if t in ("PvP", "PvE", "Heartland", "Ignus Archipelago"):
            specs.append(("Mode" if t.startswith("Pv") else "Map", t))
    if "Mod Required" in mod.tags:
        specs.append(("Requires", "A mod (see description)"))
    specs += [("Subscribers", f"{mod.downloads:,}"), ("Favorited", f"{mod.stars:,}")]
    return {"readme_html": desc or html.escape(mod.description), "images": list(dict.fromkeys(imgs))[:16],
            "specs": specs, "releases": []}


def details(gh: GitHub, mod: Mod) -> dict:
    """Detail-page content for a mod from any source."""
    if mod.source == "nexus":
        return nexus_details(gh, mod)
    if mod.source == "workshop":
        return workshop_details(gh, mod)
    if mod.source == "local":
        return {"readme_html": "", "images": [], "specs": [], "releases": []}
    return fetch_details(gh, mod)


def steam_item_url(mod: Mod) -> str:
    """Opens the item inside the Steam client, where Subscribe/Unsubscribe lives."""
    return f"steam://url/CommunityFilePage/{mod.ext_id}"


# ---------------------------------------------------------------- local Steam state

def workshop_content_dirs() -> list[Path]:
    return [d for lib in steam_libraries()
            if (d := lib / "steamapps" / "workshop" / "content" / STEAM_APP_ID).is_dir()]


def installed_workshop() -> dict[str, dict]:
    """Subscribed items Steam has downloaded: id -> {path, type, name, aircraft, faction}."""
    out = {}
    for root in workshop_content_dirs():
        for d in root.iterdir():
            if not d.is_dir() or not d.name.isdigit():
                continue
            rec = {"path": str(d), "type": "", "name": "", "aircraft": "", "faction": ""}
            try:
                rec["type"] = json.loads((d / "workshop.json").read_text(encoding="utf-8")).get("TypeHint", "")
            except (OSError, ValueError):
                pass
            try:
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                rec.update(name=meta.get("DisplayName", ""), aircraft=meta.get("Aircraft", ""),
                           faction=meta.get("Faction", ""))
            except (OSError, ValueError):
                pass
            out[d.name] = rec
    return out


def bbcode_to_html(text: str) -> str:
    """Nexus descriptions are BBCode; turn the common tags into HTML QTextBrowser can show."""
    t = html.escape(text or "", quote=False).replace("&lt;br /&gt;", "<br>").replace("&lt;br&gt;", "<br>")
    simple = {"b": "b", "i": "i", "u": "u", "s": "s", "center": "center", "quote": "blockquote",
              "code": "code", "list": "ul", "heading": "h3", "size": "span", "color": "span", "font": "span"}
    for bb, tag in simple.items():
        t = re.sub(rf"\[{bb}(=[^\]]*)?\]", f"<{tag}>", t, flags=re.I)
        t = re.sub(rf"\[/{bb}\]", f"</{tag}>", t, flags=re.I)
    t = re.sub(r"\[\*\]", "<li>", t)
    t = re.sub(r"\[url=([^\]]+)\](.*?)\[/url\]", r'<a href="\1">\2</a>', t, flags=re.I | re.S)
    t = re.sub(r"\[url\](.*?)\[/url\]", r'<a href="\1">\1</a>', t, flags=re.I | re.S)
    t = re.sub(r"\[img\].*?\[/img\]", "", t, flags=re.I | re.S)
    t = re.sub(r"\[/?(spoiler|youtube|line|right|left)[^\]]*\]", "", t, flags=re.I)
    return t.replace("\n", "<br>")
