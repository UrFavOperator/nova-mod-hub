"""Custom painted widgets: background, mod card grid, category chips, gallery, page transitions."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import (QAbstractListModel, QEasingCurve, QEvent, QModelIndex, QPoint, QPointF,
                            QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFrame, QGraphicsDropShadowEffect,
                               QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout, QLineEdit, QListView,
                               QPushButton, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from ..catalog import CATEGORIES, CATEGORY_LABEL, SOURCE_LABEL, Mod, advantages
from . import theme as T


def glow(widget: QWidget, color: str | None = None, radius: int = 24, alpha: int = 160) -> QGraphicsDropShadowEffect:
    color = color or T.CYAN
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(radius)
    eff.setOffset(0, 0)
    eff.setColor(T.qcolor(color, alpha))
    widget.setGraphicsEffect(eff)
    return eff


def chamfer(r: QRectF, cut: float) -> QPainterPath:
    """Rectangle with the top-left and bottom-right corners clipped off."""
    p = QPainterPath()
    p.addPolygon(QPolygonF([QPointF(r.left() + cut, r.top()), QPointF(r.right(), r.top()),
                            QPointF(r.right(), r.bottom() - cut), QPointF(r.right() - cut, r.bottom()),
                            QPointF(r.left(), r.bottom()), QPointF(r.left(), r.top() + cut)]))
    p.closeSubpath()
    return p


def cover(img: QImage, w: int, h: int) -> QImage:
    s = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return s.copy((s.width() - w) // 2, (s.height() - h) // 2, w, h)


# ------------------------------------------------------------------ background

class CyberBackground(QWidget):
    """Gradient, perspective grid and a slow scan line behind everything."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._t0 = time.monotonic()
        self._timer = QTimer(self, interval=50, timeout=self._tick)
        self._timer.start()
        self._scan = 0.0

    def _tick(self):
        old = int(self._scan * self.height())
        self._scan = ((time.monotonic() - self._t0) / 9.0) % 1.0
        new = int(self._scan * self.height())
        # only the scan strip changes; repaint the thin bands it left and entered
        for y in (old, new):
            self.update(QRect(0, y - 62, self.width(), 66))

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.rect()
        g = QLinearGradient(0, 0, r.width(), r.height())
        g.setColorAt(0, QColor("#0a0716"))
        g.setColorAt(0.55, QColor("#07060d"))
        g.setColorAt(1, QColor("#120518"))
        p.fillRect(r, g)
        # grid
        p.setPen(QPen(T.qcolor(T.CYAN, 14), 1))
        step = 48
        for x in range(0, r.width(), step):
            p.drawLine(x, 0, x, r.height())
        for y in range(0, r.height(), step):
            p.drawLine(0, y, r.width(), y)
        # corner glows
        for cx, cy, col in ((r.width(), 0, T.MAGENTA), (0, r.height(), T.CYAN)):
            rg = QLinearGradient(cx, cy, r.width() / 2, r.height() / 2)
            rg.setColorAt(0, T.qcolor(col, 40))
            rg.setColorAt(1, T.qcolor(col, 0))
            p.fillRect(r, rg)
        # scan line
        y = int(self._scan * r.height())
        sg = QLinearGradient(0, y - 60, 0, y)
        sg.setColorAt(0, T.qcolor(T.CYAN, 0))
        sg.setColorAt(1, T.qcolor(T.CYAN, 18))
        p.fillRect(0, y - 60, r.width(), 60, sg)
        p.setPen(QPen(T.qcolor(T.CYAN, 50), 1))
        p.drawLine(0, y, r.width(), y)


