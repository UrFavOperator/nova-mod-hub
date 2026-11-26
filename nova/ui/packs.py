"""Export / import dialogs for mod packs (see nova.pack)."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QWidget)

from .. import pack as P
from .. import shared
from ..config import NOVA_DOWNLOAD_URL
from . import theme as T
from .widgets import FlowLayout, glow, hbox, label, vbox


def _button(text: str, name: str = "") -> QPushButton:
    b = QPushButton(text, cursor=Qt.PointingHandCursor)
    if name:
        b.setObjectName(name)
    return b


def _check_list() -> QListWidget:
    lst = QListWidget(objectName="planes")
    lst.setMinimumHeight(260)
    return lst


def _checked(lst: QListWidget) -> list:
    return [lst.item(i).data(Qt.UserRole) for i in range(lst.count())
            if lst.item(i).checkState() == Qt.Checked]


class ExportPackDialog(QDialog):
    """Pick installed mods, name the pack after your username, copy a nova:// link or save a file."""

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self.setWindowTitle("EXPORT MOD PACK")
        self.setMinimumWidth(760)
        self.setMinimumHeight(780)
        s = ctx.settings
        self.username = QLineEdit(s.username, placeholderText="your name, shown on the pack")
        self.title = QLineEdit(P.pack_title(s.username))
        self._auto_title = self.title.text()
        self.username.textChanged.connect(self._name_changed)

        self.list = _check_list()
        skipped = []
        recs = sorted(ctx.library.installed.items(), key=lambda kv: kv[1]["mod"].get("name", "").lower())
        for mid, rec in recs:
            m = rec["mod"]
            if not P.shareable(rec):
                if m.get("source") == "local":
                    skipped.append(m.get("name") or mid)
                continue
            ver = rec.get("version") or "latest"
            it = QListWidgetItem(f"{m.get('name') or mid}    {ver}")
            it.setData(Qt.UserRole, mid)
            it.setCheckState(Qt.Checked)
            self.list.addItem(it)
        note = "Workshop liveries and missions aren't included (friends subscribe to those in Steam)."
        if skipped:
            note = f"Not included, installed by hand: {', '.join(skipped)}.  " + note
        self.status = label("", "mono", wrap=True)
        self.code = QLineEdit(readOnly=True, placeholderText="your pack code shows up here")
        self.code.setObjectName("code")

        copy_code = _button("COPY CODE", "primary")
        glow(copy_code, T.CYAN, 24, 120)
        copy_code.clicked.connect(self._copy_code)
        copy = _button("COPY LINK")
        copy.setToolTip("A longer link that works for any mods, even ones newer than the shared mod list")
        copy.clicked.connect(self._copy)
        publish = _button("PUBLISH")
        publish.setToolTip("Developer: store this pack in the shared list and get a short PACK-XXXX code")
        publish.clicked.connect(self._publish)
        publish.setVisible(ctx.settings.developer)
        save = _button("SAVE FILE…")
        save.clicked.connect(self._save_file)
        close = _button("CLOSE")
        close.clicked.connect(self.accept)
        buttons = QWidget()
        row = FlowLayout(buttons, spacing=8)
        for b in (copy_code, copy, publish, save, close):
            row.addWidget(b)
        self.setLayout(vbox(
            label("EXPORT MOD PACK", "h2"),
            label("Friends enter the code in NOVA and it downloads the same mods and versions from their "
                  "original GitHub / Nexus pages. No mod files are uploaded anywhere.", "sub", wrap=True),
            label("USERNAME", "specKey"), self.username,
            label("PACK NAME", "specKey"), self.title,
            label("MODS IN THIS PACK", "specKey"), self.list,
            label(note, "sub", wrap=True), self.code, self.status,
            buttons,
            margins=(22, 20, 22, 20), spacing=8))

    def _name_changed(self, name: str):
        if self.title.text() == self._auto_title:  # keep following the username until the pack is renamed
            self._auto_title = P.pack_title(name)
            self.title.setText(self._auto_title)

    def _pack(self) -> dict | None:
        s = self.ctx.settings
        if self.username.text().strip() != s.username:
            s.data["username"] = self.username.text().strip()
            s.save()
            self.ctx.settings_page.username.setText(s.username)
        chosen = set(_checked(self.list))
        recs = {mid: rec for mid, rec in self.ctx.library.installed.items() if mid in chosen}
        if not recs:
            self.status.setText("// Tick at least one mod.")
            return None
        return P.build(recs, s.username, self.title.text())

    def _copy(self):
        pack = self._pack()
        if not pack:
            return
        n = len(pack["mods"])
        QApplication.clipboard().setText(
            f"Download {pack['title']} for Nuclear Option ({n} mod{'s' if n != 1 else ''}) with NOVA:\n"
            f"{P.encode(pack)}\n"
            f"Click the link, or in NOVA go to My Hangar → IMPORT PACK and paste it.\n"
            f"Don't have NOVA? {NOVA_DOWNLOAD_URL}")
        self.status.setText(f"// Link to {pack['title']} copied — paste it to a friend.")
        self.ctx.notify(f"Link to {pack['title']} copied.")

    def _share_text(self, pack: dict, code: str) -> str:
        n = len(pack["mods"])
        return (f"Get {pack['title']} for Nuclear Option ({n} mod{'s' if n != 1 else ''}) in NOVA: "
                f"My Hangar → IMPORT PACK → enter  {code}\nDon't have NOVA? {NOVA_DOWNLOAD_URL}")

    def _copy_code(self):
        pack = self._pack()
        if not pack:
            return
        self.status.setText("// Building your code ...")
        self.ctx.load_shared(then=lambda data: self._show_code(pack, data),
                             fail=lambda e: self.status.setText(f"// The shared mod list isn't available ({e}). "
                                                                "Use COPY LINK instead."))

    def _show_code(self, pack: dict, data: dict):
        code = P.to_code(pack, data)
        if code is None and self.ctx.settings.developer and self.ctx.settings.developer_token:
            n = len(shared.missing(data, self.ctx.library.installed))
            if self.ctx._confirm("POST TO THE SHARED LIST",
                                 f"{n} of your mods (or their versions) aren't in the shared mod list yet, so they "
                                 "can't go in a code.\n\nPost them now? The list rebuilds in about 2 minutes, then "
                                 "your code is copied automatically.", "POST AND MAKE CODE"):
                self.status.setText("// Posting your mods — the code is copied as soon as the list is rebuilt.")
                self.ctx.post_mods(then=lambda d: self._show_code(pack, d))
                return
        if code is None:
            self._copy()
            self.status.setText("// Some of these mods or versions are newer than the shared mod list (it updates "
                                "every 6 hours), so a full link was copied instead.")
            return
        self.code.setText(code)
        QApplication.clipboard().setText(self._share_text(pack, code))
        note = "" if pack["title"] == P.pack_title(pack["by"]) else "  Codes always name the pack after your username."
        self.status.setText(f"// Code copied — paste it to a friend.{note}")
        self.ctx.notify(f"Code for {pack['title']} copied.")

    def _publish(self):
        pack = self._pack()
        if not pack:
            return
        self.status.setText("// Publishing ...")

        def done(code):
            self.code.setText(code)
            QApplication.clipboard().setText(self._share_text(pack, code))
            self.status.setText(f"// Published as {code} and copied. Friends can use it within about 5 minutes.")
            self.ctx.notify(f"{pack['title']} published as {code}.")

        self.ctx.publish_pack(pack, done)

    def _save_file(self):
        pack = self._pack()
        if not pack:
            return
        default = str(Path.home() / (pack["title"].replace("'", "").replace(" ", "-") + P.FILE_SUFFIX))
        path, _ = QFileDialog.getSaveFileName(self, "Save mod pack", default, f"NOVA mod pack (*{P.FILE_SUFFIX})")
        if not path:
            return
        Path(path).write_text(json.dumps(pack, indent=2), encoding="utf-8")
        self.status.setText(f"// Saved {path}")


