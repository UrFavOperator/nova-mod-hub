"""Background jobs and an image loader that never blocks the UI thread."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage

from ..catalog import Mod, readme_images
from ..github import GitHub

_POOL = QThreadPool.globalInstance()
_POOL.setMaxThreadCount(max(4, _POOL.maxThreadCount()))


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str, int, int)


class Task(QRunnable):
    """Run fn(*args, progress=cb) on the pool; connect to .signals before start()."""

    def __init__(self, fn, *args, with_progress: bool = False, quiet: bool = False):
        super().__init__()
        self.fn, self.args, self.with_progress, self.quiet = fn, args, with_progress, quiet
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self):
        try:
            if self.with_progress:
                res = self.fn(*self.args, progress=lambda m, d, t: self.signals.progress.emit(m, d, t))
            else:
                res = self.fn(*self.args)
        except Exception as e:  # surface every failure to the UI
            if not self.quiet:
                traceback.print_exc()
            self.signals.failed.emit(str(e) or e.__class__.__name__)
        else:
            self.signals.done.emit(res)


_alive: set = set()


def run_task(fn, *args, on_done=None, on_fail=None, on_progress=None) -> Task:
    t = Task(fn, *args, with_progress=on_progress is not None)
    sig = t.signals
    _alive.add(sig)  # keep signal object alive until delivery
    if on_done:
        sig.done.connect(on_done)
    if on_fail:
        sig.failed.connect(on_fail)
    if on_progress:
        sig.progress.connect(on_progress)
    sig.done.connect(lambda *_: _alive.discard(sig))
    sig.failed.connect(lambda *_: _alive.discard(sig))
    _POOL.start(t)
    return t


class ImageLoader(QObject):
    """Fetches images (disk-cached through GitHub client) and resolves card thumbnails."""

    loaded = Signal(str)  # url
    thumb_resolved = Signal(str)  # mod id

    def __init__(self, gh: GitHub, max_width: int = 900):
        super().__init__()
        self.gh = gh
        self.max_width = max_width
        self.images: dict[str, QImage] = {}
        self.failed: set[str] = set()
        self._pending: set[str] = set()
        self.thumbs: dict[str, str] = {}  # mod id -> url
        self._thumb_pending: set[str] = set()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(6)

    def get(self, url: str) -> QImage | None:
        if not url:
            return None
        img = self.images.get(url)
        if img is not None or url in self.failed or url in self._pending:
            return img
        self._pending.add(url)
        t = Task(self._fetch, url, quiet=True)
        t.signals.done.connect(self._on_loaded)
        t.signals.failed.connect(lambda _e, u=url: (self._pending.discard(u), self.failed.add(u)))
        _alive.add(t.signals)
        self.pool.start(t)
        return None

    def _fetch(self, url: str):
        data = self.gh.get_bytes(url, ttl=7 * 24 * 3600)
        img = QImage()
        if not img.loadFromData(data):
            raise ValueError("not an image")
        if img.width() > self.max_width:
            img = img.scaledToWidth(self.max_width, Qt.SmoothTransformation)
        return url, img

    def _on_loaded(self, res):
        url, img = res
        self._pending.discard(url)
        self.images[url] = img
        self.loaded.emit(url)

    def thumb_url(self, mod: Mod) -> str:
        """Best card image: registry image, else first README image ("" = draw category art)."""
        if mod.image:
            if "steamusercontent.com/ugc/" in mod.image and "?" not in mod.image:
                return mod.image + "?imw=544&ima=fit"  # Steam resizes server-side
            return mod.image
        if mod.source != "github":
            return ""
        if mod.id in self.thumbs:
            return self.thumbs[mod.id]
        if mod.id not in self._thumb_pending:
            self._thumb_pending.add(mod.id)
            t = Task(self._resolve_thumb, mod, quiet=True)
            t.signals.done.connect(self._on_thumb)
            _alive.add(t.signals)
            self.pool.start(t)
        return ""

    def _resolve_thumb(self, mod: Mod):
        try:
            imgs = readme_images(self.gh.readme(mod.owner, mod.repo, mod.branch), mod)
        except Exception:
            imgs = []
        gifs_last = sorted(imgs, key=lambda u: u.lower().endswith(".gif"))
        return mod.id, (gifs_last[0] if gifs_last else "")

    def _on_thumb(self, res):
        mid, url = res
        self._thumb_pending.discard(mid)
        self.thumbs[mid] = url
        self.thumb_resolved.emit(mid)
