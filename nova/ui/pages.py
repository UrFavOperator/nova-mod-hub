"""Browse / Library / Favorites grids, the mod detail view and settings."""
from __future__ import annotations

import html
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
                               QPushButton, QScrollArea, QTextBrowser, QWidget)

from .. import game as G
from .. import reports as R
from .. import sources as S
from ..catalog import CATEGORIES, CATEGORY_LABEL, SOURCE_LABEL, Mod, advantages, creator_key, no_source
from ..config import APP_VERSION, DISCLAIMER, DEFAULT_ACCENT, DEFAULT_PRIMARY, IS_WINDOWS, steam_launch_options
from ..installer import nexus_packages, pick_package, release_packages, source_package
from . import theme as T
from .widgets import CategoryBar, ColorEditor, FlowLayout, Gallery, ModGrid, glow, hbox, hline, label, vbox

SORTS = [("stars", "MOST STARS"), ("newest", "NEWEST MODS"), ("updated", "RECENTLY UPDATED"), ("downloads", "MOST DOWNLOADS"),
         ("name", "NAME A-Z")]
# tags the FILTERS menu can hide (key, menu text)
TAG_FILTERS = [("unreviewed", "UNREVIEWED (not in a registry)"), ("nosource", "NO SOURCE LINK"),
               ("singleplayer", "SINGLE PLAYER ONLY (cheats, trainers...)"), ("ai", "AI-ASSISTED"),
               ("reported", "REPORTED BY PLAYERS"), ("bugs", "KNOWN BUGS"), ("outdated", "MAY BE OUTDATED")]
SOURCES = [("all", "ALL SOURCES"), ("github", "GITHUB"), ("nexus", "NEXUS MODS"), ("workshop", "STEAM WORKSHOP")]


