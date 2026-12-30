"""Cyberpunk palette and the application stylesheet."""
from PySide6.QtGui import QColor, QFont, QFontDatabase

BG = "#07060d"
PANEL = "#0e0c19"
PANEL_2 = "#151227"
LINE = "#2a2450"
CYAN = "#00f0ff"
MAGENTA = "#ff2bd6"
YELLOW = "#f5ff3b"
GREEN = "#39ff88"
RED = "#ff3860"
TEXT = "#e8e6ff"
DIM = "#8a86b0"

CATEGORY_COLORS = {
    "planes": "#00f0ff",
    "ships": "#4da6ff",
    "maps": "#39ff88",
    "missions": "#f5ff3b",
    "weapons": "#ff3860",
    "gameplay": "#a879ff",
    "singleplayer": "#ff6b35",
    "sandbox": "#ff9f1c",
    "toys": "#ff2bd6",
    "tools": "#7d8bff",
    "liveries": "#ffb3f0",
}


SOURCE_COLORS = {"nexus": "#f7a440", "workshop": "#66c0f4", "local": DIM}


def set_colors(primary: str, accent: str) -> None:
    """Swap the two theme colours (CYAN = primary, MAGENTA = accent) everywhere they're read."""
    global CYAN, MAGENTA
    CYAN, MAGENTA = QColor(primary).name(), QColor(accent).name()


def rgba(hex_: str, a: float) -> str:
    c = QColor(hex_)
    return f"rgba({c.red()},{c.green()},{c.blue()},{a})"


def lighter(hex_: str) -> str:
    return QColor(hex_).lighter(135).name()


def on(hex_: str) -> str:
    """Readable text colour on top of a filled `hex_` background."""
    c = QColor(hex_)
    lum = 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
    return "#04121a" if lum > 0.45 else "#ffffff"


def qcolor(hex_: str, alpha: int = 255) -> QColor:
    c = QColor(hex_)
    c.setAlpha(alpha)
    return c


def pick_fonts() -> tuple[str, str]:
    """Display + mono families that exist on this machine (Windows and Linux)."""
    fams = set(QFontDatabase.families())
    display = next((f for f in ("Orbitron", "Rajdhani", "Bahnschrift", "Segoe UI", "Noto Sans",
                                "Ubuntu", "DejaVu Sans") if f in fams), QFont().family())
    mono = next((f for f in ("JetBrains Mono", "Cascadia Mono", "Consolas", "Fira Code",
                             "Ubuntu Mono", "DejaVu Sans Mono", "Noto Sans Mono") if f in fams), "monospace")
    return display, mono


