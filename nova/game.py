"""What version of Nuclear Option is installed, what Steam has published, and which mods were made for it."""
from __future__ import annotations

import re
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Mod
from .config import STEAM_APP_ID, missions_dir

STEAM_INFO_URL = f"https://api.steamcmd.net/v1/info/{STEAM_APP_ID}"
# mod loaders and their tools work across game versions; never flag them
LOADER_IDS = {"bepinex/bepinex", "bepinex/bepinex.configurationmanager", "local:configurationmanager"}
_VERSION = re.compile(r"^\d+(\.\d+){1,3}$")


def parse(v: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", v or "")[:4])


def minor(v: str) -> tuple[int, ...]:
    """0.35.2 -> (0, 35): the part of the version that breaks code mods when it changes."""
    return parse(v)[:2]


# ------------------------------------------------------------------ local install

def _length_prefixed(data: bytes, start: int, end: int):
    """Yield (offset, text) for Unity's serialized strings (int32 length + bytes, 4-aligned) in a range."""
    i = start - start % 4
    while i < min(end, len(data) - 4):
        n = struct.unpack_from("<i", data, i)[0]
        if 2 <= n <= 64 and i + 4 + n <= len(data):
            raw = data[i + 4:i + 4 + n]
            if all(32 <= b < 127 for b in raw):
                yield i, raw.decode()
                i += 4 + n
                i += -i % 4
                continue
        i += 4


def version_from_data(game_dir: Path) -> tuple[str, str]:
    """(game version, Unity version) from NuclearOption_Data/globalgamemanagers (PlayerSettings)."""
    try:
        data = (game_dir / "NuclearOption_Data" / "globalgamemanagers").read_bytes()[:2_000_000]
    except OSError:
        return "", ""
    unity = ""
    m = re.search(rb"\d{4,}\.\d+\.\d+[abfp]\d+", data[:256])
    if m:
        unity = m.group().decode()
    prod = data.find(b"\x0d\x00\x00\x00NuclearOption")  # PlayerSettings.productName
    if prod < 0:
        return "", unity
    # bundleVersion is the last version-looking string in the block of short strings that follows
    found = [text for _, text in _length_prefixed(data, prod + 17, prod + 6000) if _VERSION.match(text)]
    return (found[-1] if found else ""), unity


def version_from_log(game_dir: Path) -> str:
    """The version the game printed the last time it started (Proton keeps the log in the prefix)."""
    md = missions_dir(game_dir)
    logs = [md.parent / "Player.log"] if md else []
    logs.append(game_dir / "BepInEx" / "LogOutput.log")
    for log in logs:
        try:
            m = re.search(r"Nuclear Option (\d[\d.]*) Starting", log.read_text(errors="ignore")[:200_000])
        except OSError:
            continue
        if m:
            return m.group(1)
    return ""


def appmanifest(game_dir: Path) -> dict[str, str]:
    """Steam's record of the install: buildid, LastUpdated, ..."""
    path = game_dir.parent.parent / f"appmanifest_{STEAM_APP_ID}.acf"
    try:
        text = path.read_text(errors="ignore")
    except OSError:
        return {}
    return dict(re.findall(r'^\s*"(\w+)"\s+"([^"]*)"', text, re.M))


def _file_version(path: Path) -> str:
    """FileVersion from a .NET/Win32 PE's version resource (UTF-16 'FileVersion' string)."""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    key = "FileVersion".encode("utf-16-le") + b"\x00\x00"
    i = data.find(key)
    if i < 0:
        return ""
    i += len(key)
    i += -i % 4
    end = data.find(b"\x00\x00", i)
    while end > 0 and (end - i) % 2:
        end = data.find(b"\x00\x00", end + 1)
    text = data[i:end].decode("utf-16-le", errors="ignore").strip()
    return text if re.match(r"^\d", text) else ""


def bepinex_version(game_dir: Path) -> str:
    log = game_dir / "BepInEx" / "LogOutput.log"
    dll = game_dir / "BepInEx" / "core" / "BepInEx.dll"
    try:
        if log.stat().st_mtime >= dll.stat().st_mtime:
            m = re.search(r"BepInEx (\d[\d.]*) -", log.read_text(errors="ignore")[:500])
            if m:
                return m.group(1)
    except OSError:
        pass
    return _file_version(dll)


def configmanager_version(game_dir: Path) -> str:
    for dll in (game_dir / "BepInEx" / "plugins").rglob("ConfigurationManager.dll") if \
            (game_dir / "BepInEx" / "plugins").is_dir() else ():
        return _file_version(dll) or "unknown"
    return ""


@dataclass
class LoaderLog:
    """What BepInEx reported the last time the game ran."""
    ran_at: float = 0
    plugins: int | None = None
    errors: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)