def open_path(path: Path | None):
    if path:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def button(text: str, name: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def _elide(text: str, n: int = 60) -> str:
    return text if len(text) <= n else "…" + text[-(n - 1):]


class GridPage(QWidget):
    """Header + search/sort + category chips + card grid over some list of mods.

    A page can also show live Steam Workshop results instead: return query arguments from
    `remote_query()` and the grid pages through results as you scroll.
    """

    show_cats = True
    hide_blocked = False  # pages that browse other people's mods hide blocked creators
    safe_filter = False   # pages that apply safe browsing (everything but MY HANGAR)

    def __init__(self, ctx, title: str, empty_text: str):
        super().__init__()
        self.ctx = ctx
        self.empty_text = empty_text
        self.title = label(title, "h1")
        self.subtitle = label("", "sub")
        self.search = QLineEdit(placeholderText="SEARCH  name · author · description · tag")
        self.search.setClearButtonEnabled(True)
        self.sort = QComboBox()
        for key, text in SORTS:
            self.sort.addItem(text, key)
        self.sort.setFixedWidth(220)
        self.cats = CategoryBar()
        self.grid = ModGrid(ctx)
        self.grid.mod_activated.connect(ctx.open_mod)
        self.grid.delegate.favorite_clicked.connect(ctx.toggle_favorite)
        self.grid.delegate.install_clicked.connect(ctx.install)
        self.grid.menu_requested.connect(ctx.mod_menu)
        self.empty = label("", "sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        actions_box = QWidget()
        self.actions = FlowLayout(actions_box, spacing=8)  # wraps instead of squeezing
        self._debounce = QTimer(self, singleShot=True, interval=180, timeout=self.refresh)
        self.search.textChanged.connect(self._typed)
        self.sort.currentIndexChanged.connect(lambda _: self.refresh())
        self.cats.changed.connect(lambda _: self.refresh())
        self.extra = vbox()
        self.search_row = hbox(self.search, self.sort)
        self.body = hbox(vbox(self.empty, self.grid, spacing=0), spacing=14)
        self.setLayout(vbox(
            vbox(self.title, self.subtitle, 6, actions_box, spacing=2),
            self.search_row, self.cats, self.extra, self.body,
            margins=(28, 24, 20, 8), spacing=14))
        self._remote_key = None
        self._remote_page = 0
        self._remote_total = 0
        self._remote_ids: set[str] = set()
        self._remote_loading = False
        self.grid.verticalScrollBar().valueChanged.connect(self._maybe_more)
        self.hidden = 0
        self.held = 0
        self._hide_tags: set[str] = set()
        self.fav_only = None
        self.filters = button("⛉  FILTERS", "chip", "Hide mods with these tags")
        self.filter_menu = QMenu(self.filters)
        for key, text in TAG_FILTERS:
            act = self.filter_menu.addAction(f"Hide {text}")
            act.setCheckable(True)
            act.setData(key)
            act.toggled.connect(lambda on, k=key: self._toggle_tag(k, on))
        self.filters.setMenu(self.filter_menu)
        self.actions.addWidget(self.filters)
        if self.hide_blocked:
            self.fav_only = QPushButton("★  FAVORITE CREATORS", objectName="chip", checkable=True,
                                        cursor=Qt.PointingHandCursor)
            self.fav_only.setToolTip("Only show mods by creators you marked as favorites")
            self.fav_only.toggled.connect(lambda _: self.refresh())
            self.actions.addWidget(self.fav_only)

    def _toggle_tag(self, key: str, on: bool):
        hide = set(self.ctx.settings.data.get("hide_tags", []))
        hide = hide | {key} if on else hide - {key}
        self.ctx.settings.data["hide_tags"] = sorted(hide)
        self.ctx.settings.save()
        self.refresh()

    def _sync_filters(self) -> set[str]:
        hide = set(self.ctx.settings.data.get("hide_tags", []))
        for act in self.filter_menu.actions():
            act.blockSignals(True)
            act.setChecked(act.data() in hide)
            act.blockSignals(False)
        self.filters.setText(f"⛉  FILTERS ({len(hide)})" if hide else "⛉  FILTERS")
        return hide

    def safe_hidden(self, m: Mod) -> bool:
        return self.safe_filter and bool(self.ctx.hidden_reason(m))

    def keep(self, m: Mod) -> bool:
        """Safe browsing, tag filters, blocked creators and the FAVORITE CREATORS filter."""
        if self.safe_hidden(m):
            return False
        if self._hide_tags and self.ctx.mod_tags(m) & self._hide_tags:
            return False
        if not self.hide_blocked:
            return True
        if self.ctx.is_blocked(m):
            return False
        return not (self.fav_only and self.fav_only.isChecked()) or self.ctx.creator_state(m) == "fav"

    def hidden_note(self) -> str:
        bits = []
        if self.held:
            bits.append(f"☣ {self.held} hidden by safe browsing")
        if self.hidden:
            bits.append(f"⊘ {self.hidden} hidden from blocked creators")
        return "".join(f"  ·  {b}" for b in bits)

    def _typed(self, _):
        # live Workshop searches hit the network, so wait for a pause in typing
        self._debounce.setInterval(650 if self.remote_query() is not None else 180)
        self._debounce.start()

    def source(self) -> list[Mod]:
        raise NotImplementedError

    def remote_query(self) -> dict | None:
        """Keyword arguments for sources.workshop_query when showing live Workshop results."""
        return None

    def post_sort(self, mods: list[Mod]) -> list[Mod]:
        return mods

    def refresh(self):
        q = self.remote_query()
        self.cats.setVisible(self.show_cats and q is None)
        if q is not None:
            self._remote_refresh(q)
            return
        self._remote_key = None
        self._hide_tags = self._sync_filters()
        mods = self.source()
        self.hidden = sum(1 for m in mods if self.ctx.is_blocked(m)) if self.hide_blocked else 0
        self.held = sum(1 for m in mods if self.safe_hidden(m))
        mods = [m for m in mods if self.keep(m)]
        q = self.search.text().strip().lower()
        if q:
            terms = q.split()
            mods = [m for m in mods if all(t in " ".join(
                [m.name, m.owner, m.repo, m.description, " ".join(m.authors), " ".join(m.tags),
                 " ".join(m.topics), m.category, m.aircraft, m.source, " ".join(advantages(m)),
                 "single player only" if m.category == "singleplayer" else ""]).lower() for t in terms)]
        counts = {"all": len(mods)}
        for m in mods:
            counts[m.category] = counts.get(m.category, 0) + 1
        self.cats.set_counts(counts)
        cat = self.cats.current()
        if cat != "all" and self.show_cats:
            mods = [m for m in mods if m.category == cat]
        key = self.sort.currentData()
        if key == "stars":
            mods.sort(key=lambda m: (-m.stars, -m.downloads, m.name.lower()))
        elif key == "newest":
            mods.sort(key=lambda m: m.created_at or m.updated_at, reverse=True)
        elif key == "updated":
            mods.sort(key=lambda m: m.updated_at, reverse=True)
        elif key == "downloads":
            mods.sort(key=lambda m: (-m.downloads, -m.stars))
        else:
            mods.sort(key=lambda m: m.name.lower())
        mods = self.post_sort(mods)
        self.grid.set_mods(mods)
        self.empty.setVisible(not mods)
        self.empty.setText(self.empty_text if not q else "// NO MATCHES FOR THAT SEARCH")

    # ---------------------------------------------------------------- live Workshop paging
    def _remote_refresh(self, q: dict):
        self._hide_tags = self._sync_filters()
        key = (repr(sorted(q.items())) + repr(bool(self.fav_only and self.fav_only.isChecked()))
               + repr(sorted(self._hide_tags)) + repr(self.ctx.unsafe))
        if key == self._remote_key:
            self.grid.viewport().update()
            return
        self._remote_key = key
        self._remote_page = self._remote_total = 0
        self._remote_ids = set()
        self.hidden = self.held = 0
        self.grid.set_mods([])
        self.empty.setText("// QUERYING THE STEAM WORKSHOP ...")
        self.empty.show()
        self._remote_fetch()

    def _remote_fetch(self):
        if self._remote_loading or self._remote_key is None:
            return
        self._remote_loading = True
        key, q, page = self._remote_key, self.remote_query() or {}, self._remote_page + 1
        gh = self.ctx.gh

        def done(res):
            self._remote_loading = False
            if key != self._remote_key:  # the query changed while this page was loading
                if self._remote_key and self._remote_page == 0:
                    self._remote_fetch()
                return
            mods, total = res
            self._remote_page, self._remote_total = page, total
            new = [self.ctx.apply_override(m) for m in mods if m.id not in self._remote_ids]
            self._remote_ids |= {m.id for m in new}
            self.hidden += sum(1 for m in new if self.ctx.is_blocked(m))
            self.held += sum(1 for m in new if self.safe_hidden(m))
            new = [m for m in new if self.keep(m)]
            self.grid.append_mods(new)
            self.empty.setVisible(not self._remote_ids)
            self.empty.setText("// NO WORKSHOP ITEMS MATCH")
            self.on_remote_loaded(total)
            QTimer.singleShot(50, lambda: self._maybe_more(self.grid.verticalScrollBar().value()))

        def fail(err):
            self._remote_loading = False
            if key == self._remote_key:
                self.empty.setText(f"// WORKSHOP UNAVAILABLE — {err}")
                self.empty.show()

        self.ctx.run(lambda: S.workshop_query(gh, page, **q), on_done=done, on_fail=fail)

    def _maybe_more(self, value: int):
        sb = self.grid.verticalScrollBar()
        if (self._remote_key and not self._remote_loading and self._remote_page * 30 < self._remote_total
                and value >= sb.maximum() - 700):
            self._remote_fetch()

    def on_remote_loaded(self, total: int):
        pass


class BrowsePage(GridPage):
    hide_blocked = True
    safe_filter = True

    def __init__(self, ctx):
        super().__init__(ctx, "MOD ARCHIVE", "// SCANNING GITHUB, NEXUS MODS AND THE STEAM WORKSHOP ...")
        self.src = QComboBox()
        for key, text in SOURCES:
            self.src.addItem(text, key)
        self.src.setFixedWidth(220)
        self.src.setToolTip("STEAM WORKSHOP searches the whole Workshop live; liveries have their own tab.")
        self.src.currentIndexChanged.connect(lambda _: self.refresh())
        self.search_row.insertWidget(1, self.src)
        self.rescan = button("⟳  RESCAN", tip="Search GitHub, Nexus Mods and the Workshop again, ignoring the cache")
        self.rescan.clicked.connect(lambda: ctx.rescan(force=True))
        self.actions.addWidget(self.rescan)

    def source(self):
        src = self.src.currentData()
        return [m for m in self.ctx.mods if src == "all" or m.source == src]

    def remote_query(self):
        if self.src.currentData() != "workshop":
            return None
        return {"search": self.search.text().strip(), "excluded": (S.LIVERY_TAG,),
                "sort": S.WORKSHOP_SORTS[self.sort.currentData()]}

    def on_remote_loaded(self, total):
        self.subtitle.setText(f"{total:,} Workshop items (missions and more)  ·  live from steamcommunity.com"
                              f"  ·  liveries live in the LIVERIES tab{self.hidden_note()}")

    def refresh(self):
        super().refresh()
        if self.remote_query() is not None:
            return
        n = {k: 0 for k, _ in SOURCES}
        for m in self.ctx.mods:
            n[m.source] = n.get(m.source, 0) + 1
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.ctx.scanned_at)) if self.ctx.scanned_at else "never"
        self.subtitle.setText(f"{len(self.ctx.mods)} mods indexed  ·  {n['github']} GitHub · {n['nexus']} Nexus · "
                              f"{n['workshop']} top Workshop  ·  "
                              f"{'⚠ UNSAFE BROWSING — nothing hidden' if self.ctx.unsafe else 'safe browsing'}"
                              f"  ·  last scan {when}"
                              f"{self.hidden_note()}")


