"""YouTube search and on-the-fly audio stream resolution powered by yt-dlp.

Nothing is ever downloaded to disk: yt-dlp is only used to *look up* metadata and the
direct audio URL. The audio bytes are proxied to the browser by the streaming endpoint.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import os
import shutil
import sys
import tempfile
import sysconfig
import logging
import re
from pathlib import Path
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import yt_dlp

from app.db import format_duration

log = logging.getLogger("wavetube.youtube")

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
STREAM_TTL_SECONDS = 20 * 60  # resolved URLs are cached for 20 minutes
SEARCH_TTL_SECONDS = 5 * 60

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def clean_error(exc: object) -> str:
    """Turn a yt-dlp error into a short, readable message."""
    msg = ANSI_RE.sub("", str(exc))
    if "ERROR:" in msg:
        msg = msg.split("ERROR:", 1)[1]
    msg = msg.strip()
    if msg.startswith("[youtube]"):
        parts = msg.split(":", 1)
        msg = parts[1].strip() if len(parts) > 1 else msg
    return msg or "Unknown YouTube error"


class YouTubeError(Exception):
    """Raised when yt-dlp cannot search or resolve a video."""


def is_valid_video_id(video_id: str) -> bool:
    return bool(VIDEO_ID_RE.match(video_id or ""))


def _thumbnail(video_id: str, thumbs: Any = None) -> str:
    # i.ytimg hqdefault always exists; search results sometimes return odd/low-res URLs.
    if video_id:
        return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    if isinstance(thumbs, list) and thumbs:
        return thumbs[-1].get("url", "")
    return ""


class _QuietLogger:
    def debug(self, msg):  # noqa: D401
        pass

    info = warning = debug

    def error(self, msg):
        log.debug("yt-dlp: %s", msg)


# ------------------------------------------------------------------ YouTube cookies
# Optional account cookies help when YouTube challenges datacenter IPs (e.g. "Sign in to confirm
# you're not a bot"). Sources, in priority order:
#   1. YT_COOKIES_FILE  - path to a Netscape cookies.txt
#   2. YT_COOKIES_B64   - the cookies.txt content, base64-encoded
#   3. /etc/secrets/cookies.txt - Render "Secret Files" default mount
# yt-dlp writes the cookie jar back when it closes, and secret mounts are read-only, so the
# cookies are always copied into a private (0600) writable file in the temp directory.
RENDER_SECRET_COOKIES = Path("/etc/secrets/cookies.txt")
_cookie_lock = threading.Lock()
_cookie_state: dict[str, Any] = {"key": None, "path": None}


def _read_cookie_source() -> Optional[tuple[str, bytes]]:
    """Return (source label, cookies bytes) or None. Never logs the content."""
    file_env = (os.environ.get("YT_COOKIES_FILE") or "").strip()
    if file_env:
        src = Path(file_env).expanduser()
        try:
            if src.is_file() and src.stat().st_size > 0:
                return f"file:{src}:{src.stat().st_mtime_ns}", src.read_bytes()
            log.warning("YT_COOKIES_FILE is set but the file is missing or empty; trying other cookie sources")
        except OSError as exc:
            log.warning("YT_COOKIES_FILE could not be read (%s); trying other cookie sources", exc.__class__.__name__)

    b64 = "".join((os.environ.get("YT_COOKIES_B64") or "").split())
    if b64:
        try:
            data = base64.b64decode(b64, validate=True)
            if data.strip():
                return "b64", data
            log.warning("YT_COOKIES_B64 decoded to empty content; ignoring it")
        except (binascii.Error, ValueError):
            log.warning("YT_COOKIES_B64 is not valid base64; ignoring it")

    try:
        if RENDER_SECRET_COOKIES.is_file() and RENDER_SECRET_COOKIES.stat().st_size > 0:
            return f"secret:{RENDER_SECRET_COOKIES.stat().st_mtime_ns}", RENDER_SECRET_COOKIES.read_bytes()
    except OSError:
        pass
    return None


def get_cookies_file() -> Optional[str]:
    """Path to a writable cookies.txt for yt-dlp, or None when no cookies are configured."""
    source = _read_cookie_source()
    with _cookie_lock:
        if source is None:
            _cookie_state.update(key=None, path=None)
            return None
        label, data = source
        key = hashlib.sha256(label.encode() + b"\0" + data).hexdigest()
        cached = _cookie_state.get("path")
        if _cookie_state.get("key") == key and cached and Path(cached).is_file():
            return cached
        target = Path(tempfile.gettempdir()) / f"wavetube-cookies-{os.getpid()}.txt"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            if not data.startswith(b"# Netscape HTTP Cookie File") and not data.startswith(b"# HTTP Cookie File"):
                fh.write(b"# Netscape HTTP Cookie File\n")
            fh.write(data)
            if not data.endswith(b"\n"):
                fh.write(b"\n")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        _cookie_state.update(key=key, path=str(target))
        log.info("YouTube cookies loaded (source: %s)", label.split(":", 1)[0])
        return str(target)


def cookies_configured() -> bool:
    return get_cookies_file() is not None


def _apply_cookies(opts: dict[str, Any]) -> bool:
    path = get_cookies_file()
    if path:
        opts["cookiefile"] = path
        return True
    return False


# ------------------------------------------------------------------ JavaScript runtime
# With YouTube cookies (logged-in clients such as tv_downgraded / web / tv_samsung) YouTube puts the
# audio formats behind JavaScript signature / "n" challenges. yt-dlp solves those with a JS runtime
# (Deno by default) plus the challenge solver scripts shipped in the yt-dlp-ejs package. Render's
# Python image has no Deno, so render.yaml installs it into <project>/.deno, which persists from the
# build into the runtime. Search order below.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
JS_RUNTIME_NAMES = ("deno", "node", "bun", "quickjs")


def _runtime_name_from_path(path: str) -> str:
    stem = Path(path).name.lower()
    for ext in (".exe", ".cmd", ".bat"):
        if stem.endswith(ext):
            stem = stem[: -len(ext)]
    return stem if stem in JS_RUNTIME_NAMES else "deno"


def _is_executable(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False


def detect_js_runtime() -> tuple[Optional[str], Optional[str]]:
    """Return (runtime name, executable path) of a usable JS runtime, or (None, None)."""
    candidates: list[Path] = []
    env_path = (os.environ.get("YT_JS_RUNTIME_PATH") or "").strip()
    if env_path:
        p = Path(env_path).expanduser()
        if _is_executable(p):
            return _runtime_name_from_path(str(p)), str(p)
        log.warning("YT_JS_RUNTIME_PATH is set but is not an executable file; trying other locations")
    exe_names = ("deno", "deno.exe")
    for base in (PROJECT_ROOT / ".deno" / "bin", Path.home() / ".deno" / "bin"):
        candidates.extend(base / n for n in exe_names)
    for c in candidates:
        if _is_executable(c):
            return "deno", str(c)
    # The `deno` pip package puts the binary next to the Python executable (venv bin/Scripts).
    try:
        import sysconfig
        for scripts_dir in {sysconfig.get_path("scripts"), str(Path(sys.executable).parent)}:
            if scripts_dir:
                for n in exe_names:
                    c = Path(scripts_dir) / n
                    if _is_executable(c):
                        return "deno", str(c)
    except Exception:  # pragma: no cover - defensive
        pass
    try:
        from deno import find_deno_bin  # type: ignore
        c = Path(find_deno_bin())
        if _is_executable(c):
            return "deno", str(c)
    except Exception:
        pass
    for name in ("deno", "node"):
        found = shutil.which(name)
        if found:
            return name, found
    return None, None


def js_runtime_name() -> Optional[str]:
    """Runtime name only ("deno", "node", ...), never a filesystem path."""
    return detect_js_runtime()[0]


def _apply_js_runtime(opts: dict[str, Any]) -> Optional[str]:
    """Enable the detected JS runtime (with explicit path) and EJS solver downloads in yt-dlp opts."""
    name, path = detect_js_runtime()
    if not name or not path:
        return None
    # yt-dlp expects js_runtimes as {runtime: {"path": ...}} and remote_components as a list.
    opts["js_runtimes"] = {name: {"path": path}}
    # Solver scripts are loaded from the installed yt-dlp-ejs package first; allow GitHub as fallback.
    opts["remote_components"] = ["ejs:github"]
    return name

# --------------------------------------------------------------------------- search
@dataclass
class _SearchCacheEntry:
    expires: float
    results: list[dict[str, Any]]


_search_cache: dict[tuple[str, int], _SearchCacheEntry] = {}
_search_lock = threading.Lock()


def _search_sync(query: str, limit: int) -> list[dict[str, Any]]:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "skip_download": True,
        "extract_flat": True,
        "noplaylist": True,
        "logger": _QuietLogger(),
        "socket_timeout": 15,
    }
    _apply_cookies(opts)
    _apply_js_runtime(opts)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:  # yt-dlp raises many error types
        raise YouTubeError(f"YouTube search failed: {clean_error(exc)}") from exc

    results: list[dict[str, Any]] = []
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        vid = entry.get("id")
        if not vid or entry.get("ie_key") not in (None, "Youtube"):
            continue
        duration = entry.get("duration")
        duration = int(duration) if isinstance(duration, (int, float)) else None
        results.append(
            {
                "video_id": vid,
                "title": entry.get("title") or "Untitled",
                "artist": entry.get("channel") or entry.get("uploader") or "Unknown artist",
                "duration": duration,
                "duration_text": format_duration(duration) or entry.get("duration_string"),
                "thumbnail": _thumbnail(vid, entry.get("thumbnails")),
                "webpage_url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return results


async def search(query: str, limit: int = 15) -> list[dict[str, Any]]:
    key = (query.strip().lower(), limit)
    now = time.time()
    with _search_lock:
        hit = _search_cache.get(key)
        if hit and hit.expires > now:
            return hit.results
    results = await asyncio.to_thread(_search_sync, query.strip(), limit)
    with _search_lock:
        _search_cache[key] = _SearchCacheEntry(now + SEARCH_TTL_SECONDS, results)
        if len(_search_cache) > 200:
            for k in [k for k, v in _search_cache.items() if v.expires <= now]:
                _search_cache.pop(k, None)
    return results



# ------------------------------------------------------------------ stream resolving
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# Player clients tried in order when extraction fails (e.g. "The page needs to be reloaded").
# None = yt-dlp's default selection (visionos when no JS runtime such as Deno is installed).
CLIENT_CHAIN: tuple[Optional[str], ...] = (None, "android_vr", "tv_samsung", "ios", "web_safari", "tv")
# With cookies, yt-dlp's default selection is the logged-in clients (tv_downgraded, web). Try the
# explicit "web" client too, right after default, as an extra authenticated fallback.
COOKIE_CLIENT_CHAIN: tuple[Optional[str], ...] = (None, "web", "tv_samsung", "web_safari", "tv")
# yt-dlp skips clients that don't support cookies when logged in; don't waste attempts on them.
COOKIE_UNSUPPORTED_CLIENTS = {"android_vr", "ios", "android"}
_preferred_client: Optional[str] = None  # remembered across tracks for speed

# Preference order for direct (progressive HTTPS) audio formats.
FORMAT_PREFERENCE = {"251": 0, "140": 1, "250": 2, "249": 3, "139": 4, "bestaudio": 5}
DIRECT_PROTOCOLS = {"https", "http"}


@dataclass
class StreamCandidate:
    url: str
    headers: dict[str, str]
    content_type: str
    ext: Optional[str]
    format_id: str
    protocol: str
    client: str
    audio_only: bool = True
    failed: bool = False
    is_hls: bool = False  # True for HLS (m3u8) playlists, streamed via ffmpeg

    @property
    def label(self) -> str:
        return f"itag {self.format_id} {self.ext}/{self.protocol} via {self.client}"


@dataclass
class StreamInfo:
    video_id: str
    candidates: list[StreamCandidate] = field(default_factory=list)
    title: Optional[str] = None
    duration: Optional[int] = None
    resolved_at: float = field(default_factory=time.time)
    client: str = "default"
    last_good: Optional[StreamCandidate] = None
    # HLS (m3u8) audio fallbacks, used only when no direct https candidate can be delivered.
    hls_candidates: list[StreamCandidate] = field(default_factory=list)

    # Backwards-compatible accessors for the primary candidate.
    @property
    def primary(self) -> StreamCandidate:
        for c in self.candidates:
            if not c.failed:
                return c
        return self.candidates[0]

    @property
    def url(self) -> str:
        return self.primary.url

    @property
    def headers(self) -> dict[str, str]:
        return self.primary.headers

    @property
    def content_type(self) -> str:
        return self.primary.content_type

    @property
    def ext(self) -> Optional[str]:
        return self.primary.ext


_stream_cache: dict[str, StreamInfo] = {}
_stream_locks: dict[str, asyncio.Lock] = {}
_resolve_semaphore = asyncio.Semaphore(4)


def _is_direct(fmt: dict[str, Any]) -> bool:
    proto = (fmt.get("protocol") or "https").lower()
    url = fmt.get("url") or ""
    if proto not in DIRECT_PROTOCOLS:
        return False  # m3u8 / m3u8_native (HLS), http_dash_segments (DASH manifests), etc.
    if ".m3u8" in url or "manifest" in url:
        return False
    return url.startswith("http")


def _content_type(fmt: dict[str, Any]) -> str:
    ext = (fmt.get("ext") or "").lower()
    acodec = (fmt.get("acodec") or "").lower()
    if ext == "webm":
        return "audio/webm"
    if ext in ("m4a", "mp4"):
        return "audio/mp4" if fmt.get("vcodec") in (None, "none") else "video/mp4"
    if ext == "mp3":
        return "audio/mpeg"
    if ext in ("ogg", "opus"):
        return "audio/ogg"
    if "opus" in acodec or "vorbis" in acodec:
        return "audio/webm"
    return "audio/mp4"


def _clean_headers(fmt: dict[str, Any], info: dict[str, Any]) -> dict[str, str]:
    headers = dict(fmt.get("http_headers") or info.get("http_headers") or {})
    headers.setdefault("User-Agent", DEFAULT_UA)
    return {k: v for k, v in headers.items() if k.lower() not in ("range", "accept-encoding")}


def _rank(fmt: dict[str, Any]) -> tuple:
    fid = str(fmt.get("format_id") or "")
    audio_only = fmt.get("vcodec") in (None, "none")
    ext = (fmt.get("ext") or "").lower()
    return (
        0 if audio_only else 1,  # audio-only first; muxed progressive (e.g. itag 18) as last resort
        FORMAT_PREFERENCE.get(fid, 6),
        0 if ext == "webm" else 1,
        -(fmt.get("abr") or fmt.get("tbr") or 0),
    )


HLS_PROTOCOLS = {"m3u8", "m3u8_native"}


def _is_hls(fmt: dict[str, Any]) -> bool:
    proto = (fmt.get("protocol") or "").lower()
    url = fmt.get("url") or ""
    return proto in HLS_PROTOCOLS or ".m3u8" in url or "/manifest/hls" in url


def _hls_kind(fmt: dict[str, Any]) -> Optional[str]:
    """'audio' for audio-only HLS, 'muxed' for HLS with both audio and video, None if unusable."""
    acodec = fmt.get("acodec")
    vcodec = fmt.get("vcodec")
    audio_only = vcodec in (None, "none") and (
        acodec not in (None, "none")
        # YouTube's audio-only HLS renditions (itag 233/234) report acodec=None but audio_ext set.
        or (acodec is None and fmt.get("audio_ext") not in (None, "none"))
    )
    if audio_only:
        return "audio"
    if acodec not in (None, "none") and vcodec not in (None, "none"):
        return "muxed"
    return None  # video-only or unknown


def _hls_rank(fmt: dict[str, Any]) -> tuple:
    kind = _hls_kind(fmt)
    if kind == "audio":
        # Best audio first (itag 234 "high" before 233 "low").
        note = (fmt.get("format_note") or "").lower()
        return (0, 0 if "high" in note else 1, -(fmt.get("abr") or fmt.get("tbr") or 0))
    # Muxed: lowest resolution / bitrate first so ffmpeg only has to pull a little video.
    return (1, fmt.get("height") or 9999, fmt.get("tbr") or 99999)


def pick_hls_candidates(info: dict[str, Any], client: str) -> list[StreamCandidate]:
    """Ordered HLS (m3u8) fallbacks: audio-only renditions first, then low muxed renditions."""
    formats = [f for f in (info.get("formats") or []) if f.get("url") and _is_hls(f) and _hls_kind(f)]
    formats.sort(key=_hls_rank)
    seen: set[str] = set()
    out: list[StreamCandidate] = []
    for f in formats:
        if f["url"] in seen:
            continue
        seen.add(f["url"])
        out.append(
            StreamCandidate(
                url=f["url"],
                headers=_clean_headers(f, info),
                content_type="audio/mpeg",
                ext=f.get("ext"),
                format_id=str(f.get("format_id") or "?"),
                protocol=(f.get("protocol") or "m3u8_native"),
                client=client,
                audio_only=_hls_kind(f) == "audio",
                is_hls=True,
            )
        )
    return out


def format_summary(info: dict[str, Any]) -> str:
    """Concise description of the formats a client returned, for actionable logs."""
    formats = list(info.get("formats") or [])
    hls = [f for f in formats if _is_hls(f)]
    direct = [f for f in formats if _is_direct(f)]
    sample = [
        f"{f.get('format_id')}:{f.get('protocol')}:{f.get('acodec')}:{f.get('vcodec')}"
        for f in formats
        if (f.get("protocol") or "") != "mhtml"
    ][:6]
    return (
        f"formats={len(formats)}, direct={len(direct)}, hls={len(hls)}, "
        f"sample [format_id:protocol:acodec:vcodec]: {', '.join(sample) or 'none'}"
    )


def detect_ffmpeg() -> Optional[str]:
    """Path to ffmpeg, or None. ffmpeg is only needed for the HLS fallback."""
    return shutil.which("ffmpeg")


def pick_candidates(info: dict[str, Any], client: str) -> list[StreamCandidate]:
    """Ordered list of directly streamable formats (no HLS/DASH manifests)."""
    formats = list(info.get("formats") or [])
    if not formats and info.get("url"):
        formats = [info]
    usable = [
        f
        for f in formats
        if f.get("url") and _is_direct(f) and f.get("acodec") not in (None, "none")
    ]
    usable.sort(key=_rank)
    seen: set[str] = set()
    out: list[StreamCandidate] = []
    for f in usable:
        if f["url"] in seen:
            continue
        seen.add(f["url"])
        out.append(
            StreamCandidate(
                url=f["url"],
                headers=_clean_headers(f, info),
                content_type=_content_type(f),
                ext=f.get("ext"),
                format_id=str(f.get("format_id") or "?"),
                protocol=(f.get("protocol") or "https"),
                client=client,
                audio_only=f.get("vcodec") in (None, "none"),
            )
        )
    return out


def _extract_sync(video_id: str, client: Optional[str], use_cookies: bool = True) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "skip_download": True,
        "noplaylist": True,
        "logger": _QuietLogger(),
        "socket_timeout": 15,
        # Don't let yt-dlp's own default format selection abort extraction with
        # "Requested format is not available"; we inspect every returned format ourselves.
        "ignore_no_formats_error": True,
    }
    if use_cookies:
        _apply_cookies(opts)
    _apply_js_runtime(opts)
    if client:
        opts["extractor_args"] = {"youtube": {"player_client": [client]}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        # No format selection string: we inspect every returned format ourselves.
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    if not info:
        raise YouTubeError(f"No information returned for {video_id}")
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]
    return info


def _client_order(skip: Optional[set[str]] = None) -> list[Optional[str]]:
    order = list(COOKIE_CLIENT_CHAIN if cookies_configured() else CLIENT_CHAIN)
    if _preferred_client in order:
        order.remove(_preferred_client)
        order.insert(0, _preferred_client)
    if skip:
        remaining = [c for c in order if (c or "default") not in skip]
        order = remaining or order
    return order


def _client_order_for_request(skip: Optional[set[str]] = None) -> list[Optional[str]]:
    order = _client_order(skip)
    if cookies_configured():
        filtered = [c for c in order if c not in COOKIE_UNSUPPORTED_CLIENTS]
        order = filtered or [None]
    return order


def _resolve_sync(video_id: str, skip_clients: Optional[set[str]] = None) -> StreamInfo:
    """Extract with a chain of player clients until one yields direct audio candidates.

    HLS (m3u8) audio formats are collected along the way and returned as a fallback when no client
    yields a direct https audio format. With cookies, if every cookie-compatible client yields
    nothing usable, android_vr is retried once without cookies.
    """
    errors: list[str] = []
    hls_pool: list[StreamCandidate] = []
    hls_meta: dict[str, Any] = {}
    order = _client_order_for_request(skip_clients)
    log.info(
        "resolve %s: trying clients %s (cookies=%s, js_runtime=%s, ffmpeg=%s)",
        video_id, ", ".join(c or "default" for c in order), cookies_configured(), js_runtime_name() or "none",
        bool(detect_ffmpeg()),
    )

    attempts: list[tuple[Optional[str], bool]] = [(c, True) for c in order]
    idx = 0
    while idx < len(attempts):
        client, use_cookies = attempts[idx]
        idx += 1
        name = (client or "default") + ("" if use_cookies else " (no cookies)")
        t0 = time.time()
        try:
            info = _extract_sync(video_id, client) if use_cookies else _extract_sync(video_id, client, use_cookies=False)
        except Exception as exc:
            msg = clean_error(exc)
            errors.append(f"{name}: {msg}")
            log.info("resolve %s: client %s failed (%s)", video_id, name, msg)
            info = None
        if info is not None:
            candidates = pick_candidates(info, name)
            hls = pick_hls_candidates(info, name)
            if hls:
                known = {h.url for h in hls_pool}
                hls_pool.extend(h for h in hls if h.url not in known)
                hls_meta.setdefault("title", info.get("title"))
                hls_meta.setdefault("duration", info.get("duration"))
            if candidates:
                duration = info.get("duration")
                log.info(
                    "resolve %s: client %s ok in %.1fs, %d direct candidate(s): %s; %d HLS fallback(s)",
                    video_id, name, time.time() - t0, len(candidates),
                    ", ".join(c.label for c in candidates[:6]), len(hls_pool),
                )
                return StreamInfo(
                    video_id=video_id,
                    candidates=candidates,
                    hls_candidates=list(hls_pool),
                    title=info.get("title"),
                    duration=int(duration) if isinstance(duration, (int, float)) else None,
                    client=name,
                )
            errors.append(f"{name}: no direct audio stream")
            log.info(
                "resolve %s: client %s returned no direct (https) audio formats (%s; usable HLS audio=%d)",
                video_id, name, format_summary(info), len(hls),
            )

        # After the last cookie client, if nothing usable was found, try android_vr without cookies.
        if (
            idx == len(order)
            and cookies_configured()
            and not hls_pool
            and not any(c == "android_vr" and not ck for c, ck in attempts)
            and not (skip_clients and "android_vr (no cookies)" in skip_clients)
        ):
            log.info("resolve %s: cookie clients gave no usable formats; trying android_vr without cookies", video_id)
            attempts.append(("android_vr", False))

    if hls_pool:
        duration = hls_meta.get("duration")
        log.info(
            "resolve %s: no direct audio from any client; using %d HLS fallback(s): %s",
            video_id, len(hls_pool), ", ".join(h.label for h in hls_pool[:6]),
        )
        return StreamInfo(
            video_id=video_id,
            candidates=[],
            hls_candidates=hls_pool,
            title=hls_meta.get("title"),
            duration=int(duration) if isinstance(duration, (int, float)) else None,
            client=hls_pool[0].client,
        )

    msgs = [e.split(": ", 1)[1] if ": " in e else e for e in errors]
    if msgs and len(set(msgs)) == 1:
        detail = msgs[0]  # every client failed for the same reason
    else:
        detail = "; ".join(dict.fromkeys(errors))
    detail = detail or "unknown error"
    raise YouTubeError(f"Could not resolve audio: {detail}")


def _is_fresh(info: StreamInfo) -> bool:
    return (time.time() - info.resolved_at) < STREAM_TTL_SECONDS


def _usable(info: StreamInfo) -> bool:
    return _is_fresh(info) and bool(info.candidates or info.hls_candidates)


def note_success(client: str) -> None:
    """Remember the player client that actually delivered audio, and try it first next time."""
    global _preferred_client
    _preferred_client = None if client == "default" else client


async def resolve_stream(
    video_id: str, force_refresh: bool = False, skip_clients: Optional[set[str]] = None
) -> StreamInfo:
    """Return a cached StreamInfo or resolve a fresh one (single-flight per video id)."""
    if not is_valid_video_id(video_id):
        raise YouTubeError("Invalid video id")
    cached = _stream_cache.get(video_id)
    if cached and _usable(cached) and not force_refresh:
        return cached
    lock = _stream_locks.setdefault(video_id, asyncio.Lock())
    async with lock:
        cached = _stream_cache.get(video_id)
        if cached and _usable(cached) and not force_refresh:
            return cached
        async with _resolve_semaphore:
            info = await asyncio.to_thread(_resolve_sync, video_id, skip_clients)
        _stream_cache[video_id] = info
        return info


def invalidate_stream(video_id: str) -> None:
    _stream_cache.pop(video_id, None)


def cached_stream(video_id: str) -> Optional[StreamInfo]:
    return _stream_cache.get(video_id)


def cache_stats() -> dict[str, int]:
    return {
        "streams_cached": sum(1 for v in _stream_cache.values() if _is_fresh(v)),
        "searches_cached": len(_search_cache),
    }
