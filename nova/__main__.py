"""Entry point: python -m nova"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from .config import APP_TITLE


def configure(app: QApplication) -> tuple[str, str]:
    """Apply style, palette and icon; returns the (display, mono) font families."""
    from .config import JsonStore
    from .ui import theme
    from .ui.icon import make_icon

    saved = JsonStore("settings.json").data.get("theme") or {}
    if saved.get("primary") and saved.get("accent"):
        theme.set_colors(saved["primary"], saved["accent"])

    app.setApplicationName("NOVA")
    app.setApplicationDisplayName(APP_TITLE)
    app.setDesktopFileName("nova-mod-hub")
    app.setStyle("Fusion")
    display, mono = theme.pick_fonts()
    app.setStyleSheet(theme.stylesheet(display, mono))
    pal = app.palette()
    pal.setColor(QPalette.Link, QColor(theme.CYAN))
    pal.setColor(QPalette.LinkVisited, QColor(theme.MAGENTA))
    pal.setColor(QPalette.Window, QColor(theme.BG))
    pal.setColor(QPalette.Base, QColor(theme.PANEL))
    pal.setColor(QPalette.Text, QColor(theme.TEXT))
    pal.setColor(QPalette.WindowText, QColor(theme.TEXT))
    pal.setColor(QPalette.ButtonText, QColor(theme.TEXT))
    pal.setColor(QPalette.Button, QColor(theme.PANEL_2))
    app.setPalette(pal)
    app.setWindowIcon(QIcon(make_icon()))
    return display, mono


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    display, mono = configure(app)

    from .ui.main_window import MainWindow

    win = MainWindow(display, mono)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
