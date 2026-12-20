"""GAME tab: installed Nuclear Option version, Steam's latest build, the mod loader and mod compatibility."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QWidget

from ..catalog import Mod
from ..config import IS_WINDOWS, steam_launch_options
from ..game import LOADER_IDS, GameInfo, parse
from . import theme as T
from .pages import button, open_path
from .widgets import FlowLayout, hbox, label, vbox

LAUNCH_OPTION = 'WINEDLLOVERRIDES="winhttp=n,b" %command%'


def _date(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "unknown"


def _older(have: str, latest: str) -> bool:
    """True when `have` is an older version than `latest` (1.0 == 1.0.0.0)."""
    def norm(v):
        p = list(parse(v))
        while p and p[-1] == 0:
            p.pop()
        return tuple(p)
    return bool(have and latest and norm(have) < norm(latest))


class Tile(QFrame):
    def __init__(self, key: str):
        super().__init__(objectName="specTile")
        self.val = label("—", "specVal", wrap=True)
        self.val.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setLayout(vbox(label(key, "specKey"), self.val, margins=(12, 8, 12, 8), spacing=2))
        self.setMinimumWidth(190)

    def set(self, text: str, color: str = ""):
        self.val.setText(text)
        self.val.setStyleSheet(f"color:{color};" if color else "")


def section(title: str, *rows) -> QFrame:
    f = QFrame(objectName="panel")
    f.setLayout(vbox(label(title, "h2"), *rows, margins=(20, 18, 20, 18), spacing=10))
    return f


def tiles(*ts) -> QWidget:
    w = QWidget()
    flow = FlowLayout(w, spacing=10)
    for t in ts:
        flow.addWidget(t)
    return w


class GamePage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.loader: dict | None = None

        self.headline = label("", "title", wrap=True)
        self.summary = label("", "sub", wrap=True)
        self.t_version = Tile("GAME VERSION")
        self.t_build = Tile("STEAM BUILD")
        self.t_latest = Tile("LATEST ON STEAM")
        self.t_updated = Tile("LAST UPDATED")
        self.t_released = Tile("THIS VERSION CAME OUT")
        self.t_unity = Tile("UNITY ENGINE")
        refresh = button("↻  REFRESH", tip="Read the game folder and Steam again")
        refresh.clicked.connect(lambda: ctx.refresh_game_info(force=True))
        folder = button("GAME FOLDER")
        folder.clicked.connect(lambda: open_path(ctx.settings.game_dir))
        notes = button("PATCH NOTES  ↗")
        notes.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl("https://store.steampowered.com/news/app/2168680")))

        self.t_bep = Tile("BEPINEX")
        self.t_cm = Tile("CONFIGURATION MANAGER")
        self.t_run = Tile("LAST GAME RUN")
        self.loader_lbl = label("", "mono", wrap=True)
        self.setup_btn = button("SET UP MOD LOADER", "primary",
                                "Install or update BepInEx 5 and ConfigurationManager (press F1 in game for mod settings)")
        self.setup_btn.clicked.connect(lambda: ctx.setup_loader())
        log = button("BEPINEX LOG", tip="Open BepInEx/LogOutput.log from the last game run")
        log.clicked.connect(self._open_log)
        self.launch_lbl = label("", "mono", wrap=True)
        self.launch_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.copy_launch = button("COPY LAUNCH OPTION")
        self.copy_launch.clicked.connect(lambda: ctx._copy(LAUNCH_OPTION, "Launch option copied — paste it into "
                                                           "Steam → Nuclear Option → Properties → Launch Options."))
        self.errors = label("", "mono", wrap=True)
        self.errors.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.compat_lbl = label("", "sub", wrap=True)
        self.compat = QLabel()
        self.compat.setObjectName("mono")
        self.compat.setWordWrap(True)
        self.compat.setTextFormat(Qt.RichText)
        self.compat.setOpenExternalLinks(False)
        self.compat.linkActivated.connect(self._open_mod)
        check = button("CHECK MOD UPDATES", tip="Look for newer versions of your installed mods")
        check.clicked.connect(ctx.check_updates)

        inner = QWidget()
        inner.setLayout(vbox(
            label("GAME", "h1"),
            section("NUCLEAR OPTION", self.headline, self.summary,
                    tiles(self.t_version, self.t_build, self.t_latest, self.t_updated, self.t_released, self.t_unity),
                    hbox(refresh, folder, notes, None)),
            section("MOD LOADER", label("BepInEx loads code mods; ConfigurationManager adds an in-game settings "
                                        "window for them (press F1). NOVA installs both on a fresh game and keeps "
                                        "them up to date.", "sub", wrap=True),
                    tiles(self.t_bep, self.t_cm, self.t_run), self.loader_lbl,
                    hbox(self.setup_btn, log, None), self.launch_lbl, hbox(self.copy_launch, None), self.errors),
            section("MOD COMPATIBILITY", self.compat_lbl, self.compat, hbox(check, None)),
            None, margins=(28, 24, 28, 28), spacing=16))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        self.setLayout(vbox(scroll))

    # ------------------------------------------------------------------
    def _open_log(self):
        g = self.ctx.settings.game_dir
        if g and (g / "BepInEx" / "LogOutput.log").exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(g / "BepInEx" / "LogOutput.log")))
        else:
            self.ctx.notify("No BepInEx log yet — launch the game once with BepInEx installed.", error=True)

    def _open_mod(self, mid: str):
        rec = self.ctx.library.installed.get(mid)
        mod = self.ctx.mods_by_id.get(mid) or (Mod.from_dict(rec["mod"]) if rec else None)
        if mod:
            self.ctx.open_mod(mod)

    def refresh(self):
        ctx = self.ctx
        info: GameInfo | None = ctx.game_info
        if info is None:
            self.headline.setText("READING GAME FOLDER …")
            self.summary.setText("")
            return
        if not info.exists:
            self.headline.setText("GAME NOT FOUND")
            self.summary.setText("Set your Nuclear Option folder in Settings.")
            for t in (self.t_version, self.t_build, self.t_latest, self.t_updated, self.t_released, self.t_unity):
                t.set("—")
        else:
            self.headline.setText(f"NUCLEAR OPTION {info.label}")
            if info.needs_update:
                self.summary.setText("Steam has a newer build than the one installed. Let Steam update the game, "
                                     "then hit REFRESH.")
                self.summary.setStyleSheet(f"color:{T.YELLOW};")
            elif info.latest_buildid:
                hotfix = (f" (a hotfix released after {info.after_patch})"
                          if info.after_patch and info.latest_buildid == info.buildid else "")
                self.summary.setText(f"✔ Up to date with Steam's public build{hotfix}.")
                self.summary.setStyleSheet(f"color:{T.GREEN};")
            else:
                self.summary.setText("Couldn't reach Steam to compare builds (offline?).")
                self.summary.setStyleSheet("")
            self.t_version.set(info.version or "unknown", T.CYAN)
            self.t_build.set(info.buildid or "unknown")
            latest = info.latest_buildid or "unknown"
            name = info.label if info.latest_buildid == info.buildid else info.latest_patch
            if name:
                latest += f"  ({name})"
            self.t_latest.set(latest, T.YELLOW if info.needs_update else "")
            self.t_updated.set(_date(info.updated_at))
            self.t_released.set(_date(info.minor_released))
            self.t_unity.set(info.unity or "unknown")
        self._refresh_loader(info)
        self._refresh_compat(info)

    def _refresh_loader(self, info: GameInfo):
        st = self.loader or {}
        bep, cm = (info.bepinex if info else ""), (info.configmanager if info else "")
        bl, cl = st.get("bepinex_latest", ""), st.get("configmanager_latest", "")
        if bep:
            old = _older(bep, bl)
            self.t_bep.set(f"{bep}{'  →  ' + bl + ' available' if old else ''}", T.YELLOW if old else T.GREEN)
        else:
            self.t_bep.set(f"not installed{'  (latest ' + bl + ')' if bl else ''}", T.RED)
        if cm:
            old = _older(cm, cl)
            self.t_cm.set(f"{cm}{'  →  ' + cl + ' available' if old else ''}", T.YELLOW if old else T.GREEN)
        else:
            self.t_cm.set(f"not installed{'  (latest ' + cl + ')' if cl else ''}", T.YELLOW if bep else T.RED)
        log = info.log if info else None
        if log and log.ran_at:
            n = "?" if log.plugins is None else log.plugins
            self.t_run.set(f"{_date(log.ran_at)}  ·  {n} plugin{'s' if n != 1 else ''} loaded")
        else:
            self.t_run.set("BepInEx hasn't run yet")
        need = (not bep or not cm or _older(bep, bl) or _older(cm, cl))
        self.setup_btn.setText("SET UP MOD LOADER" if not bep else
                               "UPDATE MOD LOADER" if need else "REINSTALL MOD LOADER")
        self.setup_btn.setObjectName("primary" if need else "")
        self.setup_btn.style().unpolish(self.setup_btn)
        self.setup_btn.style().polish(self.setup_btn)
        if self.loader is None:
            self.loader_lbl.setText("Checking GitHub for the newest BepInEx and ConfigurationManager …")
        elif st.get("error"):
            self.loader_lbl.setText(f"Couldn't check for loader updates: {st['error']}")
        elif need:
            self.loader_lbl.setText("Press the button to " + ("install the mod loader. Launch the game once "
                                    "afterwards so BepInEx can create its files." if not bep else
                                    "update the mod loader. Your mods and their settings are kept."))
        else:
            self.loader_lbl.setText("✔ Mod loader is up to date.")
        self.loader_lbl.setStyleSheet(f"color:{T.YELLOW};" if need else f"color:{T.GREEN};")
        # Proton needs Steam to load BepInEx's winhttp.dll instead of Wine's
        show = not IS_WINDOWS and bool(bep)
        if show:
            opts = steam_launch_options()
            if opts is None:
                self.launch_lbl.setText("Couldn't read your Steam launch options. Under Proton, Nuclear Option needs: "
                                        + LAUNCH_OPTION)
                self.launch_lbl.setStyleSheet(f"color:{T.YELLOW};")
            elif "winhttp" in opts:
                self.launch_lbl.setText(f"✔ Steam launch options load BepInEx: {opts}")
                self.launch_lbl.setStyleSheet(f"color:{T.GREEN};")
            else:
                self.launch_lbl.setText("✖ Proton won't load BepInEx yet. In Steam → Nuclear Option → Properties → "
                                        f"Launch Options, set:  {LAUNCH_OPTION}")
                self.launch_lbl.setStyleSheet(f"color:{T.RED};")
            self.copy_launch.setVisible(opts is None or "winhttp" not in (opts or ""))
        else:
            self.copy_launch.hide()
        self.launch_lbl.setVisible(show)
        errs = log.errors if log else []
        mism = log.mismatches if log else []
        text = []
        if errs:
            text.append(f"✖ Errors in the last game run ({len(errs)}):\n" + "\n".join(errs[:8]))
        if mism:
            text.append("⚠ Mods that report they were made for another game version:\n" + "\n".join(mism[:8]))
        self.errors.setText("\n\n".join(text))
        self.errors.setStyleSheet(f"color:{T.RED if errs else T.YELLOW};")
        self.errors.setVisible(bool(text))

    def _refresh_compat(self, info: GameInfo):
        ctx = self.ctx
        rows, unknown, ok = [], 0, 0
        for mid, rec in sorted(ctx.library.installed.items(), key=lambda kv: kv[1]["mod"].get("name", "").lower()):
            if mid in LOADER_IDS:
                continue
            mod = ctx.mods_by_id.get(mid) or Mod.from_dict(rec["mod"])
            status, why = ctx.compat_installed(mod, rec)
            if status == "outdated":
                rows.append(f'<p style="margin:0 0 6px 0"><a style="color:{T.YELLOW}; text-decoration:none" '
                            f'href="{mid}">⚠ {mod.name}</a> <span style="color:{T.DIM}">{rec.get("version") or ""}'
                            f' — {why}</span></p>')
            elif status == "ok":
                ok += 1
            else:
                unknown += 1
        total = len(rows) + ok + unknown
        game = info.label if info and info.exists else "the installed game"
        if not total:
            self.compat_lbl.setText("No mods installed yet. Mods made for an older game version get a ⚠ OUTDATED "
                                    "flag in BROWSE and a warning before you install them.")
            self.compat_lbl.setStyleSheet("")
        else:
            self.compat_lbl.setText(f"{len(rows)} of {total} installed mods may be outdated for game {game}"
                                    f"  ·  {ok} made for this version  ·  {unknown} unknown"
                                    + (" — outdated mods may not load or may cause issues." if rows else ""))
            self.compat_lbl.setStyleSheet(f"color:{T.YELLOW};" if rows else f"color:{T.GREEN};")
        self.compat.setText("".join(rows))
        self.compat.setVisible(bool(rows))