def stylesheet(display: str, mono: str) -> str:
    return f"""
* {{ font-family: "{display}"; color: {TEXT}; outline: none; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {CYAN}; padding: 6px; }}

/* ---- sidebar ---- */
QFrame#sidebar {{ background: rgba(14,12,25,0.92); border-right: 1px solid {LINE}; }}
QPushButton#nav {{
    text-align: left; padding: 12px 18px; border: none; border-left: 3px solid transparent;
    font-size: 13px; font-weight: 600; letter-spacing: 3px; color: {DIM}; background: transparent;
}}
QPushButton#nav:hover {{ color: {TEXT}; background: {rgba(CYAN, 0.06)}; }}
QPushButton#nav:checked {{ color: {CYAN}; border-left: 3px solid {CYAN};
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {rgba(CYAN, 0.18)}, stop:1 {rgba(CYAN, 0)}); }}
QLabel#sideStatus {{ color: {DIM}; font-family: "{mono}"; font-size: 11px; }}

/* ---- headings ---- */
QLabel#h1 {{ font-size: 26px; font-weight: 800; letter-spacing: 6px; color: {TEXT}; }}
QLabel#h2 {{ font-size: 13px; font-weight: 700; letter-spacing: 4px; color: {CYAN}; }}
QLabel#sub {{ color: {DIM}; font-family: "{mono}"; font-size: 12px; }}
QLabel#mono {{ font-family: "{mono}"; font-size: 12px; color: {DIM}; }}
QLabel#link {{ font-family: "{mono}"; font-size: 12px; }}
QLabel#title {{ font-size: 30px; font-weight: 800; letter-spacing: 2px; }}

/* ---- inputs ---- */
QLineEdit, QComboBox, QPlainTextEdit, QSpinBox {{
    background: {PANEL}; border: 1px solid {LINE}; border-radius: 0; padding: 9px 12px;
    font-family: "{mono}"; font-size: 13px; selection-background-color: {MAGENTA};
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {CYAN}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: none; border-left: 5px solid transparent; border-right: 5px solid transparent;
    border-top: 6px solid {CYAN}; margin-right: 10px; }}
QComboBox QAbstractItemView {{ background: {PANEL_2}; border: 1px solid {CYAN};
    selection-background-color: {rgba(CYAN, 0.25)}; padding: 4px; }}
QCheckBox {{ spacing: 10px; font-size: 13px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {CYAN}; background: {PANEL}; }}
QCheckBox::indicator:checked {{ background: {CYAN}; }}

/* ---- buttons ---- */
QPushButton {{
    background: {PANEL_2}; border: 1px solid {LINE}; padding: 9px 18px; font-size: 12px;
    font-weight: 700; letter-spacing: 2px;
}}
QPushButton:hover {{ border-color: {CYAN}; color: {CYAN}; }}
QPushButton:pressed {{ background: {rgba(CYAN, 0.15)}; }}
QPushButton:disabled {{ color: #4a4766; border-color: #1d1a33; }}
QPushButton#primary {{ background: {CYAN}; color: {on(CYAN)}; border: 1px solid {CYAN}; }}
QPushButton#primary:hover {{ background: {lighter(CYAN)}; color: {on(CYAN)}; }}
QPushButton#danger {{ color: {RED}; border-color: rgba(255,56,96,0.6); }}
QPushButton#danger:hover {{ background: rgba(255,56,96,0.15); color: #ff7894; border-color: {RED}; }}
QPushButton#fav {{ color: {MAGENTA}; border-color: {rgba(MAGENTA, 0.5)}; }}
QPushButton#fav:hover {{ background: {rgba(MAGENTA, 0.12)}; border-color: {MAGENTA}; }}
QPushButton#fav:checked {{ background: {MAGENTA}; color: {on(MAGENTA)}; border-color: {MAGENTA}; }}
QPushButton#chip {{
    padding: 6px 10px; font-size: 11px; letter-spacing: 2px; color: {DIM}; background: transparent;
    border: 1px solid {LINE};
}}
QPushButton#chip:hover {{ color: {TEXT}; border-color: {MAGENTA}; }}
QPushButton#chip:checked {{ color: {on(MAGENTA)}; background: {MAGENTA}; border-color: {MAGENTA}; }}

/* ---- panels ---- */
QFrame#panel {{ background: rgba(14,12,25,0.85); border: 1px solid {LINE}; }}
QFrame#specTile {{ background: rgba(21,18,39,0.9); border-left: 2px solid {CYAN}; }}
QLabel#specKey {{ font-family: "{mono}"; font-size: 10px; letter-spacing: 2px; color: {DIM}; }}
QLabel#specVal {{ font-size: 14px; font-weight: 700; color: {TEXT}; }}
QLabel#badge {{ font-family: "{mono}"; font-size: 10px; letter-spacing: 2px; padding: 3px 8px;
    border: 1px solid {LINE}; color: {DIM}; }}
QTextBrowser {{ background: transparent; border: none; font-size: 14px; line-height: 150%; }}

/* ---- list / scroll ---- */
QListView {{ background: transparent; border: none; }}
QListWidget {{ background: transparent; border: none; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: {CYAN}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {LINE}; min-width: 40px; }}
QScrollBar::handle:horizontal:hover {{ background: {CYAN}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; height: 0; width: 0; }}

/* ---- status bar ---- */
QFrame#statusbar {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
QProgressBar {{ background: {PANEL_2}; border: 1px solid {LINE}; height: 8px; text-align: center; font-size: 1px; color: transparent; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {MAGENTA}, stop:1 {CYAN}); }}

QMessageBox, QDialog {{ background: {PANEL}; }}
QMessageBox QLabel {{ font-size: 13px; }}
QMenu {{ background: {PANEL_2}; border: 1px solid {CYAN}; padding: 4px; }}
QMenu::item {{ padding: 6px 20px; font-family: "{mono}"; }}
QMenu::item:selected {{ background: {rgba(CYAN, 0.2)}; color: {CYAN}; }}

/* ---- sliders (theme colour editor) ---- */
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {CYAN}; }}
QSlider::handle:horizontal {{ width: 12px; margin: -6px 0; background: {TEXT}; border: 1px solid {BG}; }}

/* ---- launch button / plane list ---- */
QPushButton#launch {{
    margin: 0 14px; padding: 14px 12px; font-size: 14px; letter-spacing: 4px; color: {on(CYAN)};
    border: 1px solid {CYAN};
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {CYAN}, stop:1 {MAGENTA});
}}
QPushButton#launch:hover {{ color: {on(CYAN)}; border-color: {TEXT};
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {lighter(CYAN)}, stop:1 {lighter(MAGENTA)}); }}
QPushButton#launch:disabled {{ background: {PANEL_2}; color: {DIM}; border-color: {LINE}; }}
QPushButton#invite {{ margin: 8px 14px 0 14px; padding: 9px 12px; letter-spacing: 2px; color: {MAGENTA};
    border: 1px solid {rgba(MAGENTA, 0.55)}; background: {rgba(MAGENTA, 0.06)}; }}
QPushButton#invite:hover {{ border-color: {MAGENTA}; background: {rgba(MAGENTA, 0.16)}; }}
QLineEdit#code {{ font-family: "{mono}"; font-size: 17px; letter-spacing: 2px; color: {CYAN}; padding: 10px; }}
QListWidget#planes {{ background: rgba(14,12,25,0.85); border: 1px solid {LINE}; padding: 4px;
    font-family: "{mono}"; font-size: 12px; }}
QListWidget#planes::item {{ padding: 8px 10px; color: {DIM}; border-left: 2px solid transparent; }}
QListWidget#planes::item:hover {{ color: {TEXT}; background: {rgba(CYAN, 0.06)}; }}
QListWidget#planes::item:selected {{ color: {CYAN}; border-left: 2px solid {CYAN};
    background: {rgba(CYAN, 0.14)}; }}
"""