class Logo(QWidget):
    def __init__(self, display: str, parent=None):
        super().__init__(parent)
        self.display = display
        self.setFixedHeight(92)
        self._phase = 0.0
        QTimer(self, interval=80, timeout=self._flicker).start()

    def _flicker(self):
        self._phase += 0.08
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.display, 30, QFont.Black)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 8)
        p.setFont(f)
        pulse = 0.75 + 0.25 * math.sin(self._phase)
        # chromatic offset glow
        p.setPen(T.qcolor(T.MAGENTA, int(160 * pulse)))
        p.drawText(QRect(22, 14, 240, 50), Qt.AlignLeft | Qt.AlignVCenter, "NOVA")
        p.setPen(T.qcolor(T.CYAN, 230))
        p.drawText(QRect(19, 12, 240, 50), Qt.AlignLeft | Qt.AlignVCenter, "NOVA")
        f2 = QFont(self.display, 7, QFont.Bold)
        f2.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
        p.setFont(f2)
        p.setPen(QColor(T.DIM))
        p.drawText(QRect(20, 62, self.width() - 24, 20), Qt.AlignLeft, "NUCLEAR OPTION // MOD ARCHIVE")


# ------------------------------------------------------------------ grid

class ModListModel(QAbstractListModel):
    ModRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mods: list[Mod] = []

    def set_mods(self, mods: list[Mod]):
        self.beginResetModel()
        self.mods = list(mods)
        self.endResetModel()

    def append(self, mods: list[Mod]):
        if not mods:
            return
        n = len(self.mods)
        self.beginInsertRows(QModelIndex(), n, n + len(mods) - 1)
        self.mods.extend(mods)
        self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.mods)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        m = self.mods[index.row()]
        if role == self.ModRole:
            return m
        if role == Qt.DisplayRole:
            return m.name
        if role == Qt.ToolTipRole:
            return f"{m.name}\nby {', '.join(m.authors[:3])}\n\n{m.description}"
        return None

    def refresh(self):
        if self.mods:
            self.dataChanged.emit(self.index(0), self.index(len(self.mods) - 1))


CARD_W, CARD_H, IMG_H = 272, 286, 150


