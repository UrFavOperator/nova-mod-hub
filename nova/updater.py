"""Self-update: find a newer NOVA release on GitHub, download this platform's package, swap it in, restart."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from .config import APP_VERSION, IS_WINDOWS, NOVA_REPO, cache_dir
from .github import API, GitHub, NotFound


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", v.split("-")[0])[:3]) or (0,)


def latest_release(gh: GitHub) -> dict:
    try:
        return gh.get_json(f"{API}/repos/{NOVA_REPO}/releases/latest", ttl=600)
    except NotFound:
        raise UpdateError("GitHub can't find NOVA's releases. The NOVA repo is private, so the GitHub token in "
                          f"Settings needs read access to {NOVA_REPO}.") from None


def is_newer(release: dict) -> bool:
    return parse_version(release.get("tag_name", "")) > parse_version(APP_VERSION)


def install_dir() -> Path | None:
    """Folder of the running packaged app, or None when running from source."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def asset_for_platform(release: dict) -> dict:
    want = (lambda n: n.startswith("NOVA-Setup") and n.endswith(".exe")) if IS_WINDOWS else \
        (lambda n: n == "NOVA-linux-x64.tar.gz")
    for a in release.get("assets", []):
        if want(a.get("name", "")):
            return a
    raise UpdateError(f"Release {release.get('tag_name')} has no download for this platform.")


def download(gh: GitHub, release: dict, progress=None) -> Path:
    if install_dir() is None:
        raise UpdateError("NOVA is running from source — update with git pull instead.")
    asset = asset_for_platform(release)
    folder = cache_dir() / "update"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    dest = folder / asset["name"]
    # the API asset URL works for private repos (with the token); browser_download_url doesn't
    gh.download(asset["url"], dest, lambda d, t: progress and progress(f"Downloading {asset['name']}", d, t))
    if asset.get("size") and dest.stat().st_size != asset["size"]:
        raise UpdateError("The download was incomplete — try again.")
    if not IS_WINDOWS:
        if progress:
            progress("Unpacking", 0, 0)
        with tarfile.open(dest) as tar:
            tar.extractall(folder / "new", filter="data")
        if not (folder / "new" / "dist" / "NOVA" / "NOVA").exists():
            raise UpdateError("The downloaded package doesn't contain NOVA.")
    return dest


def apply(package: Path) -> None:
    """Start the swap-and-relaunch helper. The caller must quit NOVA right after this returns."""
    if IS_WINDOWS:
        # the installer reuses the previous install folder; nova.iss relaunches NOVA after a silent install
        subprocess.Popen([str(package), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"],
                         close_fds=True)
        return
    dest = install_dir()
    new = package.parent / "new" / "dist" / "NOVA"
    script = package.parent / "swap.sh"
    script.write_text(f"""#!/bin/sh
# wait for the running NOVA to exit, swap in the new build (rolling back on failure), relaunch
while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.3; done
DEST={shlex.quote(str(dest))}
rm -rf "$DEST.old"
if mv "$DEST" "$DEST.old" && cp -r {shlex.quote(str(new))} "$DEST"; then
    rm -rf "$DEST.old"
else
    rm -rf "$DEST"; mv "$DEST.old" "$DEST"
fi
exec "$DEST/NOVA"
""")
    subprocess.Popen(["/bin/sh", str(script)], start_new_session=True, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
