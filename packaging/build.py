"""Build a standalone NOVA app with PyInstaller.

    python packaging/build.py

Output: dist/NOVA/ (a folder app). On Windows, packaging/nova.iss then turns it into Setup.exe;
on Linux, packaging/install-linux.sh installs it with a menu entry.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "packaging" / "assets"


def render_icons():
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])
    sys.path.insert(0, str(ROOT))
    from nova.ui.icon import make_icon

    ASSETS.mkdir(parents=True, exist_ok=True)
    make_icon(256).save(str(ASSETS / "nova.png"))
    make_icon(256).save(str(ASSETS / "nova.ico"))
    del app


def main():
    render_icons()
    icon = ASSETS / ("nova.ico" if sys.platform.startswith("win") else "nova.png")
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", "NOVA", "--icon", str(icon),
        "--collect-submodules", "py7zr",
        "--exclude-module", "PySide6.QtWebEngineCore", "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.QtQuick", "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.QtMultimedia", "--exclude-module", "PySide6.QtCharts",
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"),
        str(ROOT / "packaging" / "launch.py"),
    ], cwd=ROOT)
    if sys.platform.startswith("linux"):
        bundle_xcb_cursor(ROOT / "dist" / "NOVA" / "_internal")
    print("\nBuilt:", ROOT / "dist" / "NOVA")


def bundle_xcb_cursor(internal: Path):
    """Qt's X11 plugin needs libxcb-cursor.so.0, which many distros don't install by default."""
    import shutil

    out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "libxcb-cursor.so.0" in line and "=>" in line:
            shutil.copy2(line.split("=>")[1].strip(), internal / "libxcb-cursor.so.0")
            print("Bundled libxcb-cursor.so.0")
            return
    print("WARNING: libxcb-cursor.so.0 not found; the build won't start on X11 machines without it.\n"
          "         Install it first (Debian/Ubuntu: sudo apt install libxcb-cursor0) and rebuild.")


if __name__ == "__main__":
    main()