class ImportPackDialog(QDialog):
    """Paste a nova:// link (or open a .novapack), review the mods, install the ticked ones."""

    def __init__(self, ctx, text: str = ""):
        super().__init__(ctx)
        self.ctx = ctx
        self.pack: dict | None = None
        self.setWindowTitle("IMPORT MOD PACK")
        self.setMinimumWidth(640)
        clip = QApplication.clipboard().text()
        self.link = QLineEdit(text or (clip.strip() if P.code_kind(clip) else ""),
                              placeholderText="enter a pack code (NOVA-… or PACK-…) or paste a pack link")
        self._retried = False
        self.link.textChanged.connect(self._load)
        open_file = _button("OPEN FILE…")
        open_file.clicked.connect(self._open_file)
        self.head = label("", "h2", wrap=True)
        self.list = _check_list()
        self.status = label("", "mono", wrap=True)
        self.install = _button("INSTALL SELECTED", "primary")
        glow(self.install, T.CYAN, 24, 120)
        self.install.clicked.connect(self._go)
        cancel = _button("CANCEL")
        cancel.clicked.connect(self.reject)
        self.setLayout(vbox(
            label("IMPORT MOD PACK", "h2"),
            hbox(self.link, open_file),
            self.head, self.list,
            label("Mods download from their authors' GitHub / Nexus pages. Only import packs from people "
                  "you trust.", "sub", wrap=True),
            self.status, hbox(None, cancel, self.install),
            margins=(22, 20, 22, 20), spacing=8))
        self._load(self.link.text())

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open mod pack", str(Path.home()),
                                              f"NOVA mod pack (*{P.FILE_SUFFIX});;All files (*)")
        if path:
            try:
                self.link.setText(Path(path).read_text(encoding="utf-8"))
            except OSError as e:
                self.status.setText(f"// {e}")

    def _load(self, text: str):
        self.list.clear()
        self.pack = None
        self.install.setEnabled(False)
        self.head.setText("")
        kind = P.code_kind(text)
        if not text.strip():
            self.status.setText("// Enter a pack code to see what's in it.")
        elif kind in ("link", "file"):
            try:
                self._show(P.decode(text))
            except ValueError as e:
                self.status.setText(f"// {e}")
        elif kind == "code":
            self.status.setText("// Looking up the mods ...")
            self.ctx.load_shared(then=lambda data, t=text: self._from_code(t, data),
                                 fail=lambda e: self.status.setText(f"// Couldn't download the shared mod list: {e}"))
        elif kind == "published":
            key = P.published_code(text)
            self.status.setText(f"// Looking up {P.PUBLISHED_PREFIX}-{key} ...")
            self.ctx.run(shared.fetch_packs, self.ctx.gh, on_done=lambda packs, t=text: self._from_published(t, key, packs),
                         on_fail=lambda e: self.status.setText(f"// Couldn't download published packs: {e}"))
        else:
            self.status.setText("// That isn't a NOVA pack code or link.")

    def _from_code(self, text: str, data: dict):
        if self.link.text() != text:
            return  # the box changed while we were downloading
        try:
            self._show(P.from_code(text, data))
        except ValueError as e:
            if "doesn't have yet" in str(e) and not self._retried:
                self._retried = True  # the code is newer than our copy of the list: fetch the latest once
                self.ctx.load_shared(then=lambda d, t=text: self._from_code(t, d), fresh=True)
                return
            self.status.setText(f"// {e}")

    def _from_published(self, text: str, key: str, packs: dict):
        if self.link.text() != text:
            return
        pack = packs.get(key)
        if not isinstance(pack, dict):
            self.status.setText(f"// No published pack {P.PUBLISHED_PREFIX}-{key}. New codes take about 5 minutes "
                                "to reach everyone.")
            return
        try:
            self._show(P.decode(json.dumps(pack)))
        except ValueError as e:
            self.status.setText(f"// {e}")

    def _show(self, pack: dict):
        self.pack = pack
        lib = self.ctx.library
        by = f"  ·  from {self.pack['by']}" if self.pack.get("by") else ""
        self.head.setText(f"{self.pack.get('title') or 'Mod pack'}  ·  {len(self.pack['mods'])} mods{by}")
        for e in self.pack["mods"]:
            mid, want = P.entry_id(e), (e.get("v") or "").lstrip("vV")
            have = (lib.installed.get(mid) or {}).get("version", "")
            if lib.is_installed(mid) and (not want or have.lstrip("vV") == want):
                state, check = "already installed", Qt.Unchecked
            elif lib.is_installed(mid):
                state, check = f"you have {have or '?'} → pack has {e['v']}", Qt.Checked
            else:
                state, check = f"install {e.get('v') or 'latest'}", Qt.Checked
            if e["s"] == "nexus":
                state += "  (Nexus: added to Favorites to install from there)"
            it = QListWidgetItem(f"{e.get('n') or mid}    —  {state}")
            it.setData(Qt.UserRole, e)
            it.setCheckState(check)
            self.list.addItem(it)
        self.status.setText("")
        self.install.setEnabled(True)

    def selected(self) -> list[dict]:
        return _checked(self.list)

    def _go(self):
        if not self.selected():
            self.status.setText("// Nothing ticked.")
            return
        self.accept()
