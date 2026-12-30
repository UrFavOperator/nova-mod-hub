"""Paths, persistent settings and Nuclear Option install detection (Windows + Linux/Proton)."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

APP_NAME = "NOVA"
APP_VERSION = "1.8.0"  # bump with every release tag; the in-app updater compares against it

# Required by section 5.2 of the Nuclear Option EULA for anything using the game's name or trademarks.
DISCLAIMER = ("This project is an unofficial community modification and is not affiliated with, sponsored by, or "
              "endorsed by Shockfront Studios Pty Ltd. Original Nuclear Option assets, vehicle designs, audio, and code "
              "are Copyright Shockfront Studios Pty Ltd 2026. All rights reserved. Nuclear Option, the Nuclear Option "
              "logo, Shockfront Studios, the Shockfront Studios logo, and all associated logos, illustrations, images, "
              "names, vehicles, aircraft, locations, weapons, characters, and the distinctive likeness thereof, are "
              "either \u00ae or \u2122, and/or \u00a9 Shockfront Studios Pty Ltd, variably registered around the "
              "world. Developed and published by Shockfront Studios Pty Ltd. All other trademarks, logos, and "
              "copyrights are property of their respective owners.")
APP_TITLE = "NOVA // Nuclear Option Volunteer Archive"
STEAM_APP_ID = "2168680"
GAME_FOLDER = "Nuclear Option"
GAME_EXE = "NuclearOption.exe"
NOVA_REPO = "UrFavOperator/nova-mod-hub"
NOVA_DOWNLOAD_URL = f"https://github.com/{NOVA_REPO}/releases/latest"

IS_WINDOWS = sys.platform.startswith("win")


def data_dir() -> Path:
    if IS_WINDOWS:
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        d = base / APP_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        d = base / "nova-mod-hub"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    d = data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class JsonStore:
    """A tiny dict persisted to one JSON file."""

    def __init__(self, name: str, default: dict | None = None):
        self.path = data_dir() / name
        self.data: dict = _read_json(self.path, default or {})

    def save(self) -> None:
        _write_json(self.path, self.data)


# ---------------------------------------------------------------- steam / game detection

def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    if IS_WINDOWS:
        try:
            import winreg  # type: ignore

            for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for val in ("SteamPath", "InstallPath"):
                            try:
                                roots.append(Path(winreg.QueryValueEx(k, val)[0]))
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass
        for env in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(env):
                roots.append(Path(os.environ[env]) / "Steam")
    else:
        home = Path.home()
        roots += [home / ".steam" / "steam", home / ".local" / "share" / "Steam",
                  home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
                  home / "snap" / "steam" / "common" / ".local" / "share" / "Steam"]
    seen, out = set(), []
    for r in roots:
        try:
            key = r.resolve()
        except OSError:
            continue
        if key not in seen and r.exists():
            seen.add(key)
            out.append(r)
    return out


def steam_libraries() -> list[Path]:
    libs: list[Path] = []
    for root in _steam_roots():
        libs.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            text = vdf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace("\\\\", "\\")))
    seen, out = set(), []
    for lib in libs:
        try:
            key = lib.resolve()
        except OSError:
            continue
        if key not in seen:
            seen.add(key)
            out.append(lib)
    return out


def detect_game_dir() -> Path | None:
    for lib in steam_libraries():
        cand = lib / "steamapps" / "common" / GAME_FOLDER
        if (cand / GAME_EXE).exists():
            return cand
    return None


def missions_dir(game_dir: Path | None) -> Path | None:
    """Where the game keeps user missions (LocalLow on Windows, the Proton prefix on Linux)."""
    if IS_WINDOWS:
        return Path.home() / "AppData" / "LocalLow" / "Shockfront" / "NuclearOption" / "Missions"
    if game_dir is None:
        return None
    # game_dir = <library>/steamapps/common/Nuclear Option -> compatdata sits next to common
    steamapps = game_dir.parent.parent
    return (steamapps / "compatdata" / STEAM_APP_ID / "pfx" / "drive_c" / "users" / "steamuser"
            / "AppData" / "LocalLow" / "Shockfront" / "NuclearOption" / "Missions")


def steam_launch_options() -> str | None:
    """Nuclear Option's Steam launch options for the most recently used Steam account (None = unknown)."""
    found: list[tuple[float, str]] = []
    for root in _steam_roots():
        for cfg in (root / "userdata").glob("*/config/localconfig.vdf"):
            try:
                text = cfg.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            opts = ""
            for m in re.finditer(r'"%s"\s*\{' % STEAM_APP_ID, text):
                depth, i = 1, m.end()
                while depth and i < len(text):  # walk to the matching brace
                    depth += {"{": 1, "}": -1}.get(text[i], 0)
                    i += 1
                lo = re.search(r'"LaunchOptions"\s+"((?:[^"\\]|\\.)*)"', text[m.end():i])
                if lo:
                    opts = lo.group(1).replace('\\"', '"')
                    break
            found.append((cfg.stat().st_mtime, opts))
    return max(found)[1] if found else None


DEFAULT_PRIMARY = "#00f0ff"
DEFAULT_ACCENT = "#ff2bd6"


class Settings(JsonStore):
    def __init__(self):
        super().__init__("settings.json", {})
        if not self.data.get("game_dir"):
            found = detect_game_dir()
            if found:
                self.data["game_dir"] = str(found)
                self.save()

    @property
    def game_dir(self) -> Path | None:
        g = self.data.get("game_dir")
        return Path(g) if g else None

    @game_dir.setter
    def game_dir(self, value: Path | None) -> None:
        self.data["game_dir"] = str(value) if value else ""
        self.save()

    @property
    def missions_dir(self) -> Path | None:
        custom = self.data.get("missions_dir")
        return Path(custom) if custom else missions_dir(self.game_dir)

    @property
    def plugins_dir(self) -> Path | None:
        return self.game_dir / "BepInEx" / "plugins" if self.game_dir else None

    @property
    def fav_creators(self) -> dict[str, str]:
        """creator key -> display name"""
        return self.data.setdefault("fav_creators", {})

    @property
    def blocked_creators(self) -> dict[str, str]:
        return self.data.setdefault("blocked_creators", {})

    @property
    def token(self) -> str:
        return self.data.get("github_token", "").strip()

    @property
    def username(self) -> str:
        """Name shown on mod packs you export."""
        return self.data.get("username", "").strip()

    @property
    def self_scan(self) -> bool:
        """Search GitHub directly instead of downloading the shared mod list."""
        return bool(self.data.get("self_scan", False))

    @property
    def developer(self) -> bool:
        """Developer mode: publish packs with short NOVA- codes and push category fixes to the shared list."""
        return bool(self.data.get("developer", False))

    @property
    def developer_token(self) -> str:
        return self.data.get("developer_token", "").strip()

    @property
    def nexus_key(self) -> str:
        return self.data.get("nexus_api_key", "").strip()

    @property
    def theme_colors(self) -> tuple[str, str]:
        t = self.data.get("theme") or {}
        return t.get("primary") or DEFAULT_PRIMARY, t.get("accent") or DEFAULT_ACCENT

    def set_theme_colors(self, primary: str, accent: str) -> None:
        self.data["theme"] = {"primary": primary, "accent": accent}
        self.save()

    @property
    def extra_queries(self) -> list[str]:
        return [q for q in self.data.get("extra_queries", []) if q.strip()]

    @property
    def use_registry(self) -> bool:
        return self.data.get("use_registry", True)

    def bepinex_installed(self) -> bool:
        g = self.game_dir
        return bool(g and (g / "BepInEx" / "core").is_dir())
