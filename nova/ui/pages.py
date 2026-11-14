"""Browse / Library / Favorites grids, the mod detail view and settings."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QTextBrowser,
                               QWidget)

from ..catalog import CATEGORIES, CATEGORY_LABEL, Mod, fetch_details
from ..installer import pick_package
from ..config import IS_WINDOWS
from . import theme as T
from .widgets import CategoryBar, Gallery, ModGrid, glow, hbox, hline, label, vbox

SORTS = [("stars", "MOST STARS"), ("updated", "RECENTLY UPDATED"), ("downloads", "MOST DOWNLOADS"),
         ("name", "NAME A-Z")]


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
    """Header + search/sort + category chips + card grid over some list of mods."""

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
        self.empty = label("", "sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        self.actions = hbox(spacing=8)
        self._debounce = QTimer(self, singleShot=True, interval=180, timeout=self.refresh)
        self.search.textChanged.connect(lambda _: self._debounce.start())
        self.sort.currentIndexChanged.connect(lambda _: self.refresh())
        self.cats.changed.connect(lambda _: self.refresh())
        self.extra = vbox()
        self.setLayout(vbox(
            hbox(vbox(self.title, self.subtitle, spacing=2), None, self.actions),
            hbox(self.search, self.sort),
            self.cats, self.extra, self.empty, self.grid,
            margins=(28, 24, 20, 8), spacing=14))

    def source(self) -> list[Mod]:
        raise NotImplementedError

    def refresh(self):
        mods = self.source()
        q = self.search.text().strip().lower()
        if q:
            terms = q.split()
            mods = [m for m in mods if all(t in " ".join(
                [m.name, m.owner, m.repo, m.description, " ".join(m.authors), " ".join(m.tags),
                 " ".join(m.topics), m.category]).lower() for t in terms)]
        counts = {"all": len(mods)}
        for m in mods:
            counts[m.category] = counts.get(m.category, 0) + 1
        self.cats.set_counts(counts)
        cat = self.cats.current()
        if cat != "all":
            mods = [m for m in mods if m.category == cat]
        key = self.sort.currentData()
        if key == "stars":
            mods.sort(key=lambda m: (-m.stars, -m.downloads, m.name.lower()))
        elif key == "updated":
            mods.sort(key=lambda m: m.updated_at, reverse=True)
        elif key == "downloads":
            mods.sort(key=lambda m: (-m.downloads, -m.stars))
        else:
            mods.sort(key=lambda m: m.name.lower())
        self.grid.set_mods(mods)
        self.empty.setVisible(not mods)
        self.empty.setText(self.empty_text if not q else "// NO MATCHES FOR THAT SEARCH")


class BrowsePage(GridPage):
    def __init__(self, ctx):
        super().__init__(ctx, "MOD ARCHIVE", "// SCANNING GITHUB FOR NUCLEAR OPTION MODS ...")
        self.rescan = button("⟳  RESCAN GITHUB", tip="Search GitHub again, ignoring the cache")
        self.rescan.clicked.connect(lambda: ctx.rescan(force=True))
        self.actions.addWidget(self.rescan)

    def source(self):
        return list(self.ctx.mods)

    def refresh(self):
        super().refresh()
        n = len(self.ctx.mods)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.ctx.scanned_at)) if self.ctx.scanned_at else "never"
        self.subtitle.setText(f"{n} mods indexed from GitHub  ·  every repo shown, nothing filtered by policy"
                              f"  ·  last scan {when}")


class FavoritesPage(GridPage):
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
        super().__init__(ctx, "MY HANGAR", "// NOTHING INSTALLED THROUGH NOVA YET")
        b1 = button("PLUGINS FOLDER", tip="Open BepInEx/plugins")
        b1.clicked.connect(lambda: open_path(ctx.settings.plugins_dir))
        b2 = button("MISSIONS FOLDER", tip="Open the game's user mission folder")
        b2.clicked.connect(lambda: open_path(ctx.settings.missions_dir))
        self.check = button("CHECK UPDATES", "primary")
        self.check.clicked.connect(ctx.check_updates)
        for b in (b1, b2, self.check):
            self.actions.addWidget(b)
        self.untracked = label("", "mono", wrap=True)
        self.untracked.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.extra.addWidget(self.untracked)

    def source(self):
        out = []
        for mid, rec in self.ctx.library.installed.items():
            out.append(self.ctx.mods_by_id.get(mid) or self.ctx.apply_override(Mod.from_dict(rec["mod"])))
        return out

    def refresh(self):
        super().refresh()
        lib = self.ctx.library
        updates = sum(1 for mid in lib.installed if self.ctx.update_available(mid))
        self.subtitle.setText(f"{len(lib.installed)} installed by NOVA  ·  "
                              f"{updates} update{'s' if updates != 1 else ''} available  ·  "
                              f"{_elide(str(self.ctx.settings.plugins_dir or 'game folder not set'))}")
        loose = lib.untracked_plugins()
        if loose:
            names = "   ".join(p.name for p in loose[:40])
            self.untracked.setText(f"ALSO IN PLUGINS FOLDER (installed manually): {names}")
            self.untracked.show()
        else:
            self.untracked.hide()


# ------------------------------------------------------------------ detail

class DetailPage(QWidget):
    back = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.mod: Mod | None = None
        self.details: dict | None = None
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay = vbox(self.scroll, margins=(0, 0, 0, 0))
        self.setLayout(lay)

    def show_mod(self, mod: Mod):
        self.mod = mod
        self.details = None
        self._build()
        self.ctx.run(fetch_details, self.ctx.gh, mod,
                     on_done=lambda d, m=mod: self._on_details(m, d),
                     on_fail=lambda e: self.readme.setMarkdown(f"*Could not load details:* {e}"))

    def rebuild(self):
        if self.mod:
            self._build()
            if self.details:
                self._fill(self.details)

    def _build(self):
        mod, ctx = self.mod, self.ctx
        lib = ctx.library
        page = QWidget()
        back = button("◂  BACK")
        back.clicked.connect(self.back.emit)

        self.gallery = Gallery(ctx)
        self.gallery.set_urls([mod.image] if mod.image else [])

        cat_col = T.CATEGORY_COLORS.get(mod.category, T.CYAN)
        cat = label(CATEGORY_LABEL.get(mod.category, ""), "badge")
        cat.setStyleSheet(f"color:{cat_col}; border-color:{cat_col};")
        badges = [cat]
        if mod.registry:
            badges.append(self._badge("NOMNOM REGISTRY", T.CYAN))
        else:
            badges.append(self._badge("UNREVIEWED", T.YELLOW,
                                      "Not in any registry. Read the source before running DLL mods."))
        if mod.ai_assisted:
            badges.append(self._badge("AI-ASSISTED", T.MAGENTA))
        if mod.archived:
            badges.append(self._badge("ARCHIVED", T.YELLOW))
        if mod.license:
            badges.append(self._badge(mod.license, T.DIM))
        installed = lib.installed.get(mod.id)
        if installed:
            badges.append(self._badge(f"INSTALLED {installed.get('version', '')}", T.GREEN))

        title = label(mod.name, "title", wrap=True)
        glow(title, T.CYAN, 30, 90)
        author = label(f'<a style="color:{T.CYAN}; text-decoration:none" href="https://github.com/{mod.owner}">'
                       f'@{mod.owner}</a> <span style="color:{T.DIM}">/ {mod.repo}</span>', "link")
        author.setOpenExternalLinks(True)
        desc = label(mod.description or "No description provided by the author.", "", wrap=True)
        desc.setStyleSheet(f"font-size:15px; color:{T.TEXT};")
        stats = label(f"★ {mod.stars} stars   " + (f"⬇ {mod.downloads:,} downloads   " if mod.downloads else "")
                      + (f"updated {mod.updated_at[:10]}" if mod.updated_at else ""), "mono")
        stats.setStyleSheet(f"color:{T.YELLOW};")

        # actions
        self.install_btn = button("INSTALL", "primary")
        self.install_btn.setMinimumWidth(170)
        glow(self.install_btn, T.CYAN, 28, 140)
        self.install_btn.clicked.connect(lambda: ctx.install(mod, self.details))
        acts = [self.install_btn]
        if installed:
            self.install_btn.setText("UPDATE" if ctx.update_available(mod.id) else "REINSTALL")
            un = button("UNINSTALL", "danger")
            un.clicked.connect(lambda: ctx.uninstall(mod))
            acts.append(un)
        fav = button("♥  FAVORITED" if lib.is_favorite(mod.id) else "♡  FAVORITE", "fav")
        fav.setCheckable(True)
        fav.setChecked(lib.is_favorite(mod.id))
        fav.clicked.connect(lambda: ctx.toggle_favorite(mod))
        gh_btn = button("OPEN ON GITHUB  ↗")
        gh_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(mod.html_url)))
        acts += [fav, gh_btn]
        if mod.homepage:
            hp = button("HOMEPAGE  ↗")
            hp.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(mod.homepage)))
            acts.append(hp)
        recat = QComboBox()
        for key, text in CATEGORIES[1:]:
            recat.addItem(f"FILE UNDER: {text}", key)
        recat.setCurrentIndex(max(0, [k for k, _ in CATEGORIES[1:]].index(mod.category)))
        recat.setToolTip("Wrong category? Move this mod. Your choice is remembered.")
        recat.currentIndexChanged.connect(lambda _: ctx.recategorize(mod, recat.currentData()))
        acts += [None, recat]

        self.pkg_info = label("// resolving release ...", "mono", wrap=True)

        # credits
        credit_links = []
        for a in mod.authors:
            if " " not in a.strip() and a.strip():
                credit_links.append(f'<a style="color:{T.CYAN}; text-decoration:none" '
                                    f'href="https://github.com/{a.strip()}">{a}</a>')
            else:
                credit_links.append(a)
        credits = label(" · ".join(credit_links) or mod.owner, "", wrap=True)
        credits.setOpenExternalLinks(True)
        credits.setStyleSheet("font-size:14px;")
        source = label(f'<a style="color:{T.MAGENTA}" href="{mod.html_url}">{mod.html_url}</a>', "link", wrap=True)
        source.setOpenExternalLinks(True)
        credit_panel = QFrame(objectName="panel")
        credit_panel.setLayout(vbox(label("CREDITS", "h2"), credits, label("ORIGINAL SOURCE", "h2"), source,
                                    label("All rights remain with the author(s). NOVA only links to and "
                                          "downloads from their GitHub.", "sub", wrap=True),
                                    margins=(18, 16, 18, 16), spacing=8))

        self.specs_panel = QFrame(objectName="panel")
        self.specs_grid = QGridLayout()
        self.specs_grid.setSpacing(8)
        self.specs_panel.setLayout(vbox(label("SPECIFICATIONS", "h2"), self.specs_grid,
                                        margins=(18, 16, 18, 16), spacing=12))
        self.specs_panel.hide()

        self.readme = QTextBrowser()
        self.readme.setOpenExternalLinks(True)
        self.readme.setMarkdown("*Loading README from GitHub ...*")
        self.readme.document().setDefaultStyleSheet(
            f"a {{ color: {T.CYAN}; }} code {{ color: {T.YELLOW}; }} h1, h2, h3 {{ color: {T.TEXT}; }}")
        self.readme.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.readme.document().contentsChanged.connect(self._fit_readme)
        readme_panel = QFrame(objectName="panel")
        readme_panel.setLayout(vbox(label("README", "h2"), self.readme, margins=(18, 16, 18, 16)))

        head = vbox(hbox(*badges, None, spacing=6), title, author, desc, stats, 6,
                    hbox(*acts, spacing=8), self.pkg_info, spacing=8)
        right = vbox(credit_panel, self.specs_panel, None, spacing=14)
        body = hbox(vbox(readme_panel, None), right, spacing=14)
        body.setStretch(0, 3)
        body.setStretch(1, 2)
        page.setLayout(vbox(hbox(back, None), self.gallery, head, hline(), body,
                            margins=(28, 20, 28, 28), spacing=16))
        self.scroll.setWidget(page)
        self.scroll.verticalScrollBar().setValue(0)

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
        # package
        pkg = pick_package(mod, d["releases"])
        if pkg:
            req = ""
            if pkg.requires:
                names = [self.ctx.registry_name(r) for r in pkg.requires]
                req = f"   ·   requires: {', '.join(names)}"
            self.pkg_info.setText(f"PACKAGE  {pkg.filename}   ·   {pkg.version or 'latest'}   ·   {pkg.note}"
                                  f"{'   ·   sha256 verified' if pkg.sha256 else ''}{req}")
        else:
            msg = "NO RELEASE PUBLISHED — install will use a snapshot of the repository"
            if d.get("release_error"):
                msg = f"COULD NOT READ RELEASES ({d['release_error']})"
            self.pkg_info.setText(msg)
            self.pkg_info.setStyleSheet(f"color:{T.YELLOW};")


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
        self.queries = QPlainTextEdit("\n".join(s.extra_queries))
        self.queries.setPlaceholderText('one GitHub search per line, e.g.  "nuclear option" livery')
        self.queries.setFixedHeight(90)
        self.registry = QCheckBox("Merge metadata from the NOMNOM registry (credits, download counts, "
                                  "verified hashes). Never used to hide anything.")
        self.registry.setChecked(s.use_registry)
        self.warn = QCheckBox("Warn me before installing mods that no registry has reviewed")
        self.warn.setChecked(s.data.get("warn_unreviewed", True))
        self.bep = label("", "mono", wrap=True)
        self.bep_btn = button("INSTALL BEPINEX 5", "primary")
        self.bep_btn.clicked.connect(ctx.install_bepinex)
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
            section("GAME INSTALL", hbox(self.game, browse, detect),
                    label("Missions folder (leave blank to auto-detect)", "sub"), self.missions),
            section("MOD LOADER", self.bep, hbox(self.bep_btn, None), proton_lbl),
            section("GITHUB", label("Personal access token (no scopes needed)", "sub"), self.token,
                    label("Extra search queries", "sub"), self.queries, self.registry, self.warn),
            hbox(save, clear, data, None),
            None, margins=(28, 24, 28, 28), spacing=16))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        self.setLayout(vbox(scroll))
        self.refresh()

    def refresh(self):
        s = self.ctx.settings
        if not s.game_dir:
            self.bep.setText("Game folder not set.")
        elif s.bepinex_installed():
            self.bep.setText(f"✔ BepInEx detected in {s.game_dir / 'BepInEx'}")
            self.bep_btn.setText("REINSTALL BEPINEX 5")
        else:
            self.bep.setText("✖ BepInEx is not installed. Code mods (DLLs) and Blueprinter aircraft need it.")
            self.bep_btn.setText("INSTALL BEPINEX 5")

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
        s.data["extra_queries"] = [q.strip() for q in self.queries.toPlainText().splitlines() if q.strip()]
        s.data["use_registry"] = self.registry.isChecked()
        s.data["warn_unreviewed"] = self.warn.isChecked()
        s.save()
        self.ctx.gh.token = s.token
        self.refresh()
        self.ctx.notify("Settings saved.")
        self.ctx.refresh_all()