class CardDelegate(QStyledItemDelegate):
    favorite_clicked = Signal(object)
    install_clicked = Signal(object)

    def __init__(self, view: "ModGrid", ctx):
        super().__init__(view)
        self.view = view
        self.ctx = ctx  # MainWindow: images, library, fonts
        self._scaled: dict[tuple, QPixmap] = {}

    def sizeHint(self, *_):
        return QSize(CARD_W, CARD_H)

    def _heart_rect(self, rect: QRect) -> QRect:
        return QRect(rect.right() - 44, rect.top() + 14, 30, 30)

    def _install_rect(self, rect: QRect) -> QRect:
        return QRect(rect.right() - 128, rect.top() + IMG_H - 46, 116, 30)

    def install_label(self, mod: Mod) -> str:
        """Text of the quick-install button shown on hover, or "" when there's nothing to do."""
        lib = self.ctx.library
        if mod.source == "local":
            return ""
        if mod.source == "workshop":
            return "" if lib.is_installed(mod.id) else "⬇  SUBSCRIBE"
        if lib.is_installed(mod.id):
            return "⬆  UPDATE" if self.ctx.update_available(mod.id) else ""
        return "⬇  INSTALL"

    def button_at(self, rect: QRect, pos: QPoint, index) -> str:
        """"fav" / "install" when `pos` is on one of the card's buttons, else ""."""
        card = rect.adjusted(8, 8, -8, -8)
        if self._heart_rect(card).contains(pos):
            return "fav"
        mod = index.data(ModListModel.ModRole)
        if (self.view.hover_amount(index.row()) > 0.3 and self.install_label(mod)
                and self._install_rect(card).contains(pos)):
            return "install"
        return ""

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            hit = self.button_at(option.rect, event.position().toPoint(), index)
            if hit:
                mod = index.data(ModListModel.ModRole)
                (self.favorite_clicked if hit == "fav" else self.install_clicked).emit(mod)
                return True
        return super().editorEvent(event, model, option, index)

    def _pixmap(self, mod: Mod, w: int, h: int) -> QPixmap | None:
        url = self.ctx.images.thumb_url(mod)
        img = self.ctx.images.get(url) if url else None
        if img is None:
            return None
        key = (url, w, h)
        pm = self._scaled.get(key)
        if pm is None:
            pm = QPixmap.fromImage(cover(img, w, h))
            if len(self._scaled) > 400:
                self._scaled.clear()
            self._scaled[key] = pm
        return pm

    def paint(self, p: QPainter, option, index):
        mod: Mod = index.data(ModListModel.ModRole)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        hover = self.view.hover_amount(index.row())
        lift = int(4 * hover)
        r = QRectF(option.rect.adjusted(8, 8 - lift, -8, -8 - lift))
        cut = 16.0
        shape = chamfer(r, cut)
        cat_col = QColor(T.CATEGORY_COLORS.get(mod.category, T.CYAN))
        selected = bool(option.state & QStyle.State_Selected)

        # glow halo
        if hover > 0.01 or selected:
            col = QColor(T.MAGENTA) if selected else cat_col
            strength = 1.0 if selected else hover
            for i in range(5, 0, -1):
                c = QColor(col)
                c.setAlpha(int(14 * strength * (6 - i)))
                p.setPen(QPen(c, i * 2.4))
                p.drawPath(shape)

        p.fillPath(shape, QColor(14, 12, 25, 240))
        p.setClipPath(shape)

        # image
        img_rect = QRect(int(r.left()), int(r.top()), int(r.width()), IMG_H)
        pm = self._pixmap(mod, img_rect.width(), img_rect.height())
        if pm:
            p.drawPixmap(img_rect.topLeft(), pm)
        else:
            g = QLinearGradient(QPointF(img_rect.topLeft()), QPointF(img_rect.bottomRight()))
            g.setColorAt(0, T.qcolor(cat_col.name(), 60))
            g.setColorAt(1, QColor(10, 8, 20))
            p.fillRect(img_rect, g)
            p.setPen(T.qcolor(cat_col.name(), 110))
            f = QFont(self.ctx.display_font, 22, QFont.Black)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 6)
            p.setFont(f)
            p.drawText(img_rect, Qt.AlignCenter, CATEGORY_LABEL.get(mod.category, ""))
        fade = QLinearGradient(0, img_rect.bottom() - 60, 0, img_rect.bottom())
        fade.setColorAt(0, QColor(14, 12, 25, 0))
        fade.setColorAt(1, QColor(14, 12, 25, 245))
        p.fillRect(QRect(img_rect.left(), img_rect.bottom() - 60, img_rect.width(), 61), fade)
        # scanlines on image for texture
        p.setPen(QPen(QColor(0, 0, 0, 38), 1))
        for y in range(img_rect.top(), img_rect.bottom(), 3):
            p.drawLine(img_rect.left(), y, img_rect.right(), y)

        mono = QFont(self.ctx.mono_font, 8)
        mono.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)

        # category tag
        p.setFont(mono)
        label = mod.aircraft.upper() if mod.aircraft else CATEGORY_LABEL.get(mod.category, mod.category.upper())
        label = QFontMetrics(mono).elidedText(label, Qt.ElideRight, int(r.width()) - 110)
        tw = QFontMetrics(mono).horizontalAdvance(label) + 16
        tag = QRectF(r.left() + cut + 4, r.top() + 12, tw, 20)
        p.fillRect(tag, QColor(7, 6, 13, 210))
        p.setPen(QPen(cat_col, 1))
        p.drawRect(tag)
        p.drawText(tag, Qt.AlignCenter, label)

        # favourite heart
        hr = self._heart_rect(r.toRect())
        fav = self.ctx.library.is_favorite(mod.id)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(7, 6, 13, 200))
        p.drawEllipse(hr)
        hf = QFont(self.ctx.display_font, 13)
        p.setFont(hf)
        p.setPen(QColor(T.MAGENTA) if fav else QColor(200, 200, 230, 160))
        p.drawText(hr, Qt.AlignCenter, "♥" if fav else "♡")

        # status badges along the image's bottom edge
        badges = []
        lvl = self.ctx.report_level(mod)
        tags = self.ctx.mod_tags(mod)
        if lvl == "confirmed":
            badges.append(("☣ MALICIOUS", T.RED))
        elif lvl == "malicious":
            badges.append(("☣ HELD", T.RED))
        elif lvl == "suspect":
            badges.append(("⚠ REPORTED", T.YELLOW))
        elif "reported" in tags:
            badges.append(("⚑ REPORTED", T.YELLOW))
        if "singleplayer" in tags:
            edge = advantages(mod)
            badges.append((f"SP ONLY · {edge[0]}" if edge else "SP ONLY", T.CATEGORY_COLORS["singleplayer"]))
        if mod.source in T.SOURCE_COLORS:
            badges.append((SOURCE_LABEL[mod.source], T.SOURCE_COLORS[mod.source]))
        if self.ctx.library.is_installed(mod.id):
            badges.append(("SUBSCRIBED" if mod.source == "workshop" else "INSTALLED", T.GREEN))
        if mod.registry:
            badges.append(("REGISTRY", T.CYAN))
        if mod.archived:
            badges.append(("ARCHIVED", T.YELLOW))
        if self.ctx.compat_installed(mod)[0] == "outdated":
            badges.append(("⚠ OUTDATED", T.YELLOW))
        if lvl == "bugs":
            badges.append(("🐞 BUGS", T.YELLOW))
        if "nosource" in tags:
            badges.append(("NO SOURCE", T.DIM))
        bx = r.left() + 12
        p.setFont(mono)
        for text, col in badges:
            w = QFontMetrics(mono).horizontalAdvance(text) + 12
            if bx + w > r.right() - 8:  # out of room: the mod page lists everything
                break
            br = QRectF(bx, img_rect.bottom() - 24, w, 17)
            p.fillRect(br, T.qcolor(col, 40))
            p.setPen(QColor(col))
            p.drawText(br, Qt.AlignCenter, text)
            bx += w + 6

        # text block
        x, w = int(r.left()) + 14, int(r.width()) - 28
        y = img_rect.bottom() + 8
        tf = QFont(self.ctx.display_font, 12, QFont.Bold)
        p.setFont(tf)
        p.setPen(QColor(T.TEXT))
        title = QFontMetrics(tf).elidedText(mod.name, Qt.ElideRight, w)
        p.drawText(QRect(x, y, w, 22), Qt.AlignLeft | Qt.AlignVCenter, title)
        y += 22
        af = QFont(self.ctx.mono_font, 9)
        p.setFont(af)
        fav_creator = self.ctx.creator_state(mod) == "fav"
        p.setPen(QColor(T.YELLOW if fav_creator else T.CYAN))
        p.drawText(QRect(x, y, w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(af).elidedText(("★ " if fav_creator else "") + "by " + mod.owner, Qt.ElideRight, w))
        y += 22
        df = QFont(self.ctx.display_font, 9)
        p.setFont(df)
        p.setPen(QColor(T.DIM))
        desc = mod.description or "No description provided."
        fm = QFontMetrics(df)
        lines, line = [], ""
        for word in desc.split():
            trial = (line + " " + word).strip()
            if fm.horizontalAdvance(trial) > w and line:
                lines.append(line)
                line = word
                if len(lines) == 2:
                    break
            else:
                line = trial
        if len(lines) < 2 and line:
            lines.append(line)
        if len(lines) == 2:
            lines[1] = fm.elidedText(lines[1] + " " + " ".join(desc.split()[len(" ".join(lines).split()):]),
                                     Qt.ElideRight, w)
        for ln in lines[:2]:
            p.drawText(QRect(x, y, w, 16), Qt.AlignLeft | Qt.AlignVCenter, ln)
            y += 16

        # footer
        fy = int(r.bottom()) - 26
        p.setPen(QPen(T.qcolor(T.LINE), 1))
        p.drawLine(x, fy - 4, x + w, fy - 4)
        p.setFont(mono)
        p.setPen(QColor(T.YELLOW))
        parts = [f"★ {mod.stars}"]
        if mod.downloads:
            parts.append(f"⬇ {mod.downloads:,}")
        p.drawText(QRect(x, fy, w, 20), Qt.AlignLeft | Qt.AlignVCenter, "   ".join(parts))
        p.setPen(QColor(T.DIM))
        if mod.updated_at:
            p.drawText(QRect(x, fy, w - 10, 20), Qt.AlignRight | Qt.AlignVCenter, mod.updated_at[:10])

        # quick install, fades in on hover
        text = self.install_label(mod) if hover > 0.05 else ""
        if text:
            ir = QRectF(self._install_rect(r.toRect()))
            under = ir.contains(QPointF(self.view.viewport().mapFromGlobal(QCursor.pos())))
            fill = QColor(T.CYAN)
            fill.setAlpha(int((255 if under else 215) * hover))
            p.setPen(Qt.NoPen)
            p.fillPath(chamfer(ir, 7), fill)
            bf = QFont(self.ctx.mono_font, 9, QFont.Bold)
            bf.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
            p.setFont(bf)
            ink = QColor(T.on(T.CYAN))
            ink.setAlpha(int(255 * hover))
            p.setPen(ink)
            p.drawText(ir, Qt.AlignCenter, text)

        p.setClipping(False)
        p.setPen(QPen(cat_col if hover > 0.5 else QColor(T.LINE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(shape)
        # corner accent
        p.setPen(QPen(cat_col, 2))
        p.drawLine(QPointF(r.left(), r.top() + cut), QPointF(r.left() + cut, r.top()))
        p.restore()


class ModGrid(QListView):
    mod_activated = Signal(object)
    menu_requested = Signal(object, QPoint)  # mod, global position

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.model_ = ModListModel(self)
        self.setModel(self.model_)
        self.delegate = CardDelegate(self, ctx)
        self.setItemDelegate(self.delegate)
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(2)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.viewport().setAttribute(Qt.WA_Hover)
        self.clicked.connect(self._on_clicked)
        self._release_pos = QPoint()
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self._hover_row = -1
        self._amount: dict[int, float] = {}
        self._anim = QTimer(self, interval=16, timeout=self._step)
        # smooth wheel scrolling
        self._scroll_target = None
        self._scroll_timer = QTimer(self, interval=12, timeout=self._scroll_step)

    def set_mods(self, mods):
        self._amount.clear()
        self.model_.set_mods(mods)

    def append_mods(self, mods):
        """Add cards at the end without resetting the scroll position (infinite scroll)."""
        self.model_.append(mods)

    def hover_amount(self, row: int) -> float:
        return self._amount.get(row, 0.0)

    def mouseMoveEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self._hover_row:
            self._hover_row = row
            self._amount.setdefault(row, 0.0)
            self._anim.start()
            self.viewport().setCursor(Qt.PointingHandCursor if row >= 0 else Qt.ArrowCursor)
        elif row >= 0:
            self.update(idx)  # the install button brightens under the cursor
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._release_pos = e.position().toPoint()
        super().mouseReleaseEvent(e)

    def _on_clicked(self, idx):
        # the delegate already handled clicks on the heart / install buttons
        if not self.delegate.button_at(self.visualRect(idx), self._release_pos, idx):
            self.mod_activated.emit(idx.data(ModListModel.ModRole))

    def _context_menu(self, pos: QPoint):
        idx = self.indexAt(pos)
        if idx.isValid():
            self.menu_requested.emit(idx.data(ModListModel.ModRole), self.viewport().mapToGlobal(pos))

    def leaveEvent(self, e):
        self._hover_row = -1
        self._anim.start()
        super().leaveEvent(e)

    def _step(self):
        done = True
        for row in list(self._amount):
            target = 1.0 if row == self._hover_row else 0.0
            cur = self._amount[row]
            nxt = cur + (target - cur) * 0.25
            if abs(nxt - target) < 0.02:
                nxt = target
            else:
                done = False
            if nxt == 0.0 and target == 0.0:
                del self._amount[row]
            else:
                self._amount[row] = nxt
            self.update(self.model_.index(row))
        if done:
            self._anim.stop()

    def wheelEvent(self, e):
        sb = self.verticalScrollBar()
        base = self._scroll_target if self._scroll_target is not None else sb.value()
        self._scroll_target = max(sb.minimum(), min(sb.maximum(), base - e.angleDelta().y()))
        self._scroll_timer.start()
        e.accept()

    def _scroll_step(self):
        sb = self.verticalScrollBar()
        if self._scroll_target is None:
            self._scroll_timer.stop()
            return
        diff = self._scroll_target - sb.value()
        if abs(diff) < 2:
            sb.setValue(self._scroll_target)
            self._scroll_target = None
            self._scroll_timer.stop()
        else:
            sb.setValue(sb.value() + int(diff * 0.22) or (1 if diff > 0 else -1))


class FlowLayout(QLayout):
    """Lays widgets out left to right at their natural size, wrapping onto a new line when out of room."""

    def __init__(self, parent=None, spacing: int = 6, align_right: bool = False):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self._right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def _visible(self):
        return [it for it in self._items if not it.isEmpty()]

    def sizeHint(self):
        items = self._visible()
        if not items:
            return QSize(0, 0)
        return QSize(sum(it.sizeHint().width() for it in items) + self._spacing * (len(items) - 1),
                     max(it.sizeHint().height() for it in items))

    def minimumSize(self):
        size = QSize(0, 0)
        for it in self._visible():
            size = size.expandedTo(it.sizeHint())  # never squeeze a button below its text
        return size

    def _arrange(self, rect: QRect, apply: bool) -> int:
        lines, line, x = [], [], 0
        for it in self._visible():
            w = it.sizeHint().width()
            if line and x + w > rect.width():
                lines.append(line)
                line, x = [], 0
            line.append(it)
            x += w + self._spacing
        if line:
            lines.append(line)
        y = rect.y()
        for line in lines:
            h = max(it.sizeHint().height() for it in line)
            used = sum(it.sizeHint().width() for it in line) + self._spacing * (len(line) - 1)
            x = rect.x() + (rect.width() - used if self._right else 0)
            for it in line:
                hint = it.sizeHint()
                if apply:
                    it.setGeometry(QRect(QPoint(x, y + (h - hint.height()) // 2), hint))
                x += hint.width() + self._spacing
            y += h + self._spacing
        return max(0, y - rect.y() - self._spacing)


class CategoryBar(QWidget):
    changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = FlowLayout(self, spacing=6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in CATEGORIES:
            b = QPushButton(label)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
        self.buttons["all"].setChecked(True)

    def set_counts(self, counts: dict[str, int]):
        for key, label in CATEGORIES:
            n = counts.get(key, 0)
            self.buttons[key].setText(f"{label}  {n}")

    def current(self) -> str:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return "all"


# ------------------------------------------------------------------ gallery

class Gallery(QWidget):
    """Large image with a strip of clickable thumbnails and auto-advance."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.urls: list[str] = []
        self.index = 0
        self.setMinimumHeight(360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(420)
        self.setCursor(Qt.PointingHandCursor)
        self._fade = 1.0
        self._prev_img: QImage | None = None
        self._fade_timer = QTimer(self, interval=16, timeout=self._fade_step)
        self._auto = QTimer(self, interval=6000, timeout=lambda: self.show_index(self.index + 1))
        ctx.images.loaded.connect(self._on_loaded)

    def set_urls(self, urls: list[str]):
        self.urls = list(urls)
        self.index = 0
        self.setFixedHeight(420 if self.urls else 150)
        self._prev_img = None
        for u in self.urls:
            self.ctx.images.get(u)
        self._auto.start() if len(self.urls) > 1 else self._auto.stop()
        self.update()

    def _on_loaded(self, url):
        if url in self.urls:
            self.update()

    def show_index(self, i: int):
        if not self.urls:
            return
        self._prev_img = self._image(self.index)
        self.index = i % len(self.urls)
        self._fade = 0.0
        self._fade_timer.start()
        self._auto.start()

    def _fade_step(self):
        self._fade = min(1.0, self._fade + 0.07)
        if self._fade >= 1.0:
            self._fade_timer.stop()
        self.update()

    def _image(self, i: int) -> QImage | None:
        if not self.urls:
            return None
        return self.ctx.images.get(self.urls[i])

    def _thumb_rects(self) -> list[QRect]:
        n = len(self.urls)
        if n < 2:
            return []
        tw, th, gap = 92, 54, 8
        total = n * tw + (n - 1) * gap
        x0 = max(16, (self.width() - total) // 2)
        y = self.height() - th - 14
        return [QRect(x0 + i * (tw + gap), y, tw, th) for i in range(n)]

    def mouseReleaseEvent(self, e):
        pos = e.position().toPoint()
        for i, r in enumerate(self._thumb_rects()):
            if r.contains(pos):
                self.show_index(i)
                return
        if len(self.urls) > 1:
            self.show_index(self.index + (1 if pos.x() > self.width() / 2 else -1))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect().adjusted(1, 1, -1, -1))
        shape = chamfer(r, 26)
        p.fillPath(shape, QColor(10, 8, 20))
        p.setClipPath(shape)
        main_h = self.height() - (82 if len(self.urls) > 1 else 0)
        area = QRect(0, 0, self.width(), main_h)

        def draw(img, opacity):
            if img is None:
                return
            # blurred-looking backdrop: the image stretched dim, then the full image fitted
            p.setOpacity(opacity * 0.25)
            p.drawImage(area, cover(img, max(1, area.width() // 8), max(1, area.height() // 8)))
            p.setOpacity(opacity)
            fit = img.scaled(area.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawImage(area.center() - QPoint(fit.width() // 2, fit.height() // 2), fit)
            p.setOpacity(1.0)

        if self._fade < 1.0 and self._prev_img is not None:
            draw(self._prev_img, 1.0 - self._fade)
        cur = self._image(self.index)
        if cur is None:
            p.setPen(QColor(T.DIM))
            p.setFont(QFont(self.ctx.mono_font, 11))
            if not self.urls:
                msg = "// NO IMAGERY PUBLISHED BY THE AUTHOR"
            elif self.urls[self.index] in self.ctx.images.failed:
                msg = "// IMAGE UNAVAILABLE"
            else:
                msg = "// LOADING IMAGERY ..."
            p.drawText(area, Qt.AlignCenter, msg)
        draw(cur, self._fade)

        # HUD corners
        p.setPen(QPen(T.qcolor(T.CYAN, 200), 2))
        L = 22
        for (x, y, dx, dy) in ((14, 14, 1, 1), (area.width() - 14, 14, -1, 1),
                               (14, main_h - 14, 1, -1), (area.width() - 14, main_h - 14, -1, -1)):
            p.drawLine(x, y, x + dx * L, y)
            p.drawLine(x, y, x, y + dy * L)
        if len(self.urls) > 1:
            p.setFont(QFont(self.ctx.mono_font, 9))
            p.setPen(QColor(T.CYAN))
            p.drawText(QRect(0, 18, area.width() - 26, 20), Qt.AlignRight,
                       f"IMG {self.index + 1:02d}/{len(self.urls):02d}")
            p.fillRect(QRect(0, main_h, self.width(), self.height() - main_h), QColor(7, 6, 13, 230))
            for i, tr in enumerate(self._thumb_rects()):
                img = self.ctx.images.get(self.urls[i])
                if img is not None:
                    p.drawImage(tr, cover(img, tr.width(), tr.height()))
                else:
                    p.fillRect(tr, QColor(T.PANEL_2))
                p.setPen(QPen(QColor(T.MAGENTA) if i == self.index else T.qcolor(T.LINE), 2))
                p.drawRect(tr)
        p.setClipping(False)
        p.setPen(QPen(T.qcolor(T.LINE), 1))
        p.drawPath(shape)


# ------------------------------------------------------------------ colour editor

class ColorEditor(QFrame):
    """Swatch + R/G/B sliders + hex field, all kept in sync."""

    changed = Signal(str)  # "#rrggbb"

    _CHANNELS = (("R", "#ff3860"), ("G", "#39ff88"), ("B", "#3d8bff"))

    def __init__(self, title: str, color: str, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self._sync = False
        self.swatch = QFrame()
        self.swatch.setFixedSize(56, 56)
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setFixedWidth(120)
        self.hex.setPlaceholderText("#rrggbb")
        self.hex.editingFinished.connect(self._from_hex)
        self.hex.textEdited.connect(lambda t: len(t.lstrip("#")) == 6 and self._from_hex())
        self.sliders: list[QSlider] = []
        self.values: list[QLabel] = []
        rows = []
        for name, col in self._CHANNELS:
            sl = QSlider(Qt.Horizontal)
            sl.setRange(0, 255)
            sl.setStyleSheet(f"QSlider::sub-page:horizontal {{ background: {col}; }}")
            sl.valueChanged.connect(self._from_sliders)
            val = label("0", "mono")
            val.setFixedWidth(34)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            tag = label(name, "specKey")
            tag.setFixedWidth(14)
            self.sliders.append(sl)
            self.values.append(val)
            rows.append(hbox(tag, sl, val, spacing=10))
        head = hbox(self.swatch, vbox(label(title, "h2"), hbox(label("HEX", "specKey"), self.hex, None),
                                      spacing=6), None, spacing=14)
        self.setLayout(vbox(head, *rows, margins=(16, 14, 16, 14), spacing=8))
        self.set_color(color, emit=False)

    def color(self) -> str:
        return QColor(*[s.value() for s in self.sliders]).name()

    def set_color(self, color: str, emit: bool = True):
        c = QColor(color)
        if not c.isValid():
            return
        self._sync = True
        for sl, v in zip(self.sliders, (c.red(), c.green(), c.blue())):
            sl.setValue(v)
        self._sync = False
        self._show(emit)

    def _from_sliders(self):
        if not self._sync:
            self._show(True)

    def _from_hex(self):
        t = self.hex.text().strip()
        t = t if t.startswith("#") else "#" + t
        if QColor.isValidColorName(t) and len(t) == 7:
            self.set_color(t)
        else:
            self.hex.setText(self.color())

    def _show(self, emit: bool):
        col = self.color()
        for sl, val in zip(self.sliders, self.values):
            val.setText(str(sl.value()))
        if self.hex.text().lower() != col:
            self.hex.setText(col)
        self.swatch.setStyleSheet(f"background: {col}; border: 1px solid {T.LINE};")
        if emit:
            self.changed.emit(col)


# ------------------------------------------------------------------ pages

class FadeStack(QStackedWidget):
    """Stacked widget that fades + slides the incoming page in."""

    def slide_to(self, w: QWidget):
        if self.currentWidget() is w:
            return
        self.setCurrentWidget(w)
        eff = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(eff)
        a = QPropertyAnimation(eff, b"opacity", w)
        a.setDuration(260)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.finished.connect(lambda: w.setGraphicsEffect(None))
        a.start(QPropertyAnimation.DeleteWhenStopped)


def hline() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {T.LINE};")
    return f


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    l = QLabel(text)
    if name:
        l.setObjectName(name)
    l.setWordWrap(wrap)
    return l


def vbox(*widgets, margins=(0, 0, 0, 0), spacing=8) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, int):
            lay.addSpacing(w)
        elif w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def hbox(*widgets, margins=(0, 0, 0, 0), spacing=8) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, int):
            lay.addSpacing(w)
        elif w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay
