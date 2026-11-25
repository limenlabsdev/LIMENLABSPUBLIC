"""Minimal read-only client for the public Yak package server.

Used only when ``ghx-deps --yak`` is given. Two endpoints are read:

* ``GET /search?q=guid:<plug-in id>``: packages whose manifest declares that
  plug-in Id (``yak build`` writes ``guid:<id>`` keywords).
* ``GET /versions/<package>``: every published version with its
  distributions (``rhino_version`` such as ``rh9_0``, and ``platform``).

The Yak HTTP API is not documented, so every response is checked against the
shape this module expects; anything else raises :class:`YakLookupError`
rather than being guessed at. All HTTP goes through an injectable ``opener``
so tests never touch the network. Nothing is sent except the URL itself (the
plug-in Id or package name) and a User-Agent; no token is read or sent.

Transport rules: network and HTTP-protocol errors are retried, then reported;
bodies over 8 MiB, undecodable or too deeply nested JSON fail at once; a redirect
is followed only to the same scheme and host; only responses that pass the shape
check are cached, and cached data is checked again when it is read.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from . import __version__

DEFAULT_SOURCE = "https://yak.rhino3d.com"
USER_AGENT = f"ghx-deps/{__version__} (+https://github.com/limenlabsdev/LIMENLABSPUBLIC)"
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

MAX_BODY = 8 * 1024 * 1024  # bytes; ~75x the largest /versions body measured (110,680 bytes)

# opener(url, headers, timeout) -> (HTTP status, body bytes). May raise OSError/TimeoutError,
# http.client.HTTPException, or YakLookupError (refused redirect).
Opener = Callable[[str, dict, float], tuple]


class YakLookupError(Exception):
    """A lookup could not be completed (network, server error, bad response, offline miss)."""


class _SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects to the same scheme and host only; refuse others with YakLookupError."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if new.scheme != old.scheme:
            raise YakLookupError(f"redirected from {old.scheme} to {new.scheme or '?'} ({new.netloc}); not followed")
        if new.netloc.lower() != old.netloc.lower():
            raise YakLookupError(f"redirected to another host ({new.netloc}); not followed")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read_capped(resp) -> bytes:
    """Read at most MAX_BODY + 1 bytes. ``read(n)`` returns a short body silently instead of
    raising IncompleteRead, so a body shorter than its Content-Length is raised here."""
    body = resp.read(MAX_BODY + 1)
    try:
        expected = int(resp.headers.get("Content-Length", ""))
    except (TypeError, ValueError, AttributeError):
        return body
    if len(body) < expected and len(body) <= MAX_BODY:
        raise http.client.IncompleteRead(body, expected - len(body))
    return body


def urllib_opener(url: str, headers: dict, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(_SameOriginRedirects())
    try:
        with opener.open(req, timeout=timeout) as resp:  # noqa: S310 (scheme checked by the CLI)
            return resp.status, _read_capped(resp)
    except urllib.error.HTTPError as exc:
        return exc.code, _read_capped(exc) if exc.fp else b""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class YakClient:
    """Cached, rate-limited, retrying reads from one Yak server.

    Each URL is fetched at most once per client (i.e. per run). With
    ``cache_dir``, successful responses are stored on disk as JSON with the
    request URL and ``fetched_at`` (UTC) and reused until ``max_age_hours``.
    With ``offline``, only the cache is read and a miss is a lookup failure.
    Failures are never cached.
    """

    TRIES = 3
    BACKOFF = (1.0, 2.0)
    MIN_INTERVAL = 0.25  # at most 4 requests per second

    def __init__(self, source: str = DEFAULT_SOURCE, cache_dir: str | Path | None = None,
                 max_age_hours: float = 24, offline: bool = False, opener: Opener | None = None,
                 timeout: float = 15.0):
        self.source = source.rstrip("/")
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.max_age = timedelta(hours=max_age_hours)
        self.offline = offline
        self.opener = opener or urllib_opener
        self.timeout = timeout
        self._memo: dict[str, object] = {}
        self._last_request = 0.0
        self.requests = 0

    # ---- public lookups ---------------------------------------------------------
    def search_guid(self, plugin_id: str) -> list[str]:
        """Names of packages declaring ``guid:<plugin_id>``. Raises ValueError for a non-GUID."""
        if not GUID_RE.match(plugin_id or ""):
            raise ValueError(f"not a GUID: {plugin_id!r}")
        url = f"{self.source}/search?q=" + urllib.parse.quote(f"guid:{plugin_id.lower()}", safe="")
        data = self._get(url, allow_404=False, validate=_check_search)
        names: list[str] = []
        for p in data:
            if p["name"] not in names:
                names.append(p["name"])
        return names

    def versions(self, package: str) -> list[dict] | None:
        """All versions of ``package``, or None if the server has no such package."""
        url = f"{self.source}/versions/" + urllib.parse.quote(package, safe="")
        data = self._get(url, allow_404=True, validate=lambda d: _check_versions(d, package))
        if data is None or data == []:
            return None
        return data

    def package_url(self, package: str) -> str:
        return f"{self.source}/packages/" + urllib.parse.quote(package, safe="")

    # ---- transport ------------------------------------------------------------------
    def _cache_path(self, url: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".json")

    def _read_cache(self, url: str, validate):
        path = self._cache_path(url)
        if path is None or not path.is_file():
            return False, None
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            fetched = datetime.strptime(doc["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if doc.get("url") != url:
                return False, None
        except (OSError, ValueError, KeyError, TypeError):
            return False, None
        if not self.offline and _utcnow() - fetched >= self.max_age:
            return False, None
        data = doc.get("data")
        try:
            validate(data)
        except YakLookupError:
            return False, None  # corrupted or foreign entry: a miss (offline: a lookup failure)
        return True, data

    def _write_cache(self, url: str, data) -> None:
        path = self._cache_path(url)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = {"url": url, "fetched_at": _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "data": data}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def _get(self, url: str, allow_404: bool, validate=lambda data: None):
        """Data for ``url``. ``validate(data)`` raises YakLookupError for a wrong shape; it runs
        on fresh and cached data alike, and only data that passes it is cached or memoised."""
        if url in self._memo:
            return self._memo[url]
        hit, data = self._read_cache(url, validate)
        if hit:
            self._memo[url] = data
            return data
        if self.offline:
            raise YakLookupError("not in the cache (offline mode)")
        data = self._fetch(url, allow_404)
        validate(data)
        self._write_cache(url, data)
        self._memo[url] = data
        return data

    def _fetch(self, url: str, allow_404: bool):
        last = "no attempt"
        for attempt in range(self.TRIES):
            if attempt:
                time.sleep(self.BACKOFF[min(attempt - 1, len(self.BACKOFF) - 1)])
            wait = self.MIN_INTERVAL - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            self.requests += 1
            try:
                status, body = self.opener(url, {"User-Agent": USER_AGENT, "Accept": "application/json"},
                                           self.timeout)
            except (OSError, http.client.HTTPException) as exc:  # URLError, timeouts, IncompleteRead, ...
                last = f"network error ({getattr(exc, 'reason', None) or type(exc).__name__}: {exc})"
                continue
            if status == 404 and allow_404:
                return None
            if 500 <= status < 600:
                last = f"server error (HTTP {status})"
                continue
            if status != 200:
                raise YakLookupError(f"unexpected HTTP {status} from {url}")
            if len(body) > MAX_BODY:
                raise YakLookupError(f"response from {url} is larger than 8 MiB")
            try:
                return json.loads(body.decode("utf-8"))
            except (ValueError, RecursionError):  # UnicodeDecodeError and JSONDecodeError are ValueErrors
                raise YakLookupError(f"response from {url} is not valid JSON") from None
        raise YakLookupError(f"{last} after {self.TRIES} tries")


def _check_search(data) -> None:
    if data is None:
        return
    if not isinstance(data, list) or not all(isinstance(p, dict) and isinstance(p.get("name"), str)
                                             and p["name"] for p in data):
        raise YakLookupError("unexpected response from /search (not a list of packages)")


def _check_versions(data, package: str) -> None:
    if data is None:
        return  # 404: no such package
    if not isinstance(data, list):
        raise YakLookupError(f"unexpected response from /versions/{package} (not a list)")
    for v in data:
        ok = (isinstance(v, dict) and isinstance(v.get("version"), str)
              and isinstance(v.get("distributions"), list)
              and all(isinstance(d, dict) and isinstance(d.get("rhino_version"), str)
                      and isinstance(d.get("platform"), str) for d in v["distributions"]))
        if not ok:
            raise YakLookupError(f"unexpected response from /versions/{package} (version entry shape)")