class LiveriesPage(GridPage):
    """Workshop liveries grouped by the aircraft they paint."""

    show_cats = False
    hide_blocked = True
    safe_filter = True
    MODES = [("browse", "BROWSE WORKSHOP"), ("installed", "INSTALLED"), ("favorites", "FAVORITES")]

    def __init__(self, ctx):
        super().__init__(ctx, "LIVERIES", "// NO LIVERIES HERE YET")
        self.mode = "browse"
        group = QButtonGroup(self)
        self.mode_btns = {}
        row = hbox(spacing=6)
        for key, text in self.MODES:
            b = QPushButton(text, objectName="chip", checkable=True, cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            group.addButton(b)
            self.mode_btns[key] = b
            row.addWidget(b)
        row.addStretch(1)
        self.mode_btns["browse"].setChecked(True)
        self.extra.addLayout(row)
        self.planes = QListWidget(objectName="planes")
        self.planes.setFixedWidth(240)
        self.planes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.planes.currentRowChanged.connect(lambda _: not self._filling and self.refresh())
        self._filling = False
        self._plane_rows: tuple = ()
        self.body.insertWidget(0, self.planes)
        folder = button("WORKSHOP FOLDER", tip="Where Steam keeps downloaded Workshop items")
        folder.clicked.connect(lambda: open_path(next(iter(S.workshop_content_dirs()), None)))
        again = button("⟳  REFRESH", tip="Re-read your Workshop subscriptions from disk")
        again.clicked.connect(ctx.refresh_workshop)
        self.actions.addWidget(folder)
        self.actions.addWidget(again)

    def set_mode(self, mode: str):
        self.mode = mode
        self.mode_btns[mode].setChecked(True)
        self.empty_text = {"browse": "// NO LIVERIES FOUND",
                           "installed": "// NO LIVERIES SUBSCRIBED — BROWSE THE WORKSHOP AND HIT SUBSCRIBE",
                           "favorites": "// NO FAVORITE LIVERIES YET — HIT ♡ ON ANY LIVERY"}[mode]
        self.refresh()

    def keep(self, m: Mod) -> bool:
        return super().keep(m) if self.mode == "browse" else True  # never hide what you already have

    def plane(self) -> str:
        item = self.planes.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def local_liveries(self) -> list[Mod]:
        if self.mode == "installed":
            return self.ctx.workshop_mods("livery")
        out = []
        for mid, rec in self.ctx.library.favorites.items():
            if rec["mod"].get("kind") == "livery":
                out.append(Mod.from_dict(rec["mod"]))
        return out

    def source(self):
        mods = self.local_liveries()
        plane = self.plane()
        return [m for m in mods if m.aircraft == plane] if plane else mods

    def post_sort(self, mods):
        if not self.plane():
            mods.sort(key=lambda m: (m.aircraft or "~").lower())  # stable: keeps the chosen order per plane
        return mods

    def remote_query(self):
        if self.mode != "browse":
            return None
        req = (S.LIVERY_TAG, self.plane()) if self.plane() else (S.LIVERY_TAG,)
        return {"search": self.search.text().strip(), "required": req,
                "sort": S.WORKSHOP_SORTS[self.sort.currentData()]}

    def _fill_planes(self):
        mine = self.ctx.workshop_mods("livery") + self.local_liveries()
        if self.mode == "browse":
            extra = sorted({m.aircraft for m in mine if m.aircraft} - set(S.WORKSHOP_AIRCRAFT), key=str.lower)
            rows = [("", "ALL AIRCRAFT")] + [(a, a) for a in S.WORKSHOP_AIRCRAFT + extra]
        else:
            mods = self.local_liveries()
            counts: dict[str, int] = {}
            for m in mods:
                counts[m.aircraft or "Unknown"] = counts.get(m.aircraft or "Unknown", 0) + 1
            rows = [("", f"ALL AIRCRAFT   {len(mods)}")] + [(a, f"{a}   {n}") for a, n in
                                                         sorted(counts.items(), key=lambda kv: kv[0].lower())]
        if tuple(rows) == self._plane_rows:
            return
        current = self.plane()
        self._filling = True
        self.planes.clear()
        for key, text in rows:
            it = QListWidgetItem(text.upper())
            it.setData(Qt.UserRole, key)
            self.planes.addItem(it)
        keys = [k for k, _ in rows]
        self.planes.setCurrentRow(keys.index(current) if current in keys else 0)
        self._plane_rows = tuple(rows)
        self._filling = False

    def on_remote_loaded(self, total):
        plane = self.plane() or "every aircraft"
        self.subtitle.setText(f"{total:,} Workshop liveries for {plane}  ·  subscribe in Steam, "
                              f"NOVA picks them up automatically{self.hidden_note()}")

    def refresh(self):
        self._fill_planes()
        super().refresh()
        if self.mode != "browse":
            inst = self.ctx.workshop_mods("livery")
            planes = len({m.aircraft for m in inst})
            favs = sum(1 for r in self.ctx.library.favorites.values() if r["mod"].get("kind") == "livery")
            self.subtitle.setText(f"{len(inst)} liveries subscribed across {planes} aircraft  ·  {favs} favorites"
                                  f"  ·  sorted by plane")


class FavoritesPage(GridPage):
    safe_filter = True

    def __init__(self, ctx):
        super().__init__(ctx, "FAVORITES", "// NO FAVORITES YET — HIT ♡ ON ANY MOD CARD")

    def source(self):
        out = []
        for mid, rec in self.ctx.library.favorites.items():
            out.append(self.ctx.mods_by_id.get(mid) or self.ctx.apply_override(Mod.from_dict(rec["mod"])))
        return out

    def refresh(self):
        super().refresh()
        favs = self.source()
        inst = sum(self.ctx.library.is_installed(m.id) for m in favs)
        self.subtitle.setText(f"{len(favs)} saved  ·  {inst} installed  ·  {len(favs) - inst} not downloaded yet")


class LibraryPage(GridPage):
    def __init__(self, ctx):
        super().__init__(ctx, "MY HANGAR", "// NOTHING INSTALLED YET — TRY  SCAN PLUGINS FOLDER")
        scan = button("SCAN PLUGINS FOLDER", tip="Find mods you installed by hand and track them here")
        scan.clicked.connect(lambda: ctx.scan_plugins(report=True))
        b1 = button("PLUGINS FOLDER", tip="Open BepInEx/plugins")
        b1.clicked.connect(lambda: open_path(ctx.settings.plugins_dir))
        b2 = button("MISSIONS FOLDER", tip="Open the game's user mission folder")
        b2.clicked.connect(lambda: open_path(ctx.settings.missions_dir))
        self.check = button("CHECK UPDATES", "primary")
        self.check.clicked.connect(ctx.check_updates)
        exp = button("⤴  EXPORT PACK", tip="Copy a link a friend can use to install the same mods")
        exp.clicked.connect(ctx.export_pack)
        imp = button("⤵  IMPORT PACK", tip="Install the mods from a friend's pack link")
        imp.clicked.connect(lambda: ctx.import_pack())
        for b in (exp, imp, scan, b1, b2, self.check):
            self.actions.addWidget(b)
        self.untracked = label("", "mono", wrap=True)
        self.untracked.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.extra.addWidget(self.untracked)

    def source(self):
        out = []
        for mid, rec in self.ctx.library.installed.items():
            out.append(self.ctx.mods_by_id.get(mid) or self.ctx.apply_override(Mod.from_dict(rec["mod"])))
        return out + self.ctx.workshop_mods("mission")

    def refresh(self):
        super().refresh()
        lib = self.ctx.library
        updates = sum(1 for mid in lib.installed if self.ctx.update_available(mid))
        missions = len(self.ctx.workshop_mods("mission"))
        outdated = sum(1 for mid, rec in lib.installed.items()
                       if self.ctx.compat_installed(self.ctx.mods_by_id.get(mid) or Mod.from_dict(rec["mod"]),
                                                    rec)[0] == "outdated")
        reported = sum(1 for mid in lib.installed
                       if R.level(self.ctx.reports.get(mid)) in ("confirmed", "malicious", "suspect"))
        self.subtitle.setText(f"{len(lib.installed)} mods tracked  ·  {missions} Workshop missions  ·  "
                              f"{updates} update{'s' if updates != 1 else ''} available  ·  "
                              + (f"☣ {reported} reported malicious  ·  " if reported else "")
                              + (f"⚠ {outdated} may be outdated  ·  " if outdated else "") +
                              f"{_elide(str(self.ctx.settings.plugins_dir or 'game folder not set'))}")
        loose = lib.untracked_plugins()
        if loose:
            names = "   ".join(p.name for p in loose[:40])
            self.untracked.setText(f"NOT TRACKED YET (hit SCAN PLUGINS FOLDER): {names}")
            self.untracked.show()
        else:
            self.untracked.hide()


# ------------------------------------------------------------------ detail

_SOURCE_SITE = {"github": "GITHUB", "nexus": "NEXUS", "workshop": "WORKSHOP"}


def profile_url(mod: Mod, name: str) -> str:
    if mod.source == "github" and " " not in name.strip():
        return f"https://github.com/{name.strip()}"
    if mod.source == "nexus":
        return f"https://www.nexusmods.com/profile/{name.strip()}"
    if mod.source == "workshop" and mod.creator_id:
        return f"https://steamcommunity.com/profiles/{mod.creator_id}"
    return ""


class DetailPage(QWidget):
    back = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.mod: Mod | None = None
        self.details: dict | None = None
        self.packages: list = []
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay = vbox(self.scroll, margins=(0, 0, 0, 0))
        self.setLayout(lay)

    def show_mod(self, mod: Mod):
        self.mod = mod
        self.details = None
        self.packages = []
        self._build()
        self.ctx.run(S.details, self.ctx.gh, mod,
                     on_done=lambda d, m=mod: self._on_details(m, d),
                     on_fail=lambda e: self.readme.setMarkdown(f"*Could not load details:* {e}"))

    def rebuild(self):
        if self.mod:
            self._build()
            if self.details:
                self._fill(self.details)

    def selected_package(self):
        i = self.versions.currentIndex()
        return self.packages[i] if 0 <= i < len(self.packages) else None

    def _build(self):
        mod, ctx = self.mod, self.ctx
        lib = ctx.library
        src = mod.source
        page = QWidget()
        back = button("◂  BACK")
        back.clicked.connect(self.back.emit)

        self.gallery = Gallery(ctx)
        self.gallery.set_urls([mod.image] if mod.image else [])

        cat_col = T.CATEGORY_COLORS.get(mod.category, T.CYAN)
        cat = label(mod.aircraft.upper() if mod.aircraft else CATEGORY_LABEL.get(mod.category, ""), "badge")
        cat.setStyleSheet(f"color:{cat_col}; border-color:{cat_col};")
        badges = [cat]
        if src in T.SOURCE_COLORS:
            badges.append(self._badge(SOURCE_LABEL[src], T.SOURCE_COLORS[src]))
        if src == "github":
            if mod.registry:
                badges.append(self._badge("NOMNOM REGISTRY", T.CYAN))
            else:
                badges.append(self._badge("UNREVIEWED", T.YELLOW,
                                          "Not in any registry. Read the source before running DLL mods."))
        if "Mod Required" in mod.tags:
            badges.append(self._badge("MOD REQUIRED", T.YELLOW, "Needs a mod to work. Check the description."))
        if mod.ai_assisted:
            badges.append(self._badge("AI-ASSISTED", T.MAGENTA))
        if mod.archived:
            badges.append(self._badge("ARCHIVED", T.YELLOW))
        if mod.license:
            badges.append(self._badge(mod.license, T.DIM))
        report = ctx.report_of(mod)
        lvl = R.level(report)
        held = R.hidden_reason(report)
        if held and lvl not in ("confirmed", "malicious"):
            badges.insert(0, self._badge(f"☣ {held}", T.RED, R.summary(report)))
        for kind, word in (("advantage", "UNFAIR ADVANTAGE"), ("assets", "STOLEN ASSETS"), ("eula", "BREAKS EULA"),
                           ("ai", "UNDECLARED AI")):
            n = (report or {}).get(kind, 0)
            if n and not R.confirmed(report, kind):
                badges.append(self._badge(f"⚑ {word} ×{n}", T.YELLOW, R.summary(report)))
        edge = advantages(mod)
        if mod.category == "singleplayer" or edge or R.confirmed(report, "advantage"):
            what = " · ".join(edge) or "UNFAIR ADVANTAGE"
            if mod.category == "singleplayer":
                badges.remove(cat)  # this badge names the category and says why
            badges.insert(0 if mod.category == "singleplayer" else 1,
                          self._badge(f"SINGLE PLAYER ONLY: {what}", T.CATEGORY_COLORS["singleplayer"],
                                      "Gives an advantage over other players. Use it only in single player, or "
                                      "on a server whose host runs it and has enabled it."))
        if no_source(mod):
            badges.append(self._badge("NO SOURCE LINK", T.YELLOW,
                                      "No link to source code. If this mod contains DLLs, the community mod rules "
                                      "require them to be open-source or source-available."))
        if lvl == "confirmed":
            badges.insert(0, self._badge("☣ CONFIRMED MALICIOUS", T.RED, R.summary(report)))
        elif lvl == "malicious":
            badges.insert(0, self._badge(f"☣ REPORTED MALICIOUS ×{report['malicious']}", T.RED, R.summary(report)))
        elif lvl == "suspect":
            badges.insert(0, self._badge(f"⚠ REPORTED ×{report['malicious']} (UNVERIFIED)", T.YELLOW,
                                         R.summary(report)))
        if report and report.get("bug"):
            badges.append(self._badge(f"🐞 {report['bug']} KNOWN BUG{'S' if report['bug'] != 1 else ''}", T.YELLOW,
                                      "Open bug reports from players — see PLAYER REPORTS below."))
        installed = lib.installed.get(mod.id)
        status, why = ctx.compat_installed(mod, installed)
        if status == "outdated":
            badges.append(self._badge("⚠ MAY BE OUTDATED", T.YELLOW, why))
        elif status == "ok":
            badges.append(self._badge(f"UPDATED FOR GAME {G.minor_label(ctx.game_info)}", T.GREEN, why))
        if src == "workshop" and lib.is_installed(mod.id):
            badges.append(self._badge("SUBSCRIBED", T.GREEN))
        elif installed:
            badges.append(self._badge(f"INSTALLED {installed.get('version', '')}".strip(), T.GREEN))
            if installed.get("adopted"):
                badges.append(self._badge("FOUND IN PLUGINS", T.DIM, "NOVA found this in your plugins folder."))

        title = label(mod.name, "title", wrap=True)
        glow(title, T.CYAN, 30, 90)
        where = {"github": f"/ {mod.repo}", "nexus": "on Nexus Mods", "workshop": "on the Steam Workshop",
                 "local": "· installed by hand"}.get(src, "")
        link = profile_url(mod, mod.owner)
        who = (f'<a style="color:{T.CYAN}; text-decoration:none" href="{link}">@{mod.owner}</a>' if link
               else f'<span style="color:{T.CYAN}">{mod.owner}</span>')
        star = f'<span style="color:{T.YELLOW}">★ </span>' if ctx.creator_state(mod) == "fav" else ""
        author = label(f'{star}{who} <span style="color:{T.DIM}">{where}</span>', "link")
        author.setOpenExternalLinks(True)
        author_row = hbox(author, spacing=8)
        if creator_key(mod):
            state = ctx.creator_state(mod)
            fc = button("★  FAVORITE CREATOR" if state == "fav" else "☆  FAVORITE CREATOR", "chip",
                        f"Mark every mod by {mod.owner} and filter for them with FAVORITE CREATORS")
            fc.setCheckable(True)
            fc.setChecked(state == "fav")
            fc.clicked.connect(lambda: ctx.toggle_fav_creator(mod))
            bc = button("⊘  UNBLOCK CREATOR" if state == "blocked" else "⊘  BLOCK CREATOR", "chip",
                        f"Hide every mod by {mod.owner}")
            bc.clicked.connect(lambda: ctx.toggle_block_creator(mod))
            author_row.addWidget(fc)
            author_row.addWidget(bc)
        author_row.addStretch(1)
        desc = label(mod.description or "No description provided by the author.", "", wrap=True)
        desc.setStyleSheet(f"font-size:15px; color:{T.TEXT};")
        if src == "nexus":
            bits = [f"♥ {mod.stars:,} endorsements", f"⬇ {mod.downloads:,} downloads"]
            if mod.version:
                bits.append(f"v{mod.version.lstrip('vV')}")
        elif src == "workshop":
            bits = [f"★ {mod.stars:,} favorites", f"⬇ {mod.downloads:,} subscribers"]
        elif src == "local":
            bits = []
        else:
            bits = [f"★ {mod.stars} stars"] + ([f"⬇ {mod.downloads:,} downloads"] if mod.downloads else [])
        if mod.updated_at:
            bits.append(f"updated {mod.updated_at[:10]}")
        stats = label("   ".join(bits), "mono")
        stats.setStyleSheet(f"color:{T.YELLOW};")
        self.held_warn = label(f"☣ {held} — safe browsing hides this mod and won't install it. "
                               "Unsafe browsing (Settings → Safety) overrides that." if held else "", "mono", wrap=True)
        self.held_warn.setStyleSheet(f"color:{T.RED}; font-size:13px;")
        self.held_warn.setVisible(bool(held))
        self.compat_warn = label(f"⚠ {why}" if status == "outdated" else "", "mono", wrap=True)
        self.compat_warn.setStyleSheet(f"color:{T.YELLOW}; font-size:13px;")
        self.compat_warn.setVisible(status == "outdated")

        # actions
        self.install_btn = button("INSTALL", "primary")
        self.install_btn.setMinimumWidth(170)
        glow(self.install_btn, T.CYAN, 28, 140)
        acts = [self.install_btn]
        self.versions = QComboBox()
        self.versions.setMinimumWidth(380)
        self.versions.setToolTip("Pick which version to install")
        self.versions.currentIndexChanged.connect(lambda _: self._show_pkg())
        self.version_row = QWidget()
        self.version_row.setLayout(hbox(label("VERSION", "specKey"), self.versions, None, spacing=10))
        self.version_row.hide()
        if src in ("github", "nexus"):
            self.install_btn.clicked.connect(lambda: ctx.install(mod, self.details, self.selected_package()))
            if src == "nexus":
                ff = button("INSTALL FROM FILE…", tip="Already downloaded it? Pick the archive.")
                ff.clicked.connect(lambda: ctx.install_from_file(mod, self.selected_package()))
                acts.append(ff)
        elif src == "workshop":
            subbed = lib.is_installed(mod.id)
            self.install_btn.setText("MANAGE IN STEAM" if subbed else "SUBSCRIBE IN STEAM")
            self.install_btn.setToolTip("Opens this item in the Steam client. Steam downloads it once you "
                                        "subscribe; NOVA notices automatically.")
            self.install_btn.clicked.connect(lambda: ctx.open_in_steam(mod))
        else:
            self.install_btn.hide()
        if installed and src != "workshop":
            un = button("UNINSTALL", "danger")
            un.clicked.connect(lambda: ctx.uninstall(mod))
            acts.append(un)
            if installed.get("files"):
                first = Path(installed["files"][0])
                of = button("SHOW FILES")
                of.clicked.connect(lambda: open_path(first.parent))
                acts.append(of)
        if src != "local":
            fav = button("♥  FAVORITED" if lib.is_favorite(mod.id) else "♡  FAVORITE", "fav")
            fav.setCheckable(True)
            fav.setChecked(lib.is_favorite(mod.id))
            fav.clicked.connect(lambda: ctx.toggle_favorite(mod))
            site = button(f"OPEN ON {_SOURCE_SITE.get(src, 'WEB')}  ↗")
            site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(mod.html_url)))
            share = button("⤴  SHARE", tip="Copy a link to this mod to send to a friend")
            share.clicked.connect(lambda: ctx.share_mod(mod))
            acts += [fav, share, site]
        if mod.homepage:
            hp = button("HOMEPAGE  ↗")
            hp.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(mod.homepage)))
            acts.append(hp)
        cat_keys = [k for k, _ in CATEGORIES[1:]]
        if mod.category in cat_keys:
            recat = QComboBox()
            for key, text in CATEGORIES[1:]:
                recat.addItem(f"FILE UNDER: {text}", key)
            recat.setCurrentIndex(cat_keys.index(mod.category))
            recat.setToolTip("Wrong category? Move this mod. Your choice is remembered.")
            recat.currentIndexChanged.connect(lambda _: ctx.recategorize(mod, recat.currentData()))
            acts += [None, recat]
        else:
            acts.append(None)

        self.pkg_info = label({"workshop": "// Steam handles Workshop downloads — subscribe and it shows up in "
                                           "NOVA within seconds.",
                               "local": "// Not matched to any mod NOVA knows. You can still remove it here."}
                              .get(src, "// resolving versions ..."), "mono", wrap=True)

        # credits
        credit_links = []
        for a in mod.authors:
            url = profile_url(mod, a)
            credit_links.append(f'<a style="color:{T.CYAN}; text-decoration:none" href="{url}">{a}</a>'
                                if url else a)
        credits = label(" · ".join(credit_links) or mod.owner, "", wrap=True)
        credits.setOpenExternalLinks(True)
        credits.setStyleSheet("font-size:14px;")
        rows = [label("CREDITS", "h2"), credits]
        if mod.html_url:
            source = label(f'<a style="color:{T.MAGENTA}" href="{mod.html_url}">{mod.html_url}</a>', "link",
                           wrap=True)
            source.setOpenExternalLinks(True)
            rows += [label("ORIGINAL SOURCE", "h2"), source]
        rows.append(label({"github": "All rights remain with the author(s). NOVA only links to and downloads "
                                     "from their GitHub.",
                           "nexus": "All rights remain with the author(s). Files come straight from Nexus Mods; "
                                    "endorse the mod there if you like it.",
                           "workshop": "All rights remain with the author(s). Downloads go through your Steam "
                                       "subscription.",
                           }.get(src, "Installed manually."), "sub", wrap=True))
        credit_panel = QFrame(objectName="panel")
        credit_panel.setLayout(vbox(*rows, margins=(18, 16, 18, 16), spacing=8))
        report_panel = self._report_panel(mod, report) if src != "local" else None

        self.specs_panel = QFrame(objectName="panel")
        self.specs_grid = QGridLayout()
        self.specs_grid.setSpacing(8)
        self.specs_panel.setLayout(vbox(label("SPECIFICATIONS", "h2"), self.specs_grid,
                                        margins=(18, 16, 18, 16), spacing=12))
        self.specs_panel.hide()

        self.readme = QTextBrowser()
        self.readme.setOpenExternalLinks(True)
        self.readme.setMarkdown("*Loading ...*")
        self.readme.document().setDefaultStyleSheet(
            f"a {{ color: {T.CYAN}; }} code {{ color: {T.YELLOW}; }} h1, h2, h3 {{ color: {T.TEXT}; }}")
        self.readme.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.readme.document().contentsChanged.connect(self._fit_readme)
        readme_panel = QFrame(objectName="panel")
        readme_panel.setLayout(vbox(label("README" if src == "github" else "DESCRIPTION", "h2"), self.readme,
                                    margins=(18, 16, 18, 16)))

        badge_box = QWidget()
        badge_flow = FlowLayout(badge_box, spacing=6)  # many badges wrap instead of widening the page
        for b in badges:
            badge_flow.addWidget(b)
        head = vbox(badge_box, title, author_row, desc, stats, self.held_warn, self.compat_warn, 6,
                    hbox(*acts, spacing=8), self.version_row, self.pkg_info, spacing=8)
        right = vbox(*([report_panel] if report_panel else []), credit_panel, self.specs_panel, None, spacing=14)
        body = hbox(vbox(readme_panel, None), right, spacing=14)
        body.setStretch(0, 3)
        body.setStretch(1, 2)
        page.setLayout(vbox(hbox(back, None), self.gallery, head, hline(), body,
                            margins=(28, 20, 28, 28), spacing=16))
        self.scroll.setWidget(page)
        self.scroll.verticalScrollBar().setValue(0)

    def _report_panel(self, mod: Mod, report: dict | None) -> QFrame:
        ctx = self.ctx
        rows = [label("PLAYER REPORTS", "h2")]
        if report:
            lvl = R.level(report)
            col = T.RED if lvl in ("confirmed", "malicious") else T.YELLOW
            head = label(R.summary(report).upper(), "mono", wrap=True)
            head.setStyleSheet(f"color:{col};")
            rows.append(head)
            items = []
            for it in report.get("items", [])[:8]:
                kind = {"malicious": "☣", "bug": "🐞"}.get(it.get("kind"), "⚑")
                tag = " · CONFIRMED" if it.get("confirmed") else ""
                ver = f" · v{html.escape(it['version'].lstrip('vV'))}" if it.get("version") else ""
                url = html.escape(it.get("url", ""), quote=True)
                items.append(f'{kind} <a style="color:{T.CYAN}; text-decoration:none" href="{url}">'
                             f'{html.escape(it.get("title", ""))}</a>'
                             f'<span style="color:{T.DIM}"> — {html.escape(it.get("at", "")[:10])}{ver}{tag}</span>')
            if items:
                lst = label("<br>".join(items), "", wrap=True)
                lst.setOpenExternalLinks(True)
                lst.setTextFormat(Qt.RichText)
                rows.append(lst)
            rows.append(label("Reports come from players and are public on GitHub. Unconfirmed ones may be wrong — "
                              "read them before you decide.", "sub", wrap=True))
        else:
            rows.append(label("No player has reported a problem with this mod.", "sub", wrap=True))
        rep = button("⚑  REPORT A PROBLEM", "danger", "Report a malicious, broken, cheating, stolen or EULA-breaking mod to every NOVA user")
        rep.clicked.connect(lambda: ctx.report_mod(mod, self._picked_version()))
        all_ = button("ALL REPORTS  ↗")
        all_.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(f"{R.ISSUES_URL}?q=" + QUrl.toPercentEncoding(f'is:issue "{mod.id}"').data().decode())))
        rows.append(hbox(rep, all_, None))
        panel = QFrame(objectName="panel")
        if report and R.level(report) in ("confirmed", "malicious"):
            panel.setStyleSheet(f"QFrame#panel {{ border-color: {T.RED}; }}")
        panel.setLayout(vbox(*rows, margins=(18, 16, 18, 16), spacing=8))
        return panel

    def _picked_version(self) -> str:
        pkg = self.selected_package() if self.packages else None
        return (pkg.version if pkg and not pkg.from_source else "") or ""

    def _badge(self, text, color, tip=""):
        b = label(text, "badge")
        b.setStyleSheet(f"color:{color}; border-color:{color};")
        if tip:
            b.setToolTip(tip)
        return b

    def _fit_readme(self):
        doc = self.readme.document()
        doc.setTextWidth(self.readme.viewport().width())
        self.readme.setFixedHeight(int(doc.size().height()) + 24)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "readme"):
            QTimer.singleShot(0, self._fit_readme)

    def _on_details(self, mod: Mod, d: dict):
        if mod is not self.mod:
            return  # user navigated away
        self.details = d
        self._fill(d)

    def _fill(self, d: dict):
        mod = self.mod
        self.gallery.set_urls(d["images"])
        if "readme_html" in d:
            self.readme.setHtml(d["readme_html"] or "<i>No description.</i>")
        else:
            self.readme.setMarkdown(d["readme"] or "*This repository has no README.*")
        self._fit_readme()
        # specs
        while self.specs_grid.count():
            w = self.specs_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (k, v) in enumerate(d["specs"]):
            tile = QFrame(objectName="specTile")
            tile.setLayout(vbox(label(k.upper(), "specKey"), label(v, "specVal", wrap=True),
                                margins=(12, 8, 12, 8), spacing=2))
            self.specs_grid.addWidget(tile, i // 2, i % 2)
        self.specs_panel.setVisible(bool(d["specs"]))
        # versions
        if mod.source == "github":
            self.packages = release_packages(mod, d["releases"]) + [source_package(mod)]
            default = pick_package(mod, d["releases"])
        elif mod.source == "nexus":
            self.packages = nexus_packages(d.get("files", []))
            default = self.packages[0] if self.packages else None
        else:
            return
        self.versions.blockSignals(True)
        self.versions.clear()
        for pkg in self.packages:
            self.versions.addItem(pkg.label)
        rec = self.ctx.library.installed.get(mod.id)
        self.default_pkg = default
        idx = self.packages.index(default) if default in self.packages else 0
        self.versions.setCurrentIndex(idx)
        self.versions.blockSignals(False)
        self.version_row.setVisible(bool(self.packages))
        if not self.packages:
            self.install_btn.setEnabled(False)
            self.pkg_info.setText("NO DOWNLOADABLE FILES LISTED")
            self.pkg_info.setStyleSheet(f"color:{T.YELLOW};")
            return
        if mod.source == "github" and len(self.packages) == 1:
            msg = "NO RELEASE PUBLISHED — install will use a snapshot of the repository"
            if d.get("release_error"):
                msg = f"COULD NOT READ RELEASES ({d['release_error']}) — only the repository snapshot is listed"
            self.pkg_info.setStyleSheet(f"color:{T.YELLOW};")
            self.pkg_info.setText(msg)
            self._set_install_text(rec, self.packages[0])
            return
        self._show_pkg()

    def _set_install_text(self, rec, pkg):
        if not rec:
            self.install_btn.setText("INSTALL")
        elif (rec.get("version") or "").lstrip("vV") == (pkg.version or "").lstrip("vV") and rec.get("version"):
            self.install_btn.setText("REINSTALL")
        elif pkg == getattr(self, "default_pkg", None):
            self.install_btn.setText(f"UPDATE TO {pkg.version or 'LATEST'}".upper())
        else:
            self.install_btn.setText(f"SWITCH TO {pkg.version or 'THIS'}".upper())

    def _show_pkg(self):
        pkg = self.selected_package()
        if pkg is None:
            return
        rec = self.ctx.library.installed.get(self.mod.id)
        self._set_install_text(rec, pkg)
        req = ""
        if pkg.requires:
            req = f"   ·   requires: {', '.join(self.ctx.registry_name(r) for r in pkg.requires)}"
        size = f"   ·   {pkg.size / 1048576:.1f} MB" if pkg.size else ""
        how = ""
        if self.mod.source == "nexus":
            how = ("   ·   one-click if your Nexus key is Premium" if self.ctx.settings.nexus_key
                   else "   ·   downloads through nexusmods.com, then NOVA installs it")
        status, why = self.ctx.compat_pkg(self.mod, pkg)
        made = G.built_for(self.mod, pkg.version)
        game = f"   ·   made for game {made}" if made else ""
        self.pkg_info.setStyleSheet(f"color:{T.YELLOW};" if pkg.from_source or pkg.note == "pre-release"
                                    or status == "outdated" else "")
        self.pkg_info.setText(f"PACKAGE  {pkg.filename}{size}   ·   {pkg.note}"
                              f"{'   ·   sha256 verified' if pkg.sha256 else ''}{game}{req}{how}")
        self.compat_warn.setText(f"⚠ {why}" if status == "outdated" else "")  # follows the picked version
        self.compat_warn.setVisible(status == "outdated")


# ------------------------------------------------------------------ settings

class SettingsPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        s = ctx.settings
        self.game = QLineEdit(str(s.game_dir or ""), placeholderText="…/steamapps/common/Nuclear Option")
        browse = button("BROWSE")
        browse.clicked.connect(self._browse_game)
        detect = button("AUTO-DETECT")
        detect.clicked.connect(self._detect)
        self.missions = QLineEdit(s.data.get("missions_dir", ""), placeholderText=str(s.missions_dir or "auto"))
        self.token = QLineEdit(s.token, placeholderText="optional — raises GitHub limit from 60 to 5000 requests/hour")
        self.token.setEchoMode(QLineEdit.Password)
        self.nova_status = label("", "mono", wrap=True)
        nova_check = button("CHECK FOR UPDATES")
        nova_check.clicked.connect(lambda: ctx.check_nova_update())
        self.nova_update = button("UPDATE && RESTART", "primary")
        self.nova_update.clicked.connect(ctx.update_nova)
        self.nova_update.hide()
        self.auto_update = QCheckBox("Check for NOVA updates when NOVA starts")
        self.auto_update.setChecked(s.data.get("check_nova_updates", True))
        self.username = QLineEdit(s.username, placeholderText="shown on mod packs you export, e.g. \"Kim's pack\"")
        self.nexus = QLineEdit(s.nexus_key, placeholderText="optional — nexusmods.com → Settings → API Keys")
        self.nexus.setEchoMode(QLineEdit.Password)
        primary, accent = s.theme_colors
        self.primary = ColorEditor("PRIMARY", primary)
        self.accent = ColorEditor("ACCENT", accent)
        self._theme_timer = QTimer(self, singleShot=True, interval=120, timeout=self._apply_theme)
        self.primary.changed.connect(lambda _: self._theme_timer.start())
        self.accent.changed.connect(lambda _: self._theme_timer.start())
        reset = button("RESET COLORS")
        reset.clicked.connect(self._reset_theme)
        presets = [("NEON", DEFAULT_PRIMARY, DEFAULT_ACCENT), ("TOXIC", "#b6ff00", "#00ffa3"),
                   ("SUNSET", "#ff9e2c", "#ff2b6a"), ("ICE", "#7fdcff", "#a98bff"), ("BLOOD", "#ff3b3b", "#ffb000")]
        preset_btns = []
        for name, a, b in presets:
            pb = button(name, "chip", f"{a} / {b}")
            pb.setStyleSheet(f"QPushButton#chip {{ border-color: {a}; color: {a}; }}")
            pb.clicked.connect(lambda _=False, a=a, b=b: self._preset(a, b))
            preset_btns.append(pb)
        self.launch_lbl = label("", "mono", wrap=True)
        self.queries = QPlainTextEdit("\n".join(s.extra_queries))
        self.queries.setPlaceholderText('one GitHub search per line, e.g.  "nuclear option" livery')
        self.queries.setFixedHeight(90)
        self.registry = QCheckBox("Merge metadata from the NOMNOM registry (credits, download counts, "
                                  "verified hashes). Never used to hide anything.")
        self.registry.setChecked(s.use_registry)
        self.self_scan = QCheckBox("Search GitHub myself instead of downloading the shared NOVA mod list "
                                   "(slower, and uses up your GitHub request limit)")
        self.self_scan.setChecked(s.self_scan)
        self.dev_token = QLineEdit(s.developer_token, placeholderText="fine-grained token: Contents read/write on "
                                   "nova-catalog + Actions read/write on nova-mod-hub")
        self.dev_token.setEchoMode(QLineEdit.Password)
        publish_fixes = button("PUBLISH CATEGORY FIXES", tip="Send your FILE UNDER changes to everyone's mod list")
        publish_fixes.clicked.connect(ctx.publish_overrides)
        post_mods = button("POST MY MODS", "primary",
                           "Add your installed mods that the shared list is missing, so every pack code works")
        post_mods.clicked.connect(lambda: ctx.post_mods())
        self.warn = QCheckBox("Warn me before installing mods that no registry has reviewed")
        self.warn.setChecked(s.data.get("warn_unreviewed", True))
        self.bep = label("", "mono", wrap=True)
        self.bep_btn = button("SET UP MOD LOADER", "primary",
                              "Install or update BepInEx 5 and ConfigurationManager")
        self.bep_btn.clicked.connect(lambda: ctx.setup_loader())
        self.outdated_warn = QCheckBox("Warn me before installing mods made for an older game version")
        self.outdated_warn.setChecked(s.data.get("warn_outdated", True))
        self.unsafe = QCheckBox("Unsafe browsing — show and allow installing every mod, including ones that are "
                                "confirmed malicious, held for review, or confirmed to use stolen assets or break "
                                "the EULA")
        self.unsafe.setChecked(ctx.unsafe)
        self.unsafe.toggled.connect(self._unsafe_toggled)
        about = label(f"NOVA {APP_VERSION} is open-source under the MIT License: "
                      f'<a style="color:{T.CYAN}" href="https://github.com/UrFavOperator/nova-mod-hub">'
                      "github.com/UrFavOperator/nova-mod-hub</a>.<br><br>"
                      "NOVA downloads and installs, but does not include: "
                      f'<a style="color:{T.CYAN}" href="https://github.com/BepInEx/BepInEx">BepInEx</a> '
                      "(LGPL-2.1, by the BepInEx team) and "
                      f'<a style="color:{T.CYAN}" href="https://github.com/BepInEx/BepInEx.ConfigurationManager">'
                      "BepInEx.ConfigurationManager</a> (LGPL-3.0, by ManlyMarco). Every mod belongs to its "
                      "author(s) and comes straight from their GitHub, Nexus Mods or Steam Workshop page.<br><br>"
                      + html.escape(DISCLAIMER), "sub", wrap=True)
        about.setOpenExternalLinks(True)
        about.setTextFormat(Qt.RichText)
        self.about = about
        self.creators = QWidget()
        self.creators_lay = vbox(spacing=6)
        self.creators.setLayout(self.creators_lay)
        save = button("SAVE SETTINGS", "primary")
        save.clicked.connect(self._save)
        clear = button("CLEAR CACHE", "danger")
        clear.clicked.connect(ctx.clear_cache)
        data = button("OPEN NOVA DATA FOLDER")
        from ..config import data_dir
        data.clicked.connect(lambda: open_path(data_dir()))

        def section(title, *rows):
            f = QFrame(objectName="panel")
            f.setLayout(vbox(label(title, "h2"), *rows, margins=(20, 18, 20, 18), spacing=10))
            return f

        proton = ("" if IS_WINDOWS else
                  "LINUX / PROTON: BepInEx needs this Steam launch option for Nuclear Option →  "
                  'WINEDLLOVERRIDES="winhttp=n,b" %command%')
        proton_lbl = label(proton, "mono", wrap=True)
        proton_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        proton_lbl.setStyleSheet(f"color:{T.YELLOW};")
        proton_lbl.setVisible(bool(proton))

        inner = QWidget()
        inner.setLayout(vbox(
            label("SETTINGS", "h1"),
            section("NOVA", label(f"You're running NOVA {APP_VERSION}.", "sub"), self.nova_status,
                    hbox(nova_check, self.nova_update, None), self.auto_update),
            section("PROFILE", label("Username — added to mod packs you export", "sub"), self.username),
            section("GAME INSTALL", hbox(self.game, browse, detect),
                    label("Missions folder (leave blank to auto-detect)", "sub"), self.missions),
            section("MOD LOADER", self.bep, hbox(self.bep_btn, None), proton_lbl, self.launch_lbl),
            section("SAFETY", label("Safe browsing is on by default: it hides mods the NOVA maintainers confirmed "
                                    "as malicious, using stolen assets or breaking the Nuclear Option EULA, and mods "
                                    "held for review after 3 or more players reported them as malicious. Everything "
                                    "else is shown with tags you can hide from search with FILTERS.", "sub",
                                    wrap=True), self.unsafe),
            section("CREATORS", label("Favorite creators get a ★ on their mods and a FAVORITE CREATORS filter. "
                                      "Blocked creators' mods are hidden from the archive and liveries (mods of "
                                      "theirs you installed stay in MY HANGAR). Use the buttons on any mod page "
                                      "or right-click a mod card.", "sub", wrap=True), self.creators),
            section("APPEARANCE", label("The two main theme colors. Changes apply instantly and are saved.", "sub"),
                    hbox(self.primary, self.accent, spacing=14), hbox(*preset_btns, None, reset, spacing=6)),
            section("GITHUB", label("Personal access token (no scopes needed)", "sub"), self.token,
                    self.self_scan, label("Extra search queries (only used when searching GitHub yourself)", "sub"),
                    self.queries, self.registry, self.warn, self.outdated_warn),
            section("NEXUS MODS", label("Personal API key. With a Premium account NOVA installs Nexus files in one "
                                        "click; without one NOVA opens the file page, you press Manual Download, "
                                        "and NOVA installs it as soon as it lands in your Downloads folder.",
                                        "sub", wrap=True), self.nexus),
            *([section("DEVELOPER", label("Developer token — lets this NOVA post mods and category fixes to the "
                                          "shared mod list and publish PACK- codes. Needs Contents: read and write "
                                          "on nova-catalog, plus Actions: read and write on nova-mod-hub so posts "
                                          "show up in about 2 minutes instead of at the next 6-hourly update.",
                                          "sub", wrap=True),
                       self.dev_token, hbox(post_mods, publish_fixes, None))] if s.developer else []),
            section("ABOUT", self.about),
            hbox(save, clear, data, None),
            None, margins=(28, 24, 28, 28), spacing=16))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        self.setLayout(vbox(scroll))
        self.refresh()

    def _unsafe_toggled(self, on: bool):
        if not self.ctx.set_unsafe(on):
            self.unsafe.blockSignals(True)
            self.unsafe.setChecked(False)
            self.unsafe.blockSignals(False)

    def refresh_creators(self):
        lay = self.creators_lay
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
            elif item.layout():
                sub = item.layout()
                while sub.count():
                    sw = sub.takeAt(0).widget()
                    if sw:
                        sw.deleteLater()
        s = self.ctx.settings
        site = {"github": "GitHub", "nexus": "Nexus Mods", "workshop": "Steam Workshop"}
        for title, entries, fav in (("FAVORITES", s.fav_creators, True), ("BLOCKED", s.blocked_creators, False)):
            head = label(f"{title}  ·  {len(entries)}", "specKey")
            lay.addWidget(head)
            if not entries:
                lay.addWidget(label("none yet", "sub"))
            for key, name in sorted(entries.items(), key=lambda kv: kv[1].lower()):
                where = site.get(key.split(":", 1)[0], "")
                row = QWidget()
                rm = button("REMOVE" if fav else "UNBLOCK", "chip")
                rm.clicked.connect(lambda _=False, k=key, f=fav: self.ctx.unblock_key(k, f))
                row.setLayout(hbox(label(f"{'★' if fav else '⊘'}  {name}", "mono"),
                                   label(where, "sub"), None, rm, spacing=10))
                lay.addWidget(row)

    def show_update(self, text: str, available: bool, error: bool = False):
        self.nova_status.setText(text)
        self.nova_status.setStyleSheet(f"color:{T.RED if error else T.GREEN if available else T.DIM};")
        self.nova_update.setVisible(available)

    def _apply_theme(self):
        self.ctx.apply_theme(self.primary.color(), self.accent.color())

    def _preset(self, a: str, b: str):
        self.primary.set_color(a, emit=False)
        self.accent.set_color(b, emit=False)
        self._apply_theme()

    def _reset_theme(self):
        self._preset(DEFAULT_PRIMARY, DEFAULT_ACCENT)

    def refresh(self):
        s = self.ctx.settings
        if not IS_WINDOWS and s.bepinex_installed():
            opts = steam_launch_options()
            if opts is None:
                self.launch_lbl.setText("Couldn't read your Steam launch options.")
            elif "winhttp" in opts:
                self.launch_lbl.setText(f"✔ Steam launch options OK: {opts}")
                self.launch_lbl.setStyleSheet(f"color:{T.GREEN};")
            else:
                self.launch_lbl.setText(f"✖ Launch options don't load BepInEx yet: {opts or '(empty)'}")
                self.launch_lbl.setStyleSheet(f"color:{T.RED};")
        self.launch_lbl.setVisible(bool(self.launch_lbl.text()))
        if not s.game_dir:
            self.bep.setText("Game folder not set.")
        elif s.bepinex_installed():
            self.bep.setText(f"✔ BepInEx detected in {s.game_dir / 'BepInEx'}")
            self.bep_btn.setText("UPDATE / REPAIR MOD LOADER")
        else:
            self.bep.setText("✖ BepInEx is not installed. Code mods (DLLs) and Blueprinter aircraft need it.")
            self.bep_btn.setText("SET UP MOD LOADER")
        self.refresh_creators()
        self.unsafe.blockSignals(True)
        self.unsafe.setChecked(self.ctx.unsafe)
        self.unsafe.blockSignals(False)

    def _browse_game(self):
        d = QFileDialog.getExistingDirectory(self, "Select the Nuclear Option folder", self.game.text())
        if d:
            self.game.setText(d)

    def _detect(self):
        from ..config import detect_game_dir
        g = detect_game_dir()
        if g:
            self.game.setText(str(g))
        else:
            self.ctx.notify("Couldn't find Nuclear Option in any Steam library. Use BROWSE.", error=True)

    def _save(self):
        s = self.ctx.settings
        g = self.game.text().strip()
        if g and not (Path(g) / "NuclearOption.exe").exists():
            self.ctx.notify("That folder doesn't contain NuclearOption.exe.", error=True)
            return
        s.data["game_dir"] = g
        s.data["missions_dir"] = self.missions.text().strip()
        s.data["github_token"] = self.token.text().strip()
        s.data["nexus_api_key"] = self.nexus.text().strip()
        s.data["username"] = self.username.text().strip()
        s.data["check_nova_updates"] = self.auto_update.isChecked()
        s.data["self_scan"] = self.self_scan.isChecked()
        s.data["developer_token"] = self.dev_token.text().strip()
        s.data["extra_queries"] = [q.strip() for q in self.queries.toPlainText().splitlines() if q.strip()]
        s.data["use_registry"] = self.registry.isChecked()
        s.data["warn_unreviewed"] = self.warn.isChecked()
        s.data["warn_outdated"] = self.outdated_warn.isChecked()
        s.save()
        self.ctx.gh.token = s.token
        self.refresh()
        self.ctx.notify("Settings saved.")
        self.ctx.refresh_all()
