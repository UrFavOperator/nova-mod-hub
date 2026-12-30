"""Main window: sidebar navigation, page stack, status bar and every user action."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QProcess, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPalette
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QFileDialog, QFrame, QLabel,
                               QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QRadioButton, QWidget)

from .. import catalog
from .. import sources as S
from ..catalog import Mod, advantages, creator_key, no_source
from ..config import (APP_TITLE, APP_VERSION, DISCLAIMER, GAME_EXE, IS_WINDOWS, NOVA_DOWNLOAD_URL, STEAM_APP_ID, Settings, cache_dir,
                      data_dir, steam_launch_options)
from ..github import GitHub
from .. import pack as P
from .. import game as G
from .. import reports as R
from .. import shared, updater
from ..installer import (BEPINEX_ID, CONFIGMANAGER_ID, InstallError, Library, Package, pick_package, release_packages,
                         source_package)
from . import theme as T
from .gamepage import GamePage, _older
from .icon import make_icon
from .pages import BrowsePage, DetailPage, FavoritesPage, LibraryPage, LiveriesPage, SettingsPage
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
        self.latest_versions: dict[str, str] = {}  # mod id -> newest version seen on GitHub / Nexus
        self.workshop_meta: dict[str, Mod] = {}  # Workshop item id -> metadata for subscribed items
        self.nova_release: dict | None = None  # newer NOVA release, once found
        self.shared: dict | None = None  # the shared mod list: permanent mod numbers for pack codes
        self.game_info: G.GameInfo | None = None  # installed game version + Steam's builds
        self._compat: dict[tuple, tuple[str, str]] = {}
        self.reports: dict[str, dict] = {}      # mod id -> community report tally (reports.json)
        self._report_ok: set[str] = set()       # reported mods the user chose to install anyway this session
        self._watching_download = None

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
        for key, text in (("browse", "⌖  BROWSE"), ("liveries", "✈  LIVERIES"), ("library", "▣  MY HANGAR"),
                          ("favorites", "♥  FAVORITES"), ("game", "◈  GAME"), ("settings", "⚙  SETTINGS")):
            b = QPushButton(text, objectName="nav", checkable=True, cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav_group.addButton(b)
            self.nav[key] = b
            nav_lay.addWidget(b)
        nav_lay.addStretch(1)
        self.launch_btn = QPushButton("▶  LAUNCH GAME", objectName="launch", cursor=Qt.PointingHandCursor)
        self.launch_btn.setToolTip("Start Nuclear Option through Steam")
        self.launch_btn.clicked.connect(self.launch_game)
        nav_lay.addWidget(self.launch_btn)
        invite = QPushButton("✉  INVITE A FRIEND", objectName="invite", cursor=Qt.PointingHandCursor)
        invite.setToolTip("Copy a NOVA download link to send to a friend")
        invite.clicked.connect(self.invite_friend)
        nav_lay.addWidget(invite)
        self.update_btn = QPushButton("", objectName="invite", cursor=Qt.PointingHandCursor)
        self.update_btn.setToolTip("A newer NOVA is out — download it and restart")
        self.update_btn.clicked.connect(self.update_nova)
        self.update_btn.hide()
        nav_lay.addWidget(self.update_btn)
        nav_lay.addSpacing(14)
        self.side_status = label("", "sideStatus", wrap=True)
        nav_lay.addWidget(self.side_status)
        nav_lay.setContentsMargins(0, 8, 0, 16)
        side.setLayout(nav_lay)
        self.side_status.setContentsMargins(18, 0, 14, 0)

        # pages
        self.stack = FadeStack()
        self.browse = BrowsePage(self)
        self.liveries = LiveriesPage(self)
        self.library_page = LibraryPage(self)
        self.favorites = FavoritesPage(self)
        self.settings_page = SettingsPage(self)
        self.game_page = GamePage(self)
        self.detail = DetailPage(self)
        self.detail.back.connect(self.go_back)
        for w in (self.browse, self.liveries, self.library_page, self.favorites, self.game_page, self.settings_page,
                  self.detail):
            self.stack.addWidget(w)
        self.pages = {"browse": self.browse, "liveries": self.liveries, "library": self.library_page,
                      "favorites": self.favorites, "game": self.game_page, "settings": self.settings_page}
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

        # Steam writes subscribed Workshop items here; follow it so (un)subscribing shows up live
        self.ws_watch = QFileSystemWatcher(self)
        self._ws_timer = QTimer(self, singleShot=True, interval=1500, timeout=self.refresh_workshop)
        self.ws_watch.directoryChanged.connect(lambda _: self._ws_timer.start())
        self._watch_workshop()

        self.nav["browse"].setChecked(True)
        self._load_cached_catalog()
        if self.settings.plugins_dir and self.settings.plugins_dir.is_dir():
            self.library.scan_plugins(self.mods)
        self._fetch_workshop_meta()
        self.refresh_all()
        self._update_side_status()
        if not self.mods or time.time() - self.scanned_at > STALE_AFTER:
            QTimer.singleShot(200, self.rescan)
        QTimer.singleShot(2500, self.load_shared)
        QTimer.singleShot(600, self.refresh_game_info)
        QTimer.singleShot(1500, self.load_reports)
        QTimer.singleShot(900, self._show_disclaimer)
        if self.settings.data.get("check_nova_updates", True):
            QTimer.singleShot(4000, lambda: self.check_nova_update(quiet=True))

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
        for page in (self.browse, self.liveries, self.library_page, self.favorites):
            page.grid.viewport().update()

    def _update_side_status(self):
        s = self.settings
        game = "✔ GAME FOUND" if s.game_dir and s.game_dir.exists() else "✖ GAME NOT SET"
        bep = "✔ BEPINEX" if s.bepinex_installed() else "✖ NO BEPINEX"
        info = self.game_info
        if info and info.exists:
            game = f"✔ GAME {info.label}" + (" (UPDATE ON STEAM)" if info.needs_update else "")
        self.side_status.setText(f"{game}\n{bep}\n{sum(1 for k in self.library.installed if k != BEPINEX_ID)} MODS · "
                                 f"{len(self.library.workshop)} WORKSHOP\n{len(self.library.favorites)} FAVORITES")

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
        return bool(rec and latest and rec.get("version") and not rec.get("from_source")
                    and latest.lstrip("vV") != rec["version"].lstrip("vV"))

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
        for page in (self.browse, self.liveries, self.library_page, self.favorites):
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
        for m in mods:  # re-file cached mods so new categories (e.g. SHIPS) apply without a rescan
            if m.kind not in ("livery", "mission"):
                m.category = catalog.categorize(m)
        self.mods = [self.apply_override(m) for m in mods]
        self._apply_reports()
        self.mods_by_id = {m.id: m for m in self.mods}
        self.by_registry_id = {m.registry_id: m for m in self.mods if m.registry_id}
        self.scanned_at = scanned_at
        for m in self.mods:
            pkg = pick_package(m, [])
            if pkg and pkg.version:
                self.latest_versions[m.id] = pkg.version
            elif m.source == "nexus" and m.version:
                self.latest_versions[m.id] = m.version

    def rescan(self, force: bool = False):
        if self.scanning:
            return
        self.scanning = True
        self.browse.rescan.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        s = self.settings

        def job(progress):
            log = lambda msg: progress(msg, 0, 0)
            if not s.self_scan:
                log("Downloading the shared NOVA mod list ...")
                try:
                    data = shared.fetch(self.gh, ttl=0 if force else 3600)
                    return data, shared.mods_from(data)
                except Exception as e:  # not published yet, or offline: search GitHub ourselves
                    log(f"Shared mod list unavailable ({e}) — searching GitHub instead")
            return None, shared.scan(self.gh, s.extra_queries, s.use_registry, force=force, log=log)

        self.run(job, on_done=self._scan_done, on_fail=self._scan_failed,
                 on_progress=lambda m, *_: self.notify(m))

    def _scan_done(self, result):
        data, mods = result
        self.scanning = False
        self.browse.rescan.setEnabled(True)
        self.progress.hide()
        now = time.time()
        if data:
            self.shared = data
        else:
            self.load_shared()  # pack codes still need the shared numbering
        self._set_mods(mods, now)
        try:
            (data_dir() / CATALOG_FILE).write_text(
                json.dumps({"scanned_at": now, "mods": [m.to_dict() for m in mods]}), encoding="utf-8")
        except OSError:
            pass
        if self.settings.plugins_dir and self.settings.plugins_dir.is_dir():
            self.library.scan_plugins(self.mods)
        self.refresh_all()
        self.load_reports(fresh=True)
        n = {k: sum(m.source == k for m in mods) for k in ("github", "nexus", "workshop")}
        if data:
            age = max(0, int((now - data.get("generated_at", now)) / 60))
            self.notify(f"Shared mod list loaded (built {age // 60} h {age % 60} min ago) — {n['github']} GitHub · "
                        f"{n['nexus']} Nexus · {n['workshop']} top Workshop mods.")
            return
        self.notify(f"Scan complete — {n['github']} GitHub · {n['nexus']} Nexus · {n['workshop']} top Workshop mods.")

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

    # ---------------------------------------------------------------- sharing
    def _copy(self, text: str, msg: str):
        QApplication.clipboard().setText(text)
        self.notify(msg)

    def share_mod(self, mod: Mod):
        if not mod.html_url:
            self.notify(f"{mod.name} was installed by hand, so there's no link to share.", error=True)
            return
        where = {"github": "GitHub", "nexus": "Nexus Mods", "workshop": "the Steam Workshop"}.get(mod.source, "")
        self._copy(f"Check out {mod.name}, a Nuclear Option mod on {where}: {mod.html_url}",
                   f"Link to {mod.name} copied — paste it to a friend.")

    def invite_friend(self):
        self._copy(f"I manage my Nuclear Option mods with NOVA. Grab it here: {NOVA_DOWNLOAD_URL}",
                   "NOVA download link copied — paste it to a friend.")

    def mod_menu(self, mod: Mod, pos):
        menu = QMenu(self)
        label_ = self.pages["browse"].grid.delegate.install_label(mod)
        if label_:
            menu.addAction(label_.split(maxsplit=1)[-1].title(), lambda: self.install(mod))
        menu.addAction("Open details", lambda: self.open_mod(mod))
        if mod.html_url:
            menu.addAction("Share link", lambda: self.share_mod(mod))
            menu.addAction("Open in browser", lambda: QDesktopServices.openUrl(QUrl(mod.html_url)))
        if mod.source != "local":
            menu.addAction("Remove from favorites" if self.library.is_favorite(mod.id) else "Add to favorites",
                           lambda: self.toggle_favorite(mod))
        if creator_key(mod):
            menu.addSeparator()
            st = self.creator_state(mod)
            menu.addAction(f"Unfavorite creator {mod.owner}" if st == "fav" else f"Favorite creator {mod.owner}",
                           lambda: self.toggle_fav_creator(mod))
            menu.addAction(f"Unblock creator {mod.owner}" if st == "blocked" else f"Block creator {mod.owner}",
                           lambda: self.toggle_block_creator(mod))
        if mod.source != "local":
            menu.addSeparator()
            menu.addAction("Report this mod…", lambda: self.report_mod(mod))
        menu.exec(pos)

    # ---------------------------------------------------------------- creators
    def creator_state(self, mod: Mod) -> str:
        """"fav" | "blocked" | "" for the mod's creator."""
        key = creator_key(mod)
        if not key:
            return ""
        if key in self.settings.blocked_creators:
            return "blocked"
        return "fav" if key in self.settings.fav_creators else ""

    def is_blocked(self, mod: Mod) -> bool:
        key = creator_key(mod)
        return bool(key) and key in self.settings.blocked_creators

    def toggle_fav_creator(self, mod: Mod):
        key = creator_key(mod)
        if not key:
            return
        favs = self.settings.fav_creators
        if key in favs:
            del favs[key]
            self.notify(f"{mod.owner} removed from favorite creators.")
        else:
            favs[key] = mod.owner
            self.settings.blocked_creators.pop(key, None)
            self.notify(f"★ {mod.owner} is a favorite creator — their mods are marked and can be filtered.")
        self.settings.save()
        self.refresh_all()
        self.settings_page.refresh_creators()

    def toggle_block_creator(self, mod: Mod, ask: bool = True):
        key = creator_key(mod)
        if not key:
            return
        blocked = self.settings.blocked_creators
        if key in blocked:
            del blocked[key]
            self.notify(f"Unblocked {mod.owner}.")
        else:
            if ask and not self._confirm(
                    "BLOCK CREATOR", f"Hide every mod by {mod.owner} from the archive, liveries and search?\n\n"
                    "Mods of theirs you already installed stay in MY HANGAR. You can unblock them any time in "
                    "SETTINGS → CREATORS.", "BLOCK"):
                return
            blocked[key] = mod.owner
            self.settings.fav_creators.pop(key, None)
            self.notify(f"⊘ Blocked {mod.owner}. Their mods are hidden.")
        self.settings.save()
        self.refresh_all()
        if self.stack.currentWidget() is self.detail and key in blocked:
            self.go_back()
        self.settings_page.refresh_creators()

    def unblock_key(self, key: str, fav: bool = False):
        (self.settings.fav_creators if fav else self.settings.blocked_creators).pop(key, None)
        self.settings.save()
        self.refresh_all()
        self.settings_page.refresh_creators()

    # ---------------------------------------------------------------- community reports
    def load_reports(self, fresh: bool = False):
        def ok(found):
            self.reports = found
            self._apply_reports()
            self.refresh_all()
            self._notice_reported()

        self.run(R.fetch, self.gh, 0 if fresh else 900, on_done=ok, on_fail=lambda _e: None)

    def report_of(self, mod: Mod) -> dict | None:
        return self.reports.get(mod.id)

    def _apply_reports(self):
        """Confirmed reports that change how a mod is listed rather than hiding it."""
        for m in self.mods:
            entry = self.reports.get(m.id)
            if R.confirmed(entry, "advantage") and not self.library.overrides.get(m.id):
                m.category = "singleplayer"
            if R.confirmed(entry, "ai"):
                m.ai_assisted = True

    # ---------------------------------------------------------------- safe browsing
    @property
    def unsafe(self) -> bool:
        return bool(self.settings.data.get("unsafe_browsing", False))

    def hidden_reason(self, mod: Mod) -> str:
        """Why safe browsing hides (and won't install) this mod; always "" with Unsafe browsing on."""
        return "" if self.unsafe else R.hidden_reason(self.reports.get(mod.id))

    def mod_tags(self, mod: Mod) -> set[str]:
        """Tags the search FILTERS menu can hide: unreviewed, nosource, singleplayer, ai, reported, bugs, outdated."""
        entry = self.reports.get(mod.id)
        tags = set()
        if mod.source == "github" and not mod.registry:
            tags.add("unreviewed")
        if no_source(mod):
            tags.add("nosource")
        if mod.category == "singleplayer" or advantages(mod) or R.confirmed(entry, "advantage"):
            tags.add("singleplayer")
        if mod.ai_assisted:
            tags.add("ai")
        if R.reported(entry):
            tags.add("reported")
        if entry and entry.get("bug"):
            tags.add("bugs")
        if self.compat_installed(mod)[0] == "outdated":
            tags.add("outdated")
        return tags

    def set_unsafe(self, on: bool) -> bool:
        if on and not self.unsafe and not self._confirm(
                "UNSAFE BROWSING", "Show and allow installing every mod NOVA finds, including mods confirmed "
                "malicious, held for review after several malicious reports, or confirmed to use stolen assets or "
                "break the Nuclear Option EULA?\n\nThis is how NOVA worked before 1.8. NOVA still warns you before "
                "installing a reported mod.", "TURN ON UNSAFE BROWSING"):
            return False
        self.settings.data["unsafe_browsing"] = on
        self.settings.save()
        self.notify("⚠ Unsafe browsing on — nothing is hidden." if on else "Safe browsing on.")
        self.refresh_all()
        return True

    def _blocked_install(self, mod: Mod) -> bool:
        """Safe browsing: refuse mods it hides. True = blocked."""
        why = self.hidden_reason(mod)
        if not why:
            return False
        box = QMessageBox(self)
        box.setWindowTitle("BLOCKED")
        box.setText(f"☣ NOVA won't install {mod.name}: {why.lower()}.\n\n"
                    "Reports and the maintainers' decision are on the mod page. To install it anyway, turn on "
                    "Unsafe browsing in Settings → Safety.")
        read = box.addButton("READ REPORTS", QMessageBox.AcceptRole)
        box.addButton("OK", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is read:
            self.open_mod(mod)
        return True

    def _show_disclaimer(self):
        if self.settings.data.get("disclaimer_seen"):
            return
        box = QMessageBox(self)
        box.setWindowTitle("ABOUT NOVA")
        box.setText(f"{DISCLAIMER}\n\nNOVA lists mods made by the community. Mods belong to their authors, and "
                    "you install them at your own risk. Safe browsing (on by default) hides mods that players and "
                    "maintainers have flagged as malicious, stolen or EULA-breaking.")
        box.addButton("GOT IT", QMessageBox.AcceptRole)
        box.exec()
        self.settings.data["disclaimer_seen"] = True
        self.settings.save()

    def report_level(self, mod: Mod) -> str:
        return R.level(self.reports.get(mod.id))

    def _notice_reported(self):
        """Tell the user once when a mod they have installed gets reported as malicious."""
        seen = self.settings.data.setdefault("seen_reports", {})
        hits = []
        for mid, rec in self.library.installed.items():
            entry = self.reports.get(mid)
            lvl = R.level(entry)
            hidden = R.hidden_reason(entry)
            if lvl not in ("confirmed", "malicious", "suspect") and not hidden:
                continue
            stamp = f"{lvl}:{entry.get('malicious', 0)}:{hidden}"
            if seen.get(mid) != stamp:
                seen[mid] = stamp
                hits.append(f"  • {rec['mod'].get('name', mid)} — {R.summary(entry)}")
        if not hits:
            return
        self.settings.save()
        box = QMessageBox(self)
        box.setWindowTitle("REPORTED MODS INSTALLED")
        box.setText("☣ Mods you have installed have been reported:\n\n" + "\n".join(hits) +
                    "\n\nRead the reports on each mod's page and uninstall anything you don't trust.")
        look = box.addButton("OPEN MY HANGAR", QMessageBox.AcceptRole)
        look.setObjectName("primary")
        box.addButton("LATER", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is look:
            self.go("library")

    def _warn_reported(self, mod: Mod) -> bool:
        """Before installing: make the user look at malicious reports. True = go ahead."""
        entry = self.reports.get(mod.id)
        lvl = R.level(entry)
        hidden = R.hidden_reason(entry)
        if (lvl not in ("confirmed", "malicious", "suspect") and not hidden) or mod.id in self._report_ok:
            return True
        box = QMessageBox(self)
        if hidden and lvl != "confirmed" and lvl != "malicious":
            box.setWindowTitle(hidden.split(" —")[0])
            head = f"☣ {mod.name}: {hidden.lower()}.\n\n{R.summary(entry)}."
        elif lvl == "confirmed":
            box.setWindowTitle("CONFIRMED MALICIOUS")
            head = (f"☣ {mod.name} has been CONFIRMED MALICIOUS by the NOVA maintainers.\n\n"
                    "Installing it can harm your PC or your account. NOVA strongly recommends you don't.")
        elif lvl == "malicious":
            box.setWindowTitle("REPORTED MALICIOUS")
            head = (f"☣ {entry['malicious']} players have reported {mod.name} as malicious.\n\n"
                    "These reports aren't verified yet, but several separate accounts agree.")
        else:
            box.setWindowTitle("REPORTED")
            head = (f"⚠ {mod.name} was reported as malicious by {entry['malicious']} player"
                    f"{'s' if entry['malicious'] != 1 else ''}. The report hasn't been verified.")
        box.setText(head + "\n\nRead the reports before deciding.")
        read = box.addButton("READ REPORTS", QMessageBox.HelpRole)
        read.setObjectName("primary")
        go = box.addButton("INSTALL ANYWAY", QMessageBox.DestructiveRole)
        go.setObjectName("danger")
        box.addButton("CANCEL", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is read:
            self.open_mod(mod)
            return False
        if box.clickedButton() is go:
            self._report_ok.add(mod.id)
            return True
        return False

    def report_mod(self, mod: Mod, version: str = ""):
        """Ask what's wrong, then file a public report on nova-catalog."""
        rec = self.library.installed.get(mod.id) or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(f"REPORT {mod.name}")
        dlg.setMinimumWidth(820)
        radios = {k: QRadioButton(f"{name.upper()} — {R.KIND_HELP[k]}") for k, name in R.KINDS.items()}
        radios["malicious"].setChecked(True)
        ver = QLineEdit(version or rec.get("version", "") or mod.version)
        ver.setPlaceholderText("which version (leave blank if unsure)")
        text = QPlainTextEdit()
        text.setPlaceholderText("What did you see? For malicious code: which file, what it does, links to proof. "
                                "For bugs: what you did, what happened, BepInEx log lines.")
        text.setMinimumHeight(140)
        note = label("Reports are public: they become an issue on github.com/UrFavOperator/nova-catalog under your "
                     "GitHub account, and each account counts once per mod. False reports are closed by the "
                     "maintainers. To take yours back, close the issue.", "sub", wrap=True)
        send = QPushButton("SEND REPORT", objectName="primary", cursor=Qt.PointingHandCursor)
        cancel = QPushButton("CANCEL", cursor=Qt.PointingHandCursor)
        send.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        dlg.setLayout(vbox(label(f"WHAT'S WRONG WITH {mod.name.upper()}?", "h2"), *radios.values(),
                           label("VERSION", "specKey"), ver, label("DETAILS", "specKey"), text, note,
                           hbox(None, cancel, send), margins=(22, 20, 22, 20), spacing=10))
        if dlg.exec() != QDialog.Accepted:
            return
        kind = next(k for k, r in radios.items() if r.isChecked())
        args = (mod.id, mod.name, kind, ver.text().strip(), text.toPlainText(), mod.html_url)
        token = self.settings.token

        def browser():
            QDesktopServices.openUrl(QUrl(R.issue_url(*args)))
            self.notify("Opened your report on GitHub — press Create (or Submit new issue) there to send it. "
                        "It shows up in NOVA within a few minutes.")

        if not token:
            browser()
            return

        def ok(url):
            self.notify(f"✔ Report sent: {url}  — it shows up in NOVA within a few minutes.")
            QTimer.singleShot(90_000, lambda: self.load_reports(fresh=True))

        self.run(R.submit, token, *args, on_done=ok, on_fail=lambda _e: browser())

    # ---------------------------------------------------------------- NOVA self-update
    def check_nova_update(self, quiet: bool = False):
        def ok(release):
            newer = updater.is_newer(release)
            self.nova_release = release if newer else None
            tag = release.get("tag_name", "")
            self.update_btn.setText(f"⬆  UPDATE NOVA → {tag}")
            self.update_btn.setVisible(newer)
            self.settings_page.show_update(
                f"NOVA {tag} is out (you have {APP_VERSION})." if newer else f"✔ You have the latest NOVA ({APP_VERSION}).",
                newer)
            if newer:
                self.notify(f"NOVA {tag} is out — hit UPDATE NOVA in the sidebar.")
            elif not quiet:
                self.notify(f"NOVA {APP_VERSION} is the latest version.")

        def fail(err):
            self.settings_page.show_update(f"✖ {err}", False, error=True)
            if not quiet:
                self.notify(err, error=True)

        if not quiet:
            self.settings_page.show_update("Checking GitHub for a newer NOVA ...", False)
        self.run(updater.latest_release, self.gh, on_done=ok, on_fail=fail)

    def update_nova(self):
        rel = self.nova_release
        if rel is None:
            self.check_nova_update()
            return
        if self.busy:
            self.notify("Wait for the current install to finish first.", error=True)
            return
        notes = (rel.get("body") or "").strip()
        notes = (notes[:700] + " …") if len(notes) > 700 else notes
        if not self._confirm("UPDATE NOVA", f"Update NOVA {APP_VERSION} → {rel.get('tag_name')}?\n\n"
                             + (notes + "\n\n" if notes else "")
                             + "NOVA downloads the update, closes, and reopens on the new version. "
                               "Your settings, favorites and installed mods are kept.", "UPDATE && RESTART"):
            return
        self._start_busy(f"Downloading NOVA {rel.get('tag_name')} ...")

        def ok(package):
            self._end_busy()
            try:
                updater.apply(package)
            except OSError as e:
                self.notify(f"Update failed: {e}", error=True)
                return
            self.notify("Restarting into the new NOVA ...")
            QTimer.singleShot(300, QApplication.quit)

        self.run(updater.download, self.gh, rel, on_done=ok, on_progress=self._progress,
                 on_fail=lambda e: (self._end_busy(), self.notify(f"Update failed: {e}", error=True)))

    # ---------------------------------------------------------------- shared mod list
    def load_shared(self, then=None, fail=None, fresh: bool = False):
        """Fetch the shared list (for pack codes) if we don't have it yet, then call then(data)."""
        if self.shared is not None and not fresh:
            if then:
                then(self.shared)
            return

        def ok(data):
            self.shared = data
            if then:
                then(data)

        self.run(shared.fetch, self.gh, 0 if fresh else 3600, fresh, on_done=ok, on_fail=fail or (lambda _e: None))

    def post_mods(self, then=None):
        """Developer: add installed mods missing from the shared list, rebuild it, then call then(data)."""
        token = self.settings.developer_token
        if not token:
            self.notify("Add a developer token in Settings → Developer first.", error=True)
            return
        installed = dict(self.library.installed)

        def job():
            miss = shared.missing(shared.fetch(self.gh, fresh=True), installed)
            if not miss:
                return 0, False
            shared.post_mods(token, miss)
            return len(miss), shared.start_catalog_job(token)

        def ok(res):
            n, started = res
            if not n:
                self.notify("All your mods are already in the shared list.")
                self.load_shared(then=then, fresh=True)
            elif not started:
                self.notify(f"Posted {n} mods — they join the shared list at its next update (within 6 hours). Give "
                            "the developer token Actions: read and write on nova-mod-hub to make it immediate.")
            else:
                self.notify(f"Posted {n} mods — rebuilding the shared list, about 2 minutes ...")
                self._start_busy(f"Rebuilding the shared list with {n} posted mods ...")
                self._wait_for_list(installed, then, time.time() + 600)

        self.run(job, on_done=ok, on_fail=lambda e: self.notify(f"Posting failed: {e}", error=True))

    def _wait_for_list(self, installed: dict, then, deadline: float):
        def check(data):
            if not shared.missing(data, installed):
                self._end_busy()
                self.shared = data
                self.notify("✔ Your mods are in the shared list — codes are ready.")
                if then:
                    then(data)
            elif time.time() > deadline:
                self._end_busy()
                self.notify("The shared list is taking longer than usual — try again in a few minutes.", error=True)
            else:
                retry()

        def retry():
            QTimer.singleShot(20000, lambda: self.run(shared.fetch, self.gh, 0, True, on_done=check,
                                                      on_fail=lambda _e: retry()))

        retry()

    def publish_pack(self, pack: dict, then):
        token = self.settings.developer_token
        if not token:
            self.notify("Add a developer token in Settings → Developer first.", error=True)
            return
        self.run(shared.publish_pack, token, pack, on_done=then,
                 on_fail=lambda e: self.notify(f"Publishing failed: {e}", error=True))

    def publish_overrides(self):
        token = self.settings.developer_token
        if not token:
            self.notify("Add a developer token in Settings → Developer first.", error=True)
            return
        n = len(self.library.overrides)
        self.run(shared.publish_overrides, token, dict(self.library.overrides),
                 on_done=lambda _r: self.notify(f"Published {n} category fixes — they reach everyone with the "
                                                "next shared list update (within 6 hours)."),
                 on_fail=lambda e: self.notify(f"Publishing failed: {e}", error=True))

    # ---------------------------------------------------------------- mod packs
    def export_pack(self):
        from .packs import ExportPackDialog
        ExportPackDialog(self).exec()

    def import_pack(self, text: str = ""):
        from .packs import ImportPackDialog
        dlg = ImportPackDialog(self, text)
        if dlg.exec():
            self._install_pack(dlg.pack, dlg.selected())

    def handle_link(self, text: str):
        """A nova:// link opened from the browser or another NOVA launch."""
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if P.LINK_PREFIX in text:
            self.import_pack(text)

    def _install_pack(self, pack: dict, entries: list[dict]):
        if self.busy:
            self.notify("Another install is running — hang on.", error=True)
            return
        if not self.settings.game_dir or not self.settings.game_dir.exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            self.go("settings")
            return
        for e in entries:
            if e["s"] == "nexus":
                mod = P.entry_mod(e, self.mods_by_id)
                if not self.library.is_favorite(mod.id):
                    self.library.toggle_favorite(mod)
        nexus = sum(1 for e in entries if e["s"] == "nexus")
        github = [e for e in entries if e["s"] == "github"]
        if not github:
            self.notify(f"{nexus} Nexus mods added to Favorites — install them from there.")
            self.refresh_all()
            return
        known = dict(self.mods_by_id)

        def resolve(progress):
            items, failed = [], []
            for i, e in enumerate(github):
                mod = P.entry_mod(e, known)
                progress(f"Resolving {mod.name} ...", i, len(github))
                want = (e.get("v") or "").lstrip("vV")
                try:
                    releases = self.gh.releases(mod.owner, mod.repo)
                except Exception as ex:
                    failed.append(f"{mod.name} ({ex})")
                    continue
                if want.startswith("source@"):
                    pkg = source_package(mod)
                else:
                    pkg = next((p for p in release_packages(mod, releases) if want and p.version.lstrip("vV") == want),
                               None) or pick_package(mod, releases) or source_package(mod)
                items.append((mod, pkg))
            return items, failed

        def resolved(res):
            self._end_busy()
            items, failed = res
            if failed:
                self.notify(f"Couldn't reach: {', '.join(failed)}", error=True)
            extra = f"  {nexus} Nexus mods were added to Favorites." if nexus else ""
            held = [m.name for m, _ in items if self.hidden_reason(m)]
            if held:
                self.notify(f"Skipped (blocked by safe browsing): {', '.join(held)}", error=True)
            items = [(m, p) for m, p in items if not self.hidden_reason(m) and self._warn_reported(m)]
            if not items:
                return
            self.notify(f"Installing {len(items)} mods from {pack.get('title') or 'the pack'} ...{extra}")
            if not self.settings.bepinex_installed():
                if self._confirm("BEPINEX MISSING", "This pack needs the BepInEx mod loader, which isn't installed."
                                 "\n\nInstall BepInEx 5 and ConfigurationManager first?", "SET UP MOD LOADER"):
                    self.setup_loader(then=lambda: self._install_chain(items))
                    return
            self._install_chain(items)

        self._start_busy(f"Reading {pack.get('title') or 'mod pack'} ...")
        self.run(resolve, on_done=resolved, on_progress=self._progress,
                 on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))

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

    def install(self, mod: Mod, details: dict | None = None, pkg: Package | None = None):
        """Install `pkg` (a version picked on the mod page) or the best default version."""
        if self.busy:
            self.notify("Another install is running — hang on.", error=True)
            return
        s = self.settings
        if not s.game_dir or not s.game_dir.exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            self.go("settings")
            return
        if self._blocked_install(mod) or not self._warn_reported(mod):
            return
        if mod.source == "workshop":
            self.open_in_steam(mod)
            return
        if mod.source == "nexus":
            if pkg is None:
                self._start_busy(f"Reading files for {mod.name} ...")
                self.run(S.nexus_details, self.gh, mod,
                         on_done=lambda d: (self._end_busy(), self._nexus_first(mod, d)),
                         on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))
                return
            self.install_nexus(mod, pkg)
            return
        if details is None and pkg is None:
            self._start_busy(f"Reading releases for {mod.name} ...")
            self.run(lambda: {"releases": self.gh.releases(mod.owner, mod.repo)},
                     on_done=lambda d: (self._end_busy(), self.install(mod, d)),
                     on_fail=lambda e: (self._end_busy(), self.notify(e, error=True)))
            return
        if pkg is None:
            pkg = pick_package(mod, details.get("releases", [])) or source_package(mod)
        if pkg.from_source and not self._confirm(
                "REPOSITORY SNAPSHOT", f"Install a snapshot of the {mod.name} repository instead of a release?\n\n"
                "This usually only works for asset or mission packs; code mods normally need a compiled "
                "release.", "INSTALL SNAPSHOT"):
            return
        self._install_resolved(mod, pkg)

    def _install_resolved(self, mod: Mod, pkg: Package):
        """Safety prompts, dependencies and BepInEx, then install."""
        s = self.settings
        if not s.game_dir or not s.game_dir.exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            return
        if (mod.source == "github" and not mod.registry and s.data.get("warn_unreviewed", True)
                and not self._warn_unreviewed(mod)):
            return
        if not self._warn_outdated(mod, pkg):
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
                             "Install BepInEx 5 and ConfigurationManager now?", "SET UP MOD LOADER"):
                self.setup_loader(then=lambda: self._install_chain(queue + [(mod, pkg)]))
                return
        self._install_chain(queue + [(mod, pkg)])

    # ---------------------------------------------------------------- Nexus Mods
    def _nexus_first(self, mod: Mod, details: dict):
        from ..installer import nexus_packages
        pkgs = nexus_packages(details.get("files", []))
        if not pkgs:
            self.notify(f"{mod.name} has no downloadable files on Nexus.", error=True)
            return
        self.install_nexus(mod, pkgs[0])

    def install_nexus(self, mod: Mod, pkg: Package):
        key = self.settings.nexus_key
        if not key:
            self._nexus_manual(mod, pkg)
            return
        self._start_busy(f"Asking Nexus Mods for {pkg.filename} ...")

        def ok(urls):
            self._end_busy()
            if not urls:
                return self._nexus_manual(mod, pkg)
            name = urllib.parse.unquote(urllib.parse.urlparse(urls[0]).path.rsplit("/", 1)[-1])
            self._install_resolved(mod, Package(urls[0], name or pkg.filename, pkg.version, note=pkg.note))

        def fail(_err):
            self._end_busy()
            self.notify("Nexus only gives direct downloads to Premium accounts — using the website instead.")
            self._nexus_manual(mod, pkg)

        self.run(S.nexus_download_urls, self.gh, key, mod, pkg.nexus_file, on_done=ok, on_fail=fail)

    @staticmethod
    def downloads_dir() -> Path:
        d = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        return Path(d) if d else Path.home() / "Downloads"

    def _download_match(self, pkg: Package, folder: Path, skip: set[str]) -> Path | None:
        """A finished download of `pkg` in `folder`.

        Nexus names downloads "<file name>-<mod id>-<version>-<timestamp>.zip" and browsers may append
        " (1)", so match on the file's title or old-style filename, and on its exact size when known.
        """
        norm = lambda t: "".join(ch for ch in t.lower() if ch.isalnum())
        wants = {norm(pkg.title), norm(Path(pkg.filename).stem)} - {""}
        try:
            files = list(folder.iterdir())
        except OSError:
            return None
        for f in files:
            if f.name in skip or not f.is_file() or f.suffix.lower() not in (".zip", ".7z", ".dll", ".nobp"):
                continue
            stem = norm(f.stem)
            if any(stem.startswith(w) for w in wants) and (not pkg.size or f.stat().st_size == pkg.size):
                if not any((folder / (f.name + ext)).exists() for ext in (".part", ".crdownload")):
                    return f
        return None

    def _nexus_manual(self, mod: Mod, pkg: Package):
        folder = self.downloads_dir()
        existing = self._download_match(pkg, folder, set())
        if existing and self._confirm("ALREADY DOWNLOADED", f"Found {existing.name} in {folder}.\n\n"
                                      "Install that file?", "INSTALL IT"):
            self._install_resolved(mod, Package(str(existing), existing.name, pkg.version, note="Nexus file"))
            return
        QDesktopServices.openUrl(QUrl(S.nexus_file_page(mod, pkg.nexus_file)))
        seen = {f.name for f in folder.iterdir()} if folder.is_dir() else set()
        self._watching_download = {"mod": mod, "pkg": pkg, "dir": folder, "seen": seen,
                                   "until": time.time() + 20 * 60}
        if not hasattr(self, "_dl_timer"):
            self._dl_timer = QTimer(self, interval=2000, timeout=self._poll_download)
        self._dl_timer.start()
        self.notify(f"Waiting for {pkg.filename} in {folder} ...")
        box = QMessageBox(self)
        box.setWindowTitle("DOWNLOAD FROM NEXUS")
        box.setText(f"NOVA opened {pkg.title or pkg.filename} on Nexus Mods in your browser.\n\n"
                    "Click “Manual download” there (you may need to log in). NOVA is watching\n"
                    f"{folder}\nand installs the file the moment it finishes downloading.")
        box.addButton("OK", QMessageBox.AcceptRole).setObjectName("primary")
        pick = box.addButton("CHOOSE FILE…", QMessageBox.ActionRole)
        stop = box.addButton("STOP WAITING", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is pick:
            self._stop_download_watch()
            self.install_from_file(mod, pkg)
        elif box.clickedButton() is stop:
            self._stop_download_watch()
            self.notify("Stopped waiting for the Nexus download.")

    def _stop_download_watch(self):
        self._watching_download = None
        if hasattr(self, "_dl_timer"):
            self._dl_timer.stop()

    def _poll_download(self):
        w = self._watching_download
        if not w or time.time() > w["until"]:
            self._stop_download_watch()
            return
        f = self._download_match(w["pkg"], w["dir"], w["seen"])
        if f is None:
            return
        size = f.stat().st_size
        if w.get("last") != (f.name, size):  # wait one more tick so a still-growing file isn't grabbed
            w["last"] = (f.name, size)
            return
        self._stop_download_watch()
        self.notify(f"Download finished: {f.name}")
        self._install_resolved(w["mod"], Package(str(f), f.name, w["pkg"].version, note="Nexus file"))

    def install_from_file(self, mod: Mod, pkg: Package | None = None):
        f, _ = QFileDialog.getOpenFileName(self, f"Choose the file for {mod.name}", str(self.downloads_dir()),
                                           "Mod packages (*.zip *.7z *.dll *.nobp);;All files (*)")
        if f:
            self._install_resolved(mod, Package(f, Path(f).name, pkg.version if pkg else "local file",
                                                note="local file"))

    # ---------------------------------------------------------------- Steam Workshop
    def open_in_steam(self, mod: Mod):
        if not QDesktopServices.openUrl(QUrl(S.steam_item_url(mod))):
            QDesktopServices.openUrl(QUrl(mod.html_url))
        verb = "Unsubscribe" if self.library.is_installed(mod.id) else "Subscribe"
        self.notify(f"Opened {mod.name} in Steam — hit {verb}; NOVA updates on its own.")

    def _watch_workshop(self):
        dirs = [str(d) for d in S.workshop_content_dirs()]
        old = self.ws_watch.directories()
        if old:
            self.ws_watch.removePaths(old)
        if dirs:
            self.ws_watch.addPaths(dirs)

    def refresh_workshop(self):
        before = set(self.library.workshop)
        self.library.refresh_workshop()
        self._watch_workshop()
        now = set(self.library.workshop)
        added, removed = now - before, before - now
        if added or removed:
            self.notify(f"Workshop: {len(added)} new subscription{'s' * (len(added) != 1)}, {len(removed)} removed.")
        self._fetch_workshop_meta()
        for page in (self.liveries, self.library_page, self.favorites):
            page.refresh()
        if self.stack.currentWidget() is self.detail and self.detail.mod and self.detail.mod.source == "workshop":
            self.detail.rebuild()
        self._update_side_status()

    def _fetch_workshop_meta(self):
        missing = [wid for wid in self.library.workshop if wid not in self.workshop_meta]
        if not missing:
            return

        def done(found: dict):
            self.workshop_meta.update(found)
            self.liveries.refresh()
            self.library_page.refresh()

        run_task(S.workshop_items, self.gh, missing, on_done=done, on_fail=lambda _e: None)

    def workshop_mods(self, kind: str) -> list[Mod]:
        """Subscribed Workshop items of one kind ("livery" or "mission"), newest metadata we have."""
        want = {"livery": "AircraftLivery", "mission": "Mission"}[kind]
        out = []
        for wid, rec in self.library.workshop.items():
            if rec.get("type") != want:
                continue
            m = self.workshop_meta.get(wid) or Mod(
                id=f"workshop:{wid}", owner="Steam user", repo="", name=rec.get("name") or f"Workshop item {wid}",
                source="workshop", ext_id=wid, html_url=S.WORKSHOP_ITEM + wid, kind=kind,
                category="liveries" if kind == "livery" else "missions")
            if kind == "livery" and rec.get("aircraft"):
                m.aircraft = rec["aircraft"]  # the game's own metadata beats tag guessing
            out.append(m)
        return out

    # ---------------------------------------------------------------- plugins folder
    def scan_plugins(self, report: bool = False):
        pd = self.settings.plugins_dir
        if not pd or not pd.is_dir():
            self.notify("No BepInEx/plugins folder found — set the game folder or install BepInEx.", error=True)
            return
        res = self.library.scan_plugins(self.mods)
        self.refresh_all()
        m, u, d = res["matched"], res["unknown"], res["dropped"]
        self.notify(f"Plugins scan: {len(m)} matched, {len(u)} unrecognised, {len(d)} gone.")
        if not report:
            return
        tracked = sum(1 for mid in self.library.installed if mid != BEPINEX_ID)
        lines = [f"Scanned {pd}", ""]
        if m:
            lines += ["Recognised:"] + [f"  • {e.name}  →  {mod.name} ({mod.owner})" for e, mod in m] + [""]
        if u:
            lines += ["Not matched to a known mod (tracked as local):"] + [f"  • {e.name}" for e in u] + [""]
        if d:
            lines += [f"Removed {len(d)} record(s) whose files no longer exist.", ""]
        if not (m or u or d):
            lines.append("Nothing new: everything in the folder is already tracked.")
        lines.append(f"{tracked} mods tracked in MY HANGAR.")
        QMessageBox.information(self, "PLUGINS SCAN", "\n".join(lines))

    # ---------------------------------------------------------------- game / theme
    def launch_game(self):
        s = self.settings
        exe = s.game_dir / GAME_EXE if s.game_dir else None
        if not exe or not exe.exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            self.go("settings")
            return
        if not IS_WINDOWS and s.bepinex_installed() and not s.data.get("skip_launch_check"):
            opts = steam_launch_options()
            if opts is not None and "winhttp" not in opts:
                box = QMessageBox(self)
                box.setWindowTitle("BEPINEX WON'T LOAD")
                box.setText("Your Steam launch options for Nuclear Option don't include the BepInEx override, "
                            "so mods won't load under Proton.\n\nIn Steam → Nuclear Option → Properties → "
                            'Launch Options, set:\n\nWINEDLLOVERRIDES="winhttp=n,b" %command%')
                cb = QCheckBox("Don't check again")
                box.setCheckBox(cb)
                go = box.addButton("LAUNCH ANYWAY", QMessageBox.AcceptRole)
                copy = box.addButton("COPY OPTION", QMessageBox.ActionRole)
                box.addButton("CANCEL", QMessageBox.RejectRole)
                box.exec()
                if cb.isChecked():
                    s.data["skip_launch_check"] = True
                    s.save()
                if box.clickedButton() is copy:
                    QApplication.clipboard().setText('WINEDLLOVERRIDES="winhttp=n,b" %command%')
                    self.notify("Launch option copied — paste it into Steam.")
                    return
                if box.clickedButton() is not go:
                    return
        ok = QDesktopServices.openUrl(QUrl(f"steam://rungameid/{STEAM_APP_ID}"))
        if not ok:
            if IS_WINDOWS:
                subprocess.Popen([str(exe)], cwd=str(s.game_dir))
                ok = True
            else:
                ok = QProcess.startDetached("steam", ["-applaunch", STEAM_APP_ID])[0]
        if not ok:
            self.notify("Couldn't reach Steam. Is it installed and running?", error=True)
            return
        self.notify("Launching Nuclear Option through Steam ...")
        self.launch_btn.setEnabled(False)
        self.launch_btn.setText("▶  LAUNCHING ...")
        QTimer.singleShot(12000, lambda: (self.launch_btn.setEnabled(True),
                                          self.launch_btn.setText("▶  LAUNCH GAME")))

    def apply_theme(self, primary: str, accent: str):
        """Recolour the whole app live and remember the choice."""
        T.set_colors(primary, accent)
        self.settings.set_theme_colors(T.CYAN, T.MAGENTA)
        app = QApplication.instance()
        app.setStyleSheet(T.stylesheet(self.display_font, self.mono_font))
        pal = app.palette()
        pal.setColor(QPalette.Link, QColor(T.CYAN))
        pal.setColor(QPalette.LinkVisited, QColor(T.MAGENTA))
        app.setPalette(pal)
        app.setWindowIcon(QIcon(make_icon()))
        if self.stack.currentWidget() is self.detail:
            self.detail.rebuild()
        for w in app.allWidgets():
            w.update()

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
        self.setup_loader(then=then)

    def setup_loader(self, then=None):
        """Install BepInEx 5 + ConfigurationManager on a fresh game, or update whichever is out of date."""
        if self.busy:
            self.notify("Another install is running — hang on.", error=True)
            return
        game = self.settings.game_dir
        if not game or not (game / GAME_EXE).exists():
            self.notify("Set your Nuclear Option folder first.", error=True)
            self.go("settings")
            return
        fresh = not self.settings.bepinex_installed()
        cm_mod = self.mods_by_id.get(CONFIGMANAGER_ID)
        self._start_busy("Setting up the mod loader ...")

        def job(progress):
            lib = self.library
            done = []
            have = G.local_info(game)
            bep_pkg, cm_pkg = lib.latest_bepinex(), lib.latest_configmanager()
            bep_new, cm_new = bep_pkg.version.lstrip("vV"), cm_pkg.version.lstrip("vV")
            if not have.bepinex or _older(have.bepinex, bep_new):
                lib.install_bepinex(progress, bep_pkg)
                done.append(f"BepInEx {bep_new}" + (f" (was {have.bepinex})" if have.bepinex else ""))
            rec = lib.installed.get(CONFIGMANAGER_ID)
            if not have.configmanager or _older(have.configmanager, cm_new) or not rec:
                lib.install_configmanager(cm_mod, progress, cm_pkg)
                done.append(f"ConfigurationManager {cm_new}"
                            + (f" (was {have.configmanager})" if have.configmanager and
                               _older(have.configmanager, cm_new) else ""))
            return done

        def ok(done):
            self._end_busy()
            self.notify(("✔ Installed " + ", ".join(done)) if done else "✔ Mod loader is already up to date.")
            self._after_loader_change(fresh and bool(done))
            if then:
                then()

        def fail(e):
            self._end_busy()
            self.notify(f"Mod loader setup failed: {e}", error=True)
            self._after_loader_change(False)

        self.run(job, on_done=ok, on_progress=self._progress, on_fail=fail)

    def _after_loader_change(self, fresh: bool):
        self.settings_page.refresh()
        self.refresh_game_info()
        self.refresh_all()
        if fresh:
            text = ("BepInEx and ConfigurationManager are installed.\n\nLaunch the game once so BepInEx can "
                    "create its files. In game, press F1 to open mod settings.")
            if not IS_WINDOWS and "winhttp" not in (steam_launch_options() or ""):
                text += ("\n\nLinux / Proton: in Steam open Nuclear Option → Properties → Launch Options and set:\n\n"
                         'WINEDLLOVERRIDES="winhttp=n,b" %command%\n\n'
                         "Without it, Proton won't load BepInEx. "
                         "(It's on your clipboard.)")
                QApplication.clipboard().setText('WINEDLLOVERRIDES="winhttp=n,b" %command%')
            QMessageBox.information(self, "MOD LOADER READY", text)

    # ---------------------------------------------------------------- game version
    def refresh_game_info(self, force: bool = False):
        game = self.settings.game_dir
        if force:
            self.notify("Reading the game folder and Steam ...")

        def job():
            info = G.local_info(game)
            if info.exists:
                try:
                    G.add_steam_info(info, self.gh.get_json(G.STEAM_INFO_URL, ttl=0 if force else 3600))
                except Exception:
                    pass
            try:
                loader = self.library.loader_status()
            except Exception as e:
                loader = {"error": str(e)}
            return info, loader

        def ok(res):
            info, loader = res
            first = self.game_info is None
            self.game_info, self._compat = info, {}
            self.game_page.loader = loader
            self.game_page.refresh()
            self._update_side_status()
            self._repaint_grids()
            if self.stack.currentWidget() is self.detail:
                self.detail.rebuild()
            self.library_page.refresh()
            if force:
                self.notify(f"Nuclear Option {info.label}." if info.exists else "Game folder not found.")
            if first:
                self._notice_game_update(info)

        self.run(job, on_done=ok, on_fail=lambda e: self.notify(f"Couldn't read the game version: {e}", error=True))

    def _notice_game_update(self, info: G.GameInfo):
        """Tell the user once when the game moved to a new version since NOVA last looked."""
        if not info.exists or not info.version:
            return
        s = self.settings
        seen = s.data.get("seen_game_version", "")
        s.data["seen_game_version"] = info.version
        s.save()
        if not seen or G.minor(seen) >= G.minor(info.version):
            return
        outdated = sum(1 for mid, rec in self.library.installed.items()
                       if self.compat_installed(self.mods_by_id.get(mid) or Mod.from_dict(rec["mod"]),
                                                rec)[0] == "outdated")
        more = (f" {outdated} of your installed mods may be outdated — see the GAME tab." if outdated else "")
        self.notify(f"Nuclear Option updated from {seen} to {info.version}.{more}")

    def compat(self, mod: Mod, version: str = "", published: str = "", notes: str = "") -> tuple[str, str]:
        """("ok" | "outdated" | "unknown", why) for a mod (or one version of it) against the installed game."""
        key = (mod.id, version, published, hash(notes), mod.updated_at)
        hit = self._compat.get(key)
        if hit is None:
            hit = self._compat[key] = G.compatibility(mod, self.game_info, version, published, notes)
        return hit

    def compat_installed(self, mod: Mod, rec: dict | None = None) -> tuple[str, str]:
        """Compatibility of the version that's installed (or of the mod in general when it isn't)."""
        rec = rec if rec is not None else self.library.installed.get(mod.id)
        if not rec:
            return self.compat(mod)
        return self.compat(mod, rec.get("version", ""), rec.get("published", ""), rec.get("notes", ""))

    def compat_pkg(self, mod: Mod, pkg: Package) -> tuple[str, str]:
        return self.compat(mod, pkg.version, pkg.published, pkg.notes)

    def _warn_outdated(self, mod: Mod, pkg: Package) -> bool:
        status, why = self.compat_pkg(mod, pkg)
        if status != "outdated" or not self.settings.data.get("warn_outdated", True):
            return True
        box = QMessageBox(self)
        box.setWindowTitle("MAY BE OUTDATED")
        box.setText(f"⚠ {mod.name} {pkg.version or ''} may not be up to date with your game "
                    f"({self.game_info.label}).\n\n{why}\n\nOutdated mods can fail to load, break features or "
                    "crash the game. Check the mod page for a newer version first.")
        cb = QCheckBox("Don't warn me about outdated mods again")
        box.setCheckBox(cb)
        ok = box.addButton("INSTALL ANYWAY", QMessageBox.AcceptRole)
        box.addButton("CANCEL", QMessageBox.RejectRole)
        box.exec()
        if cb.isChecked():
            self.settings.data["warn_outdated"] = False
            self.settings.save()
        return box.clickedButton() is ok

    def check_updates(self):
        ids = [mid for mid in self.library.installed if mid != BEPINEX_ID and not mid.startswith("local:")]
        if not ids:
            self.notify("Nothing installed yet.")
            return
        self._start_busy(f"Checking {len(ids)} mods for updates ...")

        def job():
            found = {}
            for mid in ids:
                m = self.mods_by_id.get(mid) or Mod.from_dict(self.library.installed[mid]["mod"])
                if m.source == "nexus":
                    if m.version:
                        found[mid] = m.version
                    continue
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
