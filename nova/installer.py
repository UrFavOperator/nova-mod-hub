"""Download mod packages from GitHub and place them in the Nuclear Option install."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .catalog import Mod
from .config import JsonStore, Settings, cache_dir
from .github import API, GitHub

PACKAGE_EXTS = (".zip", ".7z", ".nobp", ".dll")
MAX_UNPACKED = 4 * 1024 ** 3  # refuse zip bombs
_SKIP_ASSET = re.compile(r"(source|src|debug|symbols|\.pdb|server)", re.I)
BEPINEX_ID = "bepinex/bepinex"


class InstallError(Exception):
    pass


@dataclass
class Package:
    url: str
    filename: str
    version: str
    sha256: str = ""
    from_source: bool = False
    note: str = ""
    requires: tuple = ()   # registry ids this package needs (dependencies + the mod it extends)
    conflicts: tuple = ()


def pick_package(mod: Mod, releases: list[dict]) -> Package | None:
    """Best installable file: registry artifact, then GitHub release asset."""
    for art in mod.artifacts:
        if art.get("category", "release") == "release" and art.get("downloadUrl"):
            h = art.get("hash") or ""
            deps = [d.get("id") for d in art.get("dependencies") or [] if d.get("id")]
            if (art.get("extends") or {}).get("id"):
                deps.append(art["extends"]["id"])
            conflicts = [d.get("id") for d in art.get("incompatibilities") or [] if d.get("id")]
            return Package(art["downloadUrl"].strip(),
                           (art.get("fileName") or art["downloadUrl"].rsplit("/", 1)[-1]).strip(),
                           art.get("version", ""), h.split(":", 1)[1] if h.startswith("sha256:") else "",
                           note="NOMNOM registry artifact", requires=tuple(dict.fromkeys(deps)),
                           conflicts=tuple(conflicts))
    ordered = sorted((r for r in releases if not r.get("draft")), key=lambda r: bool(r.get("prerelease")))
    for rel in ordered:
        assets = [a for a in rel.get("assets", []) if a["name"].lower().endswith(PACKAGE_EXTS)]
        if not assets:
            continue
        assets.sort(key=lambda a: (bool(_SKIP_ASSET.search(a["name"])),
                                   PACKAGE_EXTS.index(Path(a["name"].lower()).suffix)))
        a = assets[0]
        digest = a.get("digest") or ""
        return Package(a["browser_download_url"], a["name"], rel.get("tag_name") or rel.get("name") or "",
                       digest.split(":", 1)[1] if digest.startswith("sha256:") else "",
                       note="pre-release" if rel.get("prerelease") else "GitHub release")
    return None


def source_package(mod: Mod) -> Package:
    return Package(f"https://codeload.github.com/{mod.owner}/{mod.repo}/zip/refs/heads/{mod.branch}",
                   f"{mod.repo}-{mod.branch}.zip", f"source@{mod.branch}", from_source=True,
                   note="repository snapshot (no release published)")


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]+", "_", s).strip(" .") or "mod"


def _inside(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _seven_zip_exe() -> str | None:
    for name in ("7z", "7zz", "7za"):
        if shutil.which(name):
            return shutil.which(name)
    for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if Path(p).exists():
            return p
    return None


def _extract_7z(file: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        import py7zr
        with py7zr.SevenZipFile(file) as z:
            for i in z.list():
                if not _inside(out_dir, out_dir / i.filename):
                    raise InstallError(f"Unsafe path in archive: {i.filename}")
            z.extractall(path=out_dir)
        return
    except InstallError:
        raise
    except Exception:  # missing py7zr or an unsupported filter such as BCJ2
        shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True)
    exe = _seven_zip_exe()
    if not exe:
        raise InstallError("This mod is packed with 7-Zip features NOVA can't unpack on its own. "
                           "Install 7-Zip (7-zip.org, or 'p7zip-full' on Linux) and try again.")
    flags = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}
    res = subprocess.run([exe, "x", "-y", "-bd", f"-o{out_dir}", str(file)],
                         capture_output=True, text=True, **flags)
    if res.returncode != 0:
        raise InstallError(f"7-Zip failed to unpack the archive: {res.stderr.strip()[:200]}")
    for p in out_dir.rglob("*"):
        if not _inside(out_dir, p):
            raise InstallError("Unsafe path in archive.")


class Library:
    """Installed mods (with the exact files we placed) and favourites."""

    def __init__(self, settings: Settings, gh: GitHub):
        self.settings = settings
        self.gh = gh
        self.store = JsonStore("library.json", {"installed": {}, "favorites": {}, "overrides": {}})
        for k in ("installed", "favorites", "overrides"):
            self.store.data.setdefault(k, {})

    # ---------------------------------------------------------------- state
    @property
    def installed(self) -> dict[str, dict]:
        return self.store.data["installed"]

    @property
    def favorites(self) -> dict[str, dict]:
        return self.store.data["favorites"]

    @property
    def overrides(self) -> dict[str, str]:
        return self.store.data["overrides"]

    def is_installed(self, mid: str) -> bool:
        return mid in self.installed

    def is_favorite(self, mid: str) -> bool:
        return mid in self.favorites

    def toggle_favorite(self, mod: Mod) -> bool:
        if mod.id in self.favorites:
            del self.favorites[mod.id]
            fav = False
        else:
            self.favorites[mod.id] = {"added": time.time(), "mod": mod.to_dict()}
            fav = True
        self.store.save()
        return fav

    def set_category(self, mid: str, category: str) -> None:
        self.overrides[mid] = category
        self.store.save()

    def untracked_plugins(self) -> list[Path]:
        """Things in BepInEx/plugins that were not placed by NOVA (manual installs)."""
        pd = self.settings.plugins_dir
        if not pd or not pd.is_dir():
            return []
        ours = {Path(f).resolve() for rec in self.installed.values() for f in rec.get("files", [])}
        out = []
        for entry in sorted(pd.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_file() and entry.resolve() in ours:
                continue
            if entry.is_dir() and any(p.resolve().is_relative_to(entry.resolve()) for p in ours):
                continue
            out.append(entry)
        return out

    # ---------------------------------------------------------------- install
    def install(self, mod: Mod, pkg: Package, progress=None) -> dict:
        game = self.settings.game_dir
        if not game or not game.is_dir():
            raise InstallError("Game folder not set. Choose your Nuclear Option folder in Settings.")
        work = Path(tempfile.mkdtemp(prefix="dl-", dir=cache_dir()))
        try:
            file = work / _safe_name(pkg.filename)
            if progress:
                progress(f"Downloading {pkg.filename}", 0, 0)
            self.gh.download(pkg.url, file, lambda d, t: progress and progress(f"Downloading {pkg.filename}", d, t))
            if pkg.sha256:
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                if digest.lower() != pkg.sha256.lower():
                    raise InstallError("Checksum mismatch: the download does not match the published hash.")
            if mod.id in self.installed:
                self.uninstall(mod.id)
            if progress:
                progress("Installing", 0, 0)
            files = self._place(mod, file, game)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        rec = {"version": pkg.version, "filename": pkg.filename, "files": [str(f) for f in files],
               "installed_at": time.time(), "from_source": pkg.from_source, "mod": mod.to_dict()}
        self.installed[mod.id] = rec
        self.store.save()
        return rec

    def _place(self, mod: Mod, file: Path, game: Path) -> list[Path]:
        plugins = game / "BepInEx" / "plugins"
        mod_folder = plugins / _safe_name(mod.repo)
        suffix = file.suffix.lower()
        if suffix not in (".zip", ".7z"):
            mod_folder.mkdir(parents=True, exist_ok=True)
            dest = mod_folder / file.name
            shutil.copy2(file, dest)
            return [dest]
        members = self._archive_members(file)
        if not members:
            raise InstallError("Archive is empty.")
        parts = [PurePosixPath(name.replace("\\", "/")).parts for name, _ in members]
        base, strip = self._layout(mod, parts, game, mod_folder)
        placed = []
        for (name, read), p in zip(members, parts):
            rel = p[strip:]
            if not rel or any(x in ("..", "") for x in rel):
                continue
            dest = base.joinpath(*rel)
            if not _inside(base, dest):
                raise InstallError(f"Unsafe path in archive: {name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            read(dest)
            placed.append(dest)
        return placed

    @staticmethod
    def _archive_members(file: Path) -> list[tuple[str, callable]]:
        """[(member name, write_to(dest))] for zip or 7z archives."""
        if file.suffix.lower() == ".7z":
            out_dir = file.parent / "unpacked"
            _extract_7z(file, out_dir)
            files = [p for p in out_dir.rglob("*") if p.is_file()]
            if sum(p.stat().st_size for p in files) > MAX_UNPACKED:
                raise InstallError("Archive is unreasonably large; refusing to unpack.")
            return [(p.relative_to(out_dir).as_posix(), lambda dest, src=p: shutil.copyfile(src, dest))
                    for p in files if _inside(out_dir, p)]
        try:
            zf = zipfile.ZipFile(file)
        except zipfile.BadZipFile:
            raise InstallError("Downloaded file is not a valid zip archive.") from None
        infos = [m for m in zf.infolist() if not m.is_dir() and not m.filename.startswith("__MACOSX/")]
        if sum(m.file_size for m in infos) > MAX_UNPACKED:
            raise InstallError("Archive is unreasonably large; refusing to unpack.")

        def writer(m):
            def write(dest):
                with zf.open(m) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            return write
        return [(m.filename, writer(m)) for m in infos]

    def _layout(self, mod: Mod, parts: list[tuple], game: Path, mod_folder: Path) -> tuple[Path, int]:
        """Return (destination root, number of leading path parts to drop)."""
        lowered = [[x.lower() for x in p] for p in parts]
        # 1) archive mirrors the game folder: .../BepInEx/...
        for p in lowered:
            if "bepinex" in p[:-1]:
                return game, p.index("bepinex")
        # 2) archive mirrors the BepInEx folder: .../plugins/... or .../patchers/...
        for p in lowered:
            for key in ("plugins", "patchers"):
                if key in p[:3] and p.index(key) < len(p) - 1:
                    return game / "BepInEx", p.index(key)
        # single wrapper folder (GitHub source zips always have one)
        strip = 0
        if all(len(p) > 1 for p in parts) and len({p[0] for p in parts}) == 1:
            strip = 1
        # 3) missions: explicit Missions folder, or a missions-category pack with no code in it
        md = self.settings.missions_dir
        for p in lowered:
            if "missions" in p[:-1]:
                if not md:
                    raise InstallError("Mission folder unknown; set it in Settings.")
                return md, p.index("missions") + 1
        has_code = any(p[-1].endswith((".dll", ".nobp")) for p in lowered)
        if md and mod.category == "missions" and not has_code and any(p[-1].endswith(".json") for p in lowered):
            return md, strip
        # 4) default: its own folder under BepInEx/plugins
        return mod_folder, strip

    def uninstall(self, mid: str) -> None:
        rec = self.installed.pop(mid, None)
        if not rec:
            return
        game = self.settings.game_dir
        roots = [r for r in (game, self.settings.missions_dir) if r]
        dirs = set()
        for f in rec.get("files", []):
            p = Path(f)
            if not any(_inside(r, p) for r in roots):
                continue  # never delete outside the game / missions folders
            try:
                p.unlink()
            except FileNotFoundError:
                pass
            dirs.update(p.parents)
        # remove folders we emptied, deepest first, but never the roots or BepInEx itself
        keep = {r.resolve() for r in roots}
        if game:
            keep |= {(game / "BepInEx").resolve(), (game / "BepInEx" / "plugins").resolve()}
        for d in sorted(dirs, key=lambda d: len(d.parts), reverse=True):
            if d.resolve() in keep or not any(_inside(r, d) for r in roots):
                continue
            try:
                d.rmdir()
            except OSError:
                pass
        self.store.save()

    # ---------------------------------------------------------------- BepInEx
    def install_bepinex(self, progress=None) -> dict:
        rels = self.gh.get_json(f"{API}/repos/BepInEx/BepInEx/releases?per_page=20", ttl=6 * 3600)
        for rel in rels:
            if rel.get("prerelease") or not (rel.get("tag_name") or "").startswith("v5"):
                continue
            for a in rel.get("assets", []):
                n = a["name"].lower()
                if "win" in n and "x64" in n and n.endswith(".zip"):
                    mod = Mod(id=BEPINEX_ID, owner="BepInEx", repo="BepInEx", name="BepInEx 5",
                              html_url="https://github.com/BepInEx/BepInEx", category="tools",
                              authors=["BepInEx"])
                    pkg = Package(a["browser_download_url"], a["name"], rel["tag_name"])
                    game = self.settings.game_dir
                    if not game:
                        raise InstallError("Game folder not set.")
                    work = Path(tempfile.mkdtemp(prefix="dl-", dir=cache_dir()))
                    try:
                        f = work / a["name"]
                        self.gh.download(pkg.url, f, lambda d, t: progress and progress("Downloading BepInEx", d, t))
                        with zipfile.ZipFile(f) as zf:
                            placed = []
                            for m in zf.infolist():
                                if m.is_dir():
                                    continue
                                dest = game / m.filename
                                if not _inside(game, dest):
                                    raise InstallError("Unsafe path in BepInEx archive.")
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                with zf.open(m) as src, open(dest, "wb") as out:
                                    shutil.copyfileobj(src, out)
                                placed.append(str(dest))
                    finally:
                        shutil.rmtree(work, ignore_errors=True)
                    (game / "BepInEx" / "plugins").mkdir(parents=True, exist_ok=True)
                    rec = {"version": pkg.version, "filename": pkg.filename, "files": placed,
                           "installed_at": time.time(), "mod": mod.to_dict()}
                    self.installed[BEPINEX_ID] = rec
                    self.store.save()
                    return rec
        raise InstallError("Could not find a BepInEx 5 Windows x64 release.")
