"""Minimal GitHub client: REST search/releases plus raw file fetches, with an on-disk cache."""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .config import cache_dir

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
USER_AGENT = "NOVA-Mod-Hub/1.0 (+https://github.com)"

HOUR = 3600


class _DropAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """API asset downloads redirect to a signed storage URL that rejects a second credential."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.remove_header("Authorization")
        return new


_NO_AUTH_REDIRECTS = urllib.request.build_opener(_DropAuthOnRedirect)


class RateLimited(Exception):
    def __init__(self, reset_at: float):
        self.reset_at = reset_at
        mins = max(1, int((reset_at - time.time()) / 60) + 1)
        super().__init__(f"GitHub rate limit hit - try again in ~{mins} min, "
                         "or add a personal access token in Settings.")


class NotFound(Exception):
    pass


class GitHub:
    def __init__(self, token: str = ""):
        self.token = token
        self._dir = cache_dir() / "http"
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._search_gate = 0.0  # enforces spacing between search calls
        self.remaining: int | None = None

    # ------------------------------------------------------------ plumbing
    def _cache_path(self, url: str) -> Path:
        return self._dir / (hashlib.sha1(url.encode()).hexdigest() + ".bin")

    def get_bytes(self, url: str, ttl: float = 6 * HOUR, accept: str | None = None,
                  api: bool = False, headers: dict | None = None, body: bytes | None = None,
                  cache: bool = True) -> bytes:
        path = self._cache_path(url + (accept or "") + (body or b"").decode("utf-8", "replace"))
        if not cache:
            path = self._dir / "nocache.tmp"
            path.unlink(missing_ok=True)
        elif path.exists() and time.time() - path.stat().st_mtime < ttl:
            return path.read_bytes()
        headers = {"User-Agent": USER_AGENT, **(headers or {})}
        if accept:
            headers["Accept"] = accept
        if api:
            headers.setdefault("Accept", "application/vnd.github+json")
            headers["X-GitHub-Api-Version"] = "2022-11-28"
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers, data=body)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                rem = resp.headers.get("X-RateLimit-Remaining")
                if rem is not None:
                    self.remaining = int(rem)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(url) from None
            if api and e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0":
                if path.exists():  # stale cache beats nothing
                    return path.read_bytes()
                raise RateLimited(float(e.headers.get("X-RateLimit-Reset", time.time() + 60))) from None
            if path.exists():
                return path.read_bytes()
            raise
        except (urllib.error.URLError, TimeoutError):
            if path.exists():
                return path.read_bytes()
            raise
        if cache:
            path.write_bytes(data)
        return data

    def get_json(self, url: str, ttl: float = 6 * HOUR):
        return json.loads(self.get_bytes(url, ttl=ttl, api=url.startswith(API)))

    def post_json(self, url: str, payload: dict, ttl: float = 6 * HOUR, form: bool = False):
        """POST a JSON (or form-encoded) body; responses are cached like GETs."""
        if form:
            body = urllib.parse.urlencode(payload).encode()
            ctype = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(payload, sort_keys=True).encode()
            ctype = "application/json"
        return json.loads(self.get_bytes(url, ttl=ttl, body=body,
                                         headers={"Content-Type": ctype, "Accept": "application/json"}))

    # ------------------------------------------------------------ endpoints
    def search_repos(self, query: str, pages: int = 3, ttl: float = 6 * HOUR) -> list[dict]:
        out: list[dict] = []
        for page in range(1, pages + 1):
            url = (f"{API}/search/repositories?q={urllib.parse.quote(query)}"
                   f"&per_page=100&page={page}&sort=updated")
            path = self._cache_path(url)
            fresh = path.exists() and time.time() - path.stat().st_mtime < ttl
            if not fresh:
                # unauthenticated search is limited to 10 calls/minute
                with self._lock:
                    gap = 2.0 if self.token else 6.5
                    wait = self._search_gate - time.time()
                    if wait > 0:
                        time.sleep(wait)
                    self._search_gate = time.time() + gap
            data = self.get_json(url, ttl=ttl)
            items = data.get("items", [])
            out.extend(items)
            if len(items) < 100:
                break
        return out

    def releases(self, owner: str, repo: str) -> list[dict]:
        try:
            return self.get_json(f"{API}/repos/{owner}/{repo}/releases?per_page=30", ttl=2 * HOUR)
        except NotFound:
            return []

    def readme(self, owner: str, repo: str, branch: str) -> str:
        """Fetch README through raw.githubusercontent (does not use API quota)."""
        for name in ("README.md", "readme.md", "Readme.md", "README.MD", "README", "README.txt"):
            try:
                return self.get_bytes(f"{RAW}/{owner}/{repo}/{branch}/{name}", ttl=24 * HOUR) \
                    .decode("utf-8", errors="replace")
            except NotFound:
                continue
            except urllib.error.URLError:
                break
        return ""

    def download(self, url: str, dest: Path, progress=None) -> Path:
        if url.startswith("file://") or Path(url).is_absolute():
            src = Path(urllib.request.url2pathname(urllib.parse.urlparse(url).path)) \
                if url.startswith("file://") else Path(url)
            total = src.stat().st_size
            with open(src, "rb") as fh, open(dest, "wb") as out:
                done = 0
                while chunk := fh.read(1024 * 1024):
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
            return dest
        headers = {"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
        if self.token and url.startswith(API):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers)
        with _NO_AUTH_REDIRECTS.open(req, timeout=60) as resp, open(dest, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        return dest
