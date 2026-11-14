"""Procedurally drawn app icon (the NOVA wordmark), so no binary assets are needed."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF

from . import theme as T


def make_icon(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    s = float(size)
    edge = s * 0.03
    cut = s * 0.18
    tile = QPolygonF([QPointF(cut, edge), QPointF(s - edge, edge), QPointF(s - edge, s - cut),
                      QPointF(s - cut, s - edge), QPointF(edge, s - edge), QPointF(edge, cut)])
    bg = QLinearGradient(0, 0, s, s)
    bg.setColorAt(0, QColor("#120a24"))
    bg.setColorAt(1, QColor(T.BG))
    p.setBrush(bg)
    p.setPen(QPen(QColor(T.CYAN), s * 0.03))
    p.drawPolygon(tile)

    # wordmark sized to fill the tile width
    font = QFont("Sans", 10, QFont.Black)
    font.setLetterSpacing(QFont.PercentageSpacing, 104)
    target = s * 0.76
    font.setPointSizeF(10 * target / QFontMetricsF(font).horizontalAdvance("NOVA"))
    p.setFont(font)
    box = QRectF(0, 0, s, s * 0.9)
    off = s * 0.022
    p.setPen(T.qcolor(T.MAGENTA, 220))
    p.drawText(box.translated(off, off), Qt.AlignCenter, "NOVA")
    p.setPen(QColor(T.CYAN))
    p.drawText(box, Qt.AlignCenter, "NOVA")

    # underline bar, echoing the sidebar's neon accents
    bar_y = s * 0.66
    p.setPen(QPen(QColor(T.MAGENTA), s * 0.025))
    p.drawLine(QPointF(s * 0.2, bar_y), QPointF(s * 0.8, bar_y))
    p.end()
    return pm