def loader_log(game_dir: Path) -> LoaderLog:
    log = game_dir / "BepInEx" / "LogOutput.log"
    try:
        text = log.read_text(errors="ignore")
        out = LoaderLog(log.stat().st_mtime)
    except OSError:
        return LoaderLog()
    m = re.search(r"(\d+) plugins? to load", text)
    out.plugins = int(m.group(1)) if m else None
    out.errors = [ln.strip() for ln in text.splitlines()
                  if ln.startswith(("[Error", "[Fatal"))][:30]
    # mods that say themselves they were made for another game version (Blueprinter prints these)
    out.mismatches = [re.sub(r"^\[[^\]]*\]\s*(\[[^\]]*\]\s*)?", "", ln).strip() for ln in text.splitlines()
                      if re.search(r"targets game [\d.]+, current", ln)][:30]
    return out


@dataclass
class GameInfo:
    game_dir: Path | None
    exists: bool = False
    version: str = ""            # what the game calls itself, e.g. 0.35
    unity: str = ""
    buildid: str = ""            # Steam build of this install
    updated_at: float = 0        # when Steam last updated this install
    patch: str = ""              # Steam's name for this exact build, e.g. 0.35.1 (when it has one)
    after_patch: str = ""        # otherwise the newest named build before it (this one is a later hotfix)
    latest_buildid: str = ""     # newest public build on Steam
    latest_patch: str = ""
    minor_released: float = 0    # when the first build of this game version went public
    bepinex: str = ""
    configmanager: str = ""
    log: LoaderLog = field(default_factory=LoaderLog)

    @property
    def needs_update(self) -> bool:
        return bool(self.buildid and self.latest_buildid and int(self.latest_buildid) > int(self.buildid))

    @property
    def label(self) -> str:
        """Best short name for the installed version, e.g. 0.35.1 or 0.35."""
        if self.patch and minor(self.patch) == minor(self.version or self.patch):
            return self.patch
        if self.after_patch and minor(self.after_patch) == minor(self.version or self.after_patch):
            return f"{self.after_patch}+"
        return self.version or "unknown"


def local_info(game_dir: Path | None) -> GameInfo:
    info = GameInfo(game_dir)
    if not game_dir or not (game_dir / "NuclearOption.exe").exists():
        return info
    info.exists = True
    info.version, info.unity = version_from_data(game_dir)
    if not info.version:
        info.version = version_from_log(game_dir)
    am = appmanifest(game_dir)
    info.buildid = am.get("buildid", "")
    info.updated_at = float(am.get("LastUpdated") or 0)
    info.bepinex = bepinex_version(game_dir) if (game_dir / "BepInEx" / "core").is_dir() else ""
    info.configmanager = configmanager_version(game_dir)
    info.log = loader_log(game_dir)
    return info


# ------------------------------------------------------------------ Steam

def add_steam_info(info: GameInfo, steam: dict) -> GameInfo:
    """Fill in patch names and release dates from Steam's branch list (api.steamcmd.net format)."""
    branches = (steam.get("data", {}).get(STEAM_APP_ID, {}).get("depots", {}).get("branches") or {})
    public = branches.get("public") or {}
    info.latest_buildid = public.get("buildid", "")
    named = sorted(((parse(name), name, b) for name, b in branches.items() if _VERSION.match(name)),
                   key=lambda x: x[0])
    for _, name, b in named:  # newest named branch at or before a build
        if info.buildid and int(b.get("buildid") or 0) <= int(info.buildid):
            info.after_patch = name
        if info.latest_buildid and int(b.get("buildid") or 0) <= int(info.latest_buildid):
            info.latest_patch = name
    exact = [n for _, n, b in named if info.buildid and b.get("buildid") == info.buildid]
    if exact:
        info.patch, info.after_patch = exact[0], ""
    want = minor(info.version or info.patch or info.after_patch)
    first = [float(b.get("timeupdated") or 0) for p, _, b in named if p[:2] == want]
    info.minor_released = min(first) if first else 0
    if not info.minor_released and info.version:  # no named branch yet: assume our install date
        info.minor_released = info.updated_at
    return info


def fetch_info(gh, game_dir: Path | None) -> GameInfo:
    info = local_info(game_dir)
    if info.exists:
        try:
            add_steam_info(info, gh.get_json(STEAM_INFO_URL, ttl=3600))
        except Exception:
            pass
    return info


# ------------------------------------------------------------------ mods vs. game

def minor_label(info: GameInfo | None) -> str:
    if not info:
        return ""
    return ".".join(map(str, minor(info.version or info.patch or info.after_patch)))


def _registry(mod: Mod) -> list[dict]:
    return [a for a in mod.artifacts if a.get("gameVersion")]


def built_for(mod: Mod, version: str = "") -> str:
    """The game version the registry says this exact `version` (or, without one, the newest) was built for."""
    arts = _registry(mod)
    if not arts:
        return ""
    v = (version or "").lstrip("vV")
    if v:
        for a in arts:
            if (a.get("version") or "").lstrip("vV") == v:
                return a["gameVersion"]
        return ""
    return max(arts, key=lambda a: parse(a.get("version") or ""))["gameVersion"]


def _ts(iso: str) -> float:
    try:
        return time.mktime(time.strptime(iso[:19].replace(" ", "T"), "%Y-%m-%dT%H:%M:%S")) - time.timezone
    except (ValueError, TypeError):
        try:
            return time.mktime(time.strptime(iso[:10], "%Y-%m-%d")) - time.timezone
        except (ValueError, TypeError):
            return 0


def _mentions(notes: str, game: tuple[int, ...]) -> bool:
    """Release notes that name the current game version ("patch for 0.35", "Nuclear Option 0.35 ...")."""
    if not notes or len(game) < 2:
        return False
    return re.search(rf"(?<![\d.]){game[0]}\.{game[1]}(?![\d])", notes) is not None


def compatibility(mod: Mod, info: GameInfo | None, version: str = "", published: str = "",
                  notes: str = "") -> tuple[str, str]:
    """("ok" | "outdated" | "unknown", explanation) for a mod (optionally one version of it) against the game.

    In order: the registry's "built for" for that exact version, release notes naming the current game version,
    the version's release date vs. when the current game version came out, and finally (for a mod with no
    version picked) the registry's newest entry and when the mod last changed.
    """
    if not info or not (info.version or info.patch) or mod.id in LOADER_IDS:
        return "unknown", ""
    if mod.source == "workshop" or mod.category in ("liveries", "missions"):
        return "unknown", ""  # content packs, not code: game updates rarely break them
    game = minor(info.version or info.patch or info.after_patch)
    game_s = ".".join(map(str, game))
    came_out = info.minor_released
    outdated_tail = "It may not work or may cause issues until the author updates it."

    # the version's own release beats the registry: authors often leave the registry's game version stale
    if _mentions(notes, game):
        return "ok", f"The release notes mention game {game_s}."
    when = _ts(published)
    if when and came_out:
        if when >= came_out:
            return "ok", f"Released {published[:10]}, after game {game_s} came out."
        return "outdated", (f"Released {published[:10]}, before game {game_s} came out. {outdated_tail}")
    made = built_for(mod, version) if version else ""
    if made:
        if minor(made) < game:
            return "outdated", f"Built for game {made}; you're on {info.label}. {outdated_tail}"
        return "ok", f"Built for game {made}."
    # no date for this version: judge by the registry's newest entry and the mod's last change
    changed = _ts(mod.updated_at)
    if changed and came_out and changed >= came_out:
        return "unknown", ""  # touched since the game update; a fixed version may be out
    arts = _registry(mod)
    newest = max(arts, key=lambda a: parse(a.get("version") or "")) if arts else None
    if newest and (not version or parse(version) <= parse(newest.get("version") or "")):
        if minor(newest["gameVersion"]) < game:
            return "outdated", (f"Its newest registry release was built for game {newest['gameVersion']}; you're on "
                                f"{info.label}. {outdated_tail}")
        return "ok", f"Built for game {newest['gameVersion']}."
    if mod.source in ("github", "nexus") and changed and came_out and changed < came_out:
        return "outdated", (f"Not updated since game {game_s} came out (last change {mod.updated_at[:10]}). "
                            + outdated_tail)
    return "unknown", ""
