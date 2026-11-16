"""Entry point: python -m nova"""
import getpass
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtNetwork import QLocalServer, QLocalSocket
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


def _server_name() -> str:
    return f"nova-mod-hub-{getpass.getuser()}"


def _forward(message: str) -> bool:
    """Hand a nova:// link (or a plain "show") to a NOVA that's already running."""
    sock = QLocalSocket()
    sock.connectToServer(_server_name())
    if not sock.waitForConnected(400):
        return False
    sock.write(message.encode("utf-8"))
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def _listen(win) -> QLocalServer:
    server = QLocalServer(win)
    QLocalServer.removeServer(_server_name())  # stale socket from a crash
    server.listen(_server_name())

    def accept():
        sock = server.nextPendingConnection()
        buf = bytearray()
        sock.readyRead.connect(lambda: buf.extend(bytes(sock.readAll())))
        sock.disconnected.connect(lambda: (buf.extend(bytes(sock.readAll())), sock.deleteLater(),
                                           win.handle_link(buf.decode("utf-8", "replace"))))

    server.newConnection.connect(accept)
    return server


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    link = next((a for a in sys.argv[1:] if a.startswith("nova://")), "")
    if _forward(link or "show"):
        return 0
    display, mono = configure(app)

    from .ui.main_window import MainWindow

    win = MainWindow(display, mono)
    win.show()
    _listen(win)
    if link:
        QTimer.singleShot(300, lambda: win.handle_link(link))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
