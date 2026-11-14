"""Main window: sidebar navigation, page stack, status bar and every user action."""
from __future__ import annotations

import json
import shutil
import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QLabel, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QWidget)

from .. import catalog
from ..catalog import Mod
from ..config import APP_TITLE, IS_WINDOWS, Settings, cache_dir, data_dir
from ..github import GitHub
from ..installer import BEPINEX_ID, InstallError, Library, pick_package, source_package
from . import theme as T
from .pages import BrowsePage, DetailPage, FavoritesPage, LibraryPage, SettingsPage
from .widgets import CyberBackground, FadeStack, Logo, hbox, label, vbox
from .workers import ImageLoader, run_task

CATALOG_FILE = "catalog.json"
STALE_AFTER = 6 * 3600


class MainWindow(QMainWindow):
    def __init__(self, display_font: str, mono_font: str):
        super().__init__()
        self.display_font, self.mono_font = display_font, mono_font
        self.settings = Settings()
        self.gh = GitHub(self.settings.token)
        self.library = Library(self.settings, self.gh)
        self.images = ImageLoader(self.gh)
        self.mods: list[Mod] = []
        self.mods_by_id: dict[str, Mod] = {}
        self.by_registry_id: dict[str, Mod] = {}
        self.scanned_at = 0.0
        self.scanning = False
        self.busy = False
        self.latest_versions: dict[str, str] = {}  # mod id -> newest version seen on GitHub

        self.setWindowTitle(APP_TITLE)
        self.resize(1440, 900)
        self.setMinimumSize(1000, 640)

        root = CyberBackground()
        self.setCentralWidget(root)

        # sidebar
        side = QFrame(objectName="sidebar")
        side.setFixedWidth(250)
        self.nav_group = QButtonGroup(self)
        self.nav: dict[str, QPushButton] = {}
        nav_lay = vbox(Logo(display_font), 10, spacing=2)
        for key, text in (("browse", "⌖  BROWSE"), ("library", "▣  MY HANGAR"),
                          ("favorites", "♥  FAVORITES"), ("settings", "⚙  SETTINGS")):
            b = QPushButton(text, objectName="nav", checkable=True, cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav_group.addButton(b)
            self.nav[key] = b
            nav_lay.addWidget(b)
        nav_lay.addStretch(1)
        self.side_status = label("", "sideStatus", wrap=True)
        nav_lay.addWidget(self.side_status)
        nav_lay.setContentsMargins(0, 8, 0, 16)
        side.setLayout(nav_lay)
        self.side_status.setContentsMargins(18, 0, 14, 0)

        # pages
        self.stack = FadeStack()
        self.browse = BrowsePage(self)
        self.library_page = LibraryPage(self)
        self.favorites = FavoritesPage(self)
        self.settings_page = SettingsPage(self)
        self.detail = DetailPage(self)
        self.detail.back.connect(self.go_back)
        for w in (self.browse, self.library_page, self.favorites, self.settings_page, self.detail):
            self.stack.addWidget(w)
        self.pages = {"browse": self.browse, "library": self.library_page,
                      "favorites": self.favorites, "settings": self.settings_page}
        self._last_page = "browse"

        # status bar
        bar = QFrame(objectName="statusbar")
        bar.setFixedHeight(34)
        self.status = label("READY", "mono")
        self.progress = QProgressBar()
        self.progress.setFixedWidth(260)
        self.progress.setTextVisible(False)
        self.progress.hide()
        self.rate = label("", "mono")
        bar.setLayout(hbox(self.status, None, self.progress, 12, self.rate, margins=(16, 0, 16, 0)))

        main = QWidget()
        main.setLayout(vbox(self.stack, bar, spacing=0))
        root.setLayout(hbox(side, main, spacing=0))

        self.images.loaded.connect(self._on_image)
        self.images.thumb_resolved.connect(lambda _mid: self._repaint_grids())
        self._repaint_timer = QTimer(self, singleShot=True, interval=60, timeout=self._repaint_now)

        self.nav["browse"].setChecked(True)
        self._load_cached_catalog()
        self.refresh_all()
        self._update_side_status()
        if not self.mods or time.time() - self.scanned_at > STALE_AFTER:
            QTimer.singleShot(200, self.rescan)

    # ---------------------------------------------------------------- helpers
    def run(self, fn, *args, on_done=None, on_fail=None, on_progress=None):
        return run_task(fn, *args, on_done=on_done, on_fail=on_fail or (lambda e: self.notify(e, error=True)),
                        on_progress=on_progress)

    def notify(self, msg: str, error: bool = False):
        self.status.setText(("✖ " if error else "") + msg)
        self.status.setStyleSheet(f"color:{T.RED};" if error else f"color:{T.DIM};")
        if self.gh.remaining is not None:
            self.rate.setText(f"GITHUB API {self.gh.remaining} LEFT")

    def _on_image(self, _url):
        self._repaint_grids()

    def _repaint_grids(self):
        if not self._repaint_timer.isActive():
            self._repaint_timer.start()

    def _repaint_now(self):
        for page in (self.browse, self.library_page, self.favorites):
            page.grid.viewport().update()

    def _update_side_status(self):
        s = self.settings
        game = "✔ GAME FOUND" if s.game_dir and s.game_dir.exists() else "✖ GAME NOT SET"
        bep = "✔ BEPINEX" if s.bepinex_installed() else "✖ NO BEPINEX"
        self.side_status.setText(f"{game}\n{bep}\n{len(self.library.installed)} INSTALLED · "
                                 f"{len(self.library.favorites)} FAVORITES")

    def apply_override(self, mod: Mod) -> Mod:
        cat = self.library.overrides.get(mod.id)
        if cat:
            mod.category = cat
        return mod

    def registry_name(self, rid: str) -> str:
        m = self.by_registry_id.get(rid)
        return m.name if m else rid

    def update_available(self, mid: str) -> bool:
        rec = self.library.installed.get(mid)
        latest = self.latest_versions.get(mid)
        return bool(rec and latest and not rec.get("from_source")
                    and latest.lstrip("vV") != (rec.get("version") or "").lstrip("vV"))

    # ---------------------------------------------------------------- navigation
    def go(self, key: str):
        self._last_page = key
        self.nav[key].setChecked(True)
        page = self.pages[key]
        page.refresh()
        self.stack.slide_to(page)

    def go_back(self):
        self.go(self._last_page)

    def open_mod(self, mod: Mod):
        if mod is None:
            return
        self.detail.show_mod(mod)
        self.stack.slide_to(self.detail)

    def refresh_all(self):
        for page in (self.browse, self.library_page, self.favorites):
            page.refresh()
        if self.stack.currentWidget() is self.detail:
            self.detail.rebuild()
        self._update_side_status()

    # ---------------------------------------------------------------- catalog
    def _load_cached_catalog(self):
        path = data_dir() / CATALOG_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._set_mods([Mod.from_dict(d) for d in data["mods"]], data.get("scanned_at", 0))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _set_mods(self, mods: list[Mod], scanned_at: float):
        self.mods = [self.apply_override(m) for m in mods]
        self.mods_by_id = {m.id: m for m in self.mods}
        self.by_registry_id = {m.registry_id: m for m in self.mods if m.registry_id}
        self.scanned_at = scanned_at
        for m in self.mods:
            pkg = pick_package(m, [])
            if pkg and pkg.version:
                self.latest_versions[m.id] = pkg.version

    def rescan(self, force: bool = False):
        if self.scanning:
            return
        self.scanning = True
        self.browse.rescan.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        s = self.settings

        def job(progress):
            return catalog.discover(self.gh, s.extra_queries, s.use_registry, force=force,
                                    log=lambda msg: progress(msg, 0, 0))

        self.run(job, on_done=self._scan_done, on_fail=self._scan_failed,
                 on_progress=lambda m, *_: self.notify(m))

    def _scan_done(self, mods: list[Mod]):
        self.scanning = False
        self.browse.rescan.setEnabled(True)
        self.progress.hide()
        now = time.time()
        self._set_mods(mods, now)
        try:
            (data_dir() / CATALOG_FILE).write_text(
                json.dumps({"scanned_at": now, "mods": [m.to_dict() for m in mods]}), encoding="utf-8")
        except OSError:
            pass
        self.refresh_all()
        self.notify(f"Scan complete — {len(mods)} Nuclear Option mods found on GitHub.")

    def _scan_failed(self, err: str):
        self.scanning = False
        self.browse.rescan.setEnabled(True)
        self.progress.hide()
        self.notify(f"Scan failed: {err}", error=True)

    def recategorize(self, mod: Mod, category: str):
        if category and category != mod.category:
            self.library.set_category(mod.id, category)
            mod.category = category
            for page in (self.browse, self.library_page, self.favorites):
                page.refresh()
            self.notify(f"{mod.name} filed under {category.upper()}.")

    # ---------------------------------------------------------------- favourites
    def toggle_favorite(self, mod: Mod):
        fav = self.library.toggle_favorite(mod)
        self.notify(f"{'Added' if fav else 'Removed'} {mod.name} {'to' if fav else 'from'} favorites.")
        self.favorites.refresh()
        self._repaint_now()
        self._update_side_status()
        if self.stack.currentWidget() is self.detail and self.detail.mod is mod:
            self.detail.rebuild()

    # ---------------------------------------------------------------- install
    def _confirm(self, title: str, text: str, yes: str = "CONTINUE") -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIcon(QMessageBox.NoIcon)
        ok = box.addButton(yes, QMessageBox.AcceptRole)
        ok.setObjectName("primary")
        box.addButton("CANCEL", QMessageBox.RejectRole)
        box.exec()
        return box.clickedButton() is ok

    def _start_busy(self, msg):
        self.busy = True
        self.progress.setRange(0, 0)
        self.progress.show()
        self.notify(msg)

    def _end_busy(self):
        self.busy = False
        self.progress.hide()

    def _progress(self, msg, done, total):
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
            self.notify(f"{msg}  {done / 1048576:.1f} / {total / 1048576:.1f} MB")
        else:
            self.progress.setRange(0, 0)
            self.notify(msg)

    def install(self, mod: Mod, details: dict | None = None):
        if self.busy:
            self.notify("Another install is running — hang on.", error=True)
            return
        s = self.settings
        if not s.game_dir or not s.game_dir.exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            self.go("settings")
            return
        if details is None:
            self._start_busy(f"Reading releases for {mod.name} ...")
            self.run(lambda: {"releases": self.gh.releases(mod.owner, mod.repo)},
                     on_done=lambda d: (self._end_busy(), self.install(mod, d)),
                     on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))
            return
        pkg = pick_package(mod, details.get("releases", []))
        if pkg is None:
            if not self._confirm("NO RELEASE", f"{mod.name} has no published release.\n\nInstall a snapshot of "
                                 "the repository instead? This usually only works for asset or mission packs; "
                                 "code mods normally need a compiled release.", "INSTALL SNAPSHOT"):
                return
            pkg = source_package(mod)
        if not mod.registry and s.data.get("warn_unreviewed", True) and not self._warn_unreviewed(mod):
            return
        # dependencies the registry knows about
        queue = []
        missing = []
        for rid in pkg.requires:
            dep = self.by_registry_id.get(rid)
            if dep is None:
                missing.append(rid)
            elif not self.library.is_installed(dep.id) and dep.id != mod.id:
                queue.append(dep)
        conflicts = [self.library.installed[mid]["mod"]["name"] for mid in self.library.installed
                     if (self.mods_by_id.get(mid) and self.mods_by_id[mid].registry_id in pkg.conflicts)]
        if conflicts and not self._confirm("CONFLICT", f"{mod.name} is marked incompatible with: "
                                           f"{', '.join(conflicts)}.\n\nInstall anyway?", "INSTALL ANYWAY"):
            return
        if queue:
            names = "\n  • ".join(d.name for d in queue)
            if not self._confirm("DEPENDENCIES", f"{mod.name} needs:\n  • {names}\n\nInstall them too?",
                                 "INSTALL ALL"):
                queue = []
        if missing:
            self.notify(f"Note: requires {', '.join(missing)} (not found on GitHub index).")
        # everything except plain mission packs is loaded through BepInEx
        if mod.category != "missions" and not s.bepinex_installed():
            if self._confirm("BEPINEX MISSING", "This mod needs the BepInEx mod loader, which isn't installed.\n\n"
                             "Install BepInEx 5 now?", "INSTALL BEPINEX"):
                self.install_bepinex(then=lambda: self._install_chain(queue + [(mod, pkg)]))
                return
        self._install_chain(queue + [(mod, pkg)])

    def _warn_unreviewed(self, mod: Mod) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("UNREVIEWED MOD")
        box.setText(f"{mod.name} by {mod.owner} isn't in any mod registry.\n\n"
                    "That's fine — NOVA shows everything — but DLL mods run with your user's permissions. "
                    "If you don't know the author, look at the source on GitHub first.")
        cb = QCheckBox("Don't warn me again")
        box.setCheckBox(cb)
        ok = box.addButton("INSTALL", QMessageBox.AcceptRole)
        view = box.addButton("VIEW SOURCE", QMessageBox.HelpRole)
        box.addButton("CANCEL", QMessageBox.RejectRole)
        box.exec()
        if cb.isChecked():
            self.settings.data["warn_unreviewed"] = False
            self.settings.save()
        if box.clickedButton() is view:
            QDesktopServices.openUrl(QUrl(mod.html_url))
            return False
        return box.clickedButton() is ok

    def _install_chain(self, items: list):
        if not items:
            return
        head, rest = items[0], items[1:]
        if isinstance(head, Mod):  # dependency: resolve its package first
            self._start_busy(f"Resolving {head.name} ...")
            self.run(lambda: pick_package(head, self.gh.releases(head.owner, head.repo)) or source_package(head),
                     on_done=lambda pkg: (self._end_busy(), self._install_chain([(head, pkg)] + rest)),
                     on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))
            return
        mod, pkg = head
        self._start_busy(f"Installing {mod.name} ...")

        def ok(rec):
            self._end_busy()
            self.latest_versions.setdefault(mod.id, pkg.version)
            self.notify(f"✔ Installed {mod.name} {pkg.version} — {len(rec['files'])} files placed.")
            self.refresh_all()
            self._install_chain(rest)

        self.run(self.library.install, mod, pkg, on_done=ok, on_progress=self._progress,
                 on_fail=lambda e: (self._end_busy(), self.notify(f"Install failed: {e}", error=True)))

    def uninstall(self, mod: Mod):
        rec = self.library.installed.get(mod.id)
        if not rec:
            return
        if not self._confirm("UNINSTALL", f"Remove {mod.name}?\n\n{len(rec['files'])} files that NOVA placed "
                             "will be deleted from your game folder.", "UNINSTALL"):
            return
        try:
            self.library.uninstall(mod.id)
        except OSError as e:
            self.notify(f"Uninstall failed: {e}", error=True)
            return
        self.notify(f"Removed {mod.name}.")
        self.refresh_all()

    def install_bepinex(self, then=None):
        if self.busy:
            return
        if not self.settings.game_dir:
            self.notify("Set your game folder first.", error=True)
            return
        self._start_busy("Installing BepInEx 5 ...")

        def ok(_rec):
            self._end_busy()
            self.notify("✔ BepInEx installed. Launch the game once so it can generate its files.")
            self.settings_page.refresh()
            self._update_side_status()
            if not IS_WINDOWS:
                QMessageBox.information(self, "ONE MORE STEP (LINUX)",
                                        "In Steam, open Nuclear Option → Properties → Launch Options and set:\n\n"
                                        'WINEDLLOVERRIDES="winhttp=n,b" %command%\n\n'
                                        "Without it, Proton won't load BepInEx.")
            if then:
                then()

        self.run(self.library.install_bepinex, on_done=ok, on_progress=self._progress,
                 on_fail=lambda e: (self._end_busy(), self.notify(f"BepInEx install failed: {e}", error=True)))

    def check_updates(self):
        ids = [mid for mid in self.library.installed if mid != BEPINEX_ID]
        if not ids:
            self.notify("Nothing installed yet.")
            return
        self._start_busy(f"Checking {len(ids)} mods for updates ...")

        def job():
            found = {}
            for mid in ids:
                m = self.mods_by_id.get(mid) or Mod.from_dict(self.library.installed[mid]["mod"])
                try:
                    pkg = pick_package(m, [] if m.artifacts else self.gh.releases(m.owner, m.repo))
                except Exception:
                    continue
                if pkg and pkg.version:
                    found[mid] = pkg.version
            return found

        def ok(found):
            self._end_busy()
            self.latest_versions.update(found)
            n = sum(self.update_available(mid) for mid in ids)
            self.notify(f"{n} update{'s' if n != 1 else ''} available." if n else "Everything is up to date.")
            self.library_page.refresh()

        self.run(job, on_done=ok, on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))

    def clear_cache(self):
        if not self._confirm("CLEAR CACHE", "Delete cached GitHub responses and images? "
                             "Installed mods and favorites are kept.", "CLEAR"):
            return
        shutil.rmtree(cache_dir(), ignore_errors=True)
        cache_dir()
        self.gh = GitHub(self.settings.token)
        self.library.gh = self.gh
        self.images.gh = self.gh
        self.notify("Cache cleared.")
