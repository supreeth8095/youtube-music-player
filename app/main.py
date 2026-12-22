"""WaveTube - a local, ad-free YouTube music player.

FastAPI backend that serves the static frontend, a JSON API for search/playlists/likes/history,
and an audio streaming proxy that forwards HTTP Range requests to YouTube's audio servers.
No audio is ever written to disk.
"""
from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import db as db_module
from app import schemas
from app.services import youtube

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("wavetube")

STATIC_DIR = Path(__file__).resolve().parent / "static"
CHUNK_SIZE = 64 * 1024
PASSTHROUGH_RESPONSE_HEADERS = ("content-length", "content-range", "accept-ranges", "etag", "last-modified")

db = db_module.Database()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    db.init()
    app.state.http = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0),
        follow_redirects=True,
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
    )
    log.info("WaveTube ready - library database: %s", db.path)
    rt_name, _rt_path = youtube.detect_js_runtime()
    if rt_name:
        log.info("JavaScript runtime for yt-dlp: %s", rt_name)
    else:
        log.warning(
            "JavaScript runtime for yt-dlp: none found (Deno/Node). Playback without cookies still works "
            "via fallback clients, but with YouTube cookies some clients need Deno to unlock audio formats."
        )
    log.info("YouTube cookies configured: %s", youtube.cookies_configured())
    if youtube.detect_ffmpeg():
        log.info("ffmpeg available: True (HLS fallback enabled)")
    else:
        log.info("ffmpeg available: False (direct https streaming only; HLS fallback disabled)")
    # PO token provider setup downloads ~a few MB and runs `deno install`; do it in the background so
    # the web server starts (and passes Render's port check) immediately.
    async def _pot_setup() -> None:
        try:
            pot = await asyncio.to_thread(youtube.setup_pot_provider)
            log.info("PO token provider: %s (%s)", "ready" if pot.get("ready") else "unavailable", pot.get("detail"))
        except Exception as exc:  # never block startup on the optional provider
            log.warning("PO token provider setup error: %s", exc)

    app.state.pot_task = asyncio.create_task(_pot_setup())
    try:
        yield
    finally:
        await app.state.http.aclose()


app = FastAPI(title="WaveTube", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
)


@app.exception_handler(youtube.YouTubeError)
async def _youtube_error_handler(_: Request, exc: youtube.YouTubeError):
    log.warning("YouTube error: %s", exc)
    return JSONResponse(status_code=502, content={"detail": str(exc)})


# --------------------------------------------------------------------------- health
@app.get("/api/health")
async def health():
    import yt_dlp

    return {"status": "ok", "app": "WaveTube", "yt_dlp_version": yt_dlp.version.__version__,
            "cookies_configured": youtube.cookies_configured(),
            "js_runtime": youtube.js_runtime_name(),
            "ffmpeg_available": bool(youtube.detect_ffmpeg()), "pot_provider": bool(youtube.pot_status().get("ready")),
            "pot_provider_detail": youtube.pot_status().get("detail"), **youtube.cache_stats()}


# --------------------------------------------------------------------------- search
@app.get("/api/diagnose/{video_id}")
async def diagnose(video_id: str):
    """Try every playback route for one video and report what happened (for debugging on Render).

    Open /api/diagnose/<video id> in the browser and paste the result. Details are also written to the logs.
    """
    _validate_video_id(video_id)
    report: dict = {"video_id": video_id, "health": await health()}
    t0 = time.monotonic()
    try:
        info = await youtube.resolve_stream(video_id, force_refresh=True)
        report["server_resolve"] = {
            "ok": bool(info.candidates or info.hls_candidates),
            "client": info.client,
            "direct_candidates": [c.label for c in info.candidates],
            "hls_candidates": [c.label for c in info.hls_candidates],
        }
        if info.candidates:
            upstream, cand, _via, errs = await _try_candidates(app.state.http, info, "bytes=0-1023", video_id)
            if upstream is not None:
                report["server_fetch"] = {"ok": True, "status": upstream.status_code, "candidate": cand.label,
                                          "content_type": upstream.headers.get("content-type")}
                await upstream.aclose()
            else:
                report["server_fetch"] = {"ok": False, "errors": errs[-6:]}
    except Exception as exc:
        report["server_resolve"] = {"ok": False, "error": str(exc)[:500]}
    report["seconds"] = round(time.monotonic() - t0, 1)
    report["browser_fallback"] = "If server_resolve is not ok, the web page plays the song with YouTube's embedded player."
    log.info("diagnose %s: %s", video_id, report.get("server_resolve"))
    return report


@app.post("/api/client-log")
async def client_log(request: Request):
    """Receive playback events from the browser so they show up in the Render logs."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {"message": str(data)}
    safe = {k: str(v)[:300] for k, v in list(data.items())[:12]}
    log.info("browser %s: %s", safe.get("event", "event"), safe)
    return {"ok": True}


@app.get("/api/search", response_model=schemas.SearchResponse)
async def search(
    q: str = Query("", max_length=200, description="Song name or keywords"),
    limit: int = Query(15, ge=1, le=40),
):
    query = " ".join((q or "").split())
    if not query:
        raise HTTPException(status_code=400, detail="Please enter a song name to search for.")
    results = await youtube.search(query, limit)
    return {"query": query, "count": len(results), "results": results}


# --------------------------------------------------------------------------- stream
def _validate_video_id(video_id: str) -> None:
    if not youtube.is_valid_video_id(video_id):
        raise HTTPException(status_code=400, detail="Invalid video id.")



import asyncio
import random
import re as _re
from urllib.parse import parse_qs as _parse_qs, urlparse as _urlparse

MAX_CANDIDATES_PER_PASS = 5
PASSES_BEFORE_RERESOLVE = 2
PASSES_AFTER_RERESOLVE = 3
RETRY_BUDGET_SECONDS = 25.0  # keep retrying transient YouTube 403s within this budget


def _clen(url: str) -> Optional[int]:
    try:
        v = _parse_qs(_urlparse(url).query).get("clen", [None])[0]
        return int(v) if v else None
    except (TypeError, ValueError):
        return None


async def _open_upstream(
    client: httpx.AsyncClient,
    cand: youtube.StreamCandidate,
    range_header: Optional[str],
    use_range_query: bool = False,
):
    headers = dict(cand.headers)
    url = cand.url
    if use_range_query:
        # Some googlevideo URLs reject the HTTP Range header but honour a "range=" query parameter.
        spec = range_header.split("=", 1)[1].strip() if range_header and "=" in range_header else "0-"
        url = f"{url}{'&' if '?' in url else '?'}range={spec}"
    elif range_header:
        headers["Range"] = range_header
    req = client.build_request("GET", url, headers=headers)
    return await client.send(req, stream=True)


def _parse_range(range_header: Optional[str], total: Optional[int]) -> Optional[tuple[int, Optional[int]]]:
    if not range_header or not range_header.startswith("bytes=") or "," in range_header:
        return None
    spec = range_header[6:].strip()
    start_s, _, end_s = spec.partition("-")
    try:
        if start_s == "":  # suffix range: last N bytes
            if total is None or not end_s:
                return None
            return max(total - int(end_s), 0), total - 1
        start = int(start_s)
        end = int(end_s) if end_s else (total - 1 if total is not None else None)
    except ValueError:
        return None
    return start, end


async def _try_candidates(
    client: httpx.AsyncClient,
    info: youtube.StreamInfo,
    range_header: Optional[str],
    video_id: str,
) -> tuple[Optional[httpx.Response], Optional[youtube.StreamCandidate], bool, list[str]]:
    """One pass over the candidate formats. YouTube's 403s are often transient, so candidates are
    never permanently disabled; the last successful one is tried first."""
    errors: list[str] = []
    order = sorted(info.candidates, key=lambda c: 0 if c is info.last_good else 1)[:MAX_CANDIDATES_PER_PASS]
    for cand in order:
        for use_query in (False, True):
            tag = "(&range=)" if use_query else "(Range header)" if range_header else ""
            try:
                resp = await _open_upstream(client, cand, range_header, use_range_query=use_query)
            except httpx.HTTPError as exc:
                errors.append(f"{cand.label}: {type(exc).__name__}")
                log.warning("stream %s: %s -> network error %s", video_id, cand.label, exc)
                break
            if resp.status_code in (200, 206, 416):
                if use_query and range_header and resp.status_code == 200:
                    # Make sure the query-range answer really is the requested slice, not the whole file.
                    total = _clen(cand.url)
                    rng = _parse_range(range_header, total)
                    try:
                        length = int(resp.headers.get("content-length", ""))
                    except ValueError:
                        length = None
                    if rng and total and length is not None:
                        expected = min(rng[1] if rng[1] is not None else total - 1, total - 1) - rng[0] + 1
                        if length != expected and not (rng[0] == 0 and length == total):
                            await resp.aclose()
                            errors.append(f"{cand.label} (&range=): unexpected length {length}")
                            continue
                info.last_good = cand
                youtube.note_success(cand.client)
                log.info("stream %s: %s %s -> HTTP %s %s", video_id, cand.label, tag, resp.status_code, resp.headers.get("content-type"))
                return resp, cand, use_query, errors
            status = resp.status_code
            await resp.aclose()
            errors.append(f"{cand.label} {tag}: HTTP {status}")
            log.info("stream %s: %s %s -> HTTP %s", video_id, cand.label, tag, status)
            if status not in (403, 410, 404, 429, 500, 502, 503):
                break
    return None, None, False, errors


# ------------------------------------------------------------------ HLS fallback (ffmpeg)
FFMPEG_FIRST_CHUNK_TIMEOUT = 25.0
MAX_HLS_CANDIDATES = 4


async def _stop_process(proc: "asyncio.subprocess.Process") -> None:
    """Terminate, then kill, and always reap the process (no zombies)."""
    if proc.returncode is None:
        try:
            proc.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=3)
        except asyncio.TimeoutError:
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.wait()


def _ffmpeg_command(ffmpeg: str, cand: youtube.StreamCandidate) -> list[str]:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
           "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
    ua = None
    extra: list[str] = []
    for k, v in (cand.headers or {}).items():
        if not v:
            continue
        if k.lower() == "user-agent":
            ua = str(v)
        elif k.lower() in ("referer", "cookie", "origin"):
            extra.append(f"{k}: {v}")
    if ua:
        cmd += ["-user_agent", ua]
    if extra:
        cmd += ["-headers", "".join(h + "\r\n" for h in extra)]
    cmd += ["-i", cand.url, "-vn", "-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", "pipe:1"]
    return cmd


async def _start_hls_ffmpeg(
    ffmpeg: str, cand: youtube.StreamCandidate, video_id: str
) -> Optional[tuple["asyncio.subprocess.Process", bytes, str]]:
    """Start ffmpeg for an HLS candidate and wait for its first audio bytes.

    Returns (process, first_chunk, stderr_excerpt) or None if ffmpeg produced no audio.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            *_ffmpeg_command(ffmpeg, cand),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        log.warning("stream %s: could not start ffmpeg: %s", video_id, exc)
        return None
    try:
        first = await asyncio.wait_for(proc.stdout.read(CHUNK_SIZE), timeout=FFMPEG_FIRST_CHUNK_TIMEOUT)
    except asyncio.TimeoutError:
        first = b""
        log.info("stream %s: HLS %s -> ffmpeg produced no audio within %.0fs", video_id, cand.label, FFMPEG_FIRST_CHUNK_TIMEOUT)
    except BaseException:
        await _stop_process(proc)
        raise
    if not first:
        await _stop_process(proc)
        err = b""
        try:
            err = await asyncio.wait_for(proc.stderr.read(), timeout=2)
        except Exception:
            pass
        excerpt = " ".join(err.decode("utf-8", "replace").split())[-200:]
        log.info("stream %s: HLS %s -> ffmpeg failed%s", video_id, cand.label, f" ({excerpt})" if excerpt else "")
        return None
    return proc, first, ""


async def _hls_response(info: youtube.StreamInfo, video_id: str, method: str):
    """Stream the best HLS candidate through ffmpeg as MP3, on the fly (nothing written to disk)."""
    ffmpeg = youtube.detect_ffmpeg()
    if not ffmpeg or not info.hls_candidates:
        return None
    if method == "HEAD":
        from fastapi import Response

        return Response(status_code=200, media_type="audio/mpeg",
                        headers={"Accept-Ranges": "none", "Cache-Control": "no-store"})
    for cand in info.hls_candidates[:MAX_HLS_CANDIDATES]:
        started = await _start_hls_ffmpeg(ffmpeg, cand, video_id)
        if started is None:
            continue
        proc, first, _ = started
        log.info("stream %s: HLS fallback %s -> ffmpeg MP3 pipe started", video_id, cand.label)
        youtube.note_success(cand.client)

        async def body():
            try:
                yield first
                while True:
                    chunk = await proc.stdout.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    yield chunk
            finally:
                # Runs when the stream ends, or when the client disconnects / skips the track.
                # Shielded so cleanup still finishes if this task is being cancelled.
                try:
                    await asyncio.shield(_stop_process(proc))
                except asyncio.CancelledError:
                    if proc.returncode is None:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                    raise
                log.info("stream %s: HLS ffmpeg process stopped (exit %s)", video_id, proc.returncode)

        return StreamingResponse(
            body(),
            status_code=200,
            media_type="audio/mpeg",
            headers={"Accept-Ranges": "none", "Cache-Control": "no-store"},
        )
    return None


async def _hls_or_502(video_id: str, request: Request, detail: str):
    info = youtube.cached_stream(video_id)
    if info is not None and info.hls_candidates:
        resp = await _hls_response(info, video_id, request.method)
        if resp is not None:
            return resp
        if not youtube.detect_ffmpeg():
            detail += " HLS formats are available but ffmpeg is not installed."
    log.warning("stream %s: failed - %s", video_id, detail)
    raise HTTPException(status_code=502, detail=detail)

@app.api_route("/api/stream/{video_id}", methods=["GET", "HEAD"])
async def stream(video_id: str, request: Request):
    """Proxy the audio stream for a video, honouring Range requests (seeking).

    Tries each candidate audio format (HTTP Range header, then the &range= query form), retries the
    pass once, and finally re-resolves with other player clients if YouTube keeps refusing.
    """
    _validate_video_id(video_id)
    client: httpx.AsyncClient = request.app.state.http
    range_header = request.headers.get("range")

    try:
        info = await youtube.resolve_stream(video_id)
    except youtube.YouTubeError as exc:
        log.warning("stream %s: resolve failed: %s", video_id, exc)
        raise HTTPException(status_code=502, detail=f"Could not load this track: {exc}") from exc

    if not info.candidates:
        # Only HLS formats were found: go straight to the ffmpeg fallback.
        return await _hls_or_502(video_id, request, "No direct audio stream is available for this track.")

    errors: list[str] = []
    upstream = cand = None
    via_query = False
    started = time.monotonic()
    for attempt in range(PASSES_BEFORE_RERESOLVE):
        upstream, cand, via_query, errs = await _try_candidates(client, info, range_header, video_id)
        errors += errs
        if upstream is not None:
            break
        await asyncio.sleep(0.4 + random.random() * 0.4)

    if upstream is None:
        # Re-resolve (fresh URLs, other player clients first) and keep retrying for a short while:
        # googlevideo 403s are frequently transient and clear up after a few seconds.
        tried = {c.client for c in info.candidates}
        previous_info = info
        youtube.invalidate_stream(video_id)
        log.info("stream %s: all candidates refused (%s); re-resolving", video_id, "; ".join(errors[-4:]))
        try:
            info = await youtube.resolve_stream(video_id, force_refresh=True, skip_clients=tried)
        except youtube.YouTubeError:
            try:
                info = await youtube.resolve_stream(video_id, force_refresh=True)
            except youtube.YouTubeError as exc:
                if previous_info.hls_candidates and youtube.detect_ffmpeg():
                    resp = await _hls_response(previous_info, video_id, request.method)
                    if resp is not None:
                        return resp
                raise HTTPException(status_code=502, detail=f"Could not refresh this track: {exc}") from exc
        if not info.hls_candidates and previous_info.hls_candidates:
            info.hls_candidates = previous_info.hls_candidates
        if not info.candidates and info.hls_candidates:
            return await _hls_or_502(video_id, request, "No direct audio stream is available for this track.")
        refreshed = False
        for attempt in range(PASSES_AFTER_RERESOLVE):
            upstream, cand, via_query, errs = await _try_candidates(client, info, range_header, video_id)
            errors += errs
            if upstream is not None or time.monotonic() - started > RETRY_BUDGET_SECONDS:
                break
            if not refreshed and info.client != "default" and attempt >= 1:
                # The alternate client did not help: go back to fresh default-client URLs.
                refreshed = True
                try:
                    info = await youtube.resolve_stream(video_id, force_refresh=True)
                except youtube.YouTubeError:
                    pass
            await asyncio.sleep(1.0 + attempt * 0.75)

    if upstream is None or cand is None:
        summary = "; ".join(errors[-3:]) or "no playable audio stream"
        # Direct https formats all failed: fall back to HLS via ffmpeg when possible.
        if info.hls_candidates and youtube.detect_ffmpeg():
            log.info("stream %s: direct formats failed (%s); trying HLS fallback", video_id, summary)
        return await _hls_or_502(video_id, request, f"YouTube refused the audio stream ({summary}).")

    if upstream.status_code == 416:
        headers = {"Content-Range": upstream.headers.get("content-range", ""), "Accept-Ranges": "bytes"}
        await upstream.aclose()
        return JSONResponse(status_code=416, content={"detail": "Requested range not satisfiable"}, headers=headers)

    status_code = upstream.status_code
    headers = {k: upstream.headers[k] for k in PASSTHROUGH_RESPONSE_HEADERS if k in upstream.headers}
    headers.setdefault("accept-ranges", "bytes")
    headers["cache-control"] = "no-store"

    up_type = (upstream.headers.get("content-type") or "").split(";")[0].strip().lower()
    media_type = cand.content_type
    if up_type.startswith("audio/"):
        media_type = up_type
    elif up_type in ("video/mp4", "video/webm") and not cand.audio_only:
        media_type = up_type

    start_offset = 0
    if via_query and status_code == 200:
        total = _clen(cand.url)
        try:
            length = int(upstream.headers.get("content-length", ""))
        except ValueError:
            length = None
        if range_header:
            rng = _parse_range(range_header, total)
            start = rng[0] if rng else 0
            if total and length == total and start == 0:
                pass  # whole file from the beginning: a plain 200 is correct
            elif length is not None:
                end = start + length - 1
                status_code = 206
                headers["content-range"] = f"bytes {start}-{end}/{total if total else '*'}"
                headers["content-length"] = str(length)
        elif total and length is not None and length < total:
            # No Range requested but the query form returned a partial body: serve it as-is.
            pass

    if request.method == "HEAD":
        await upstream.aclose()
        from fastapi import Response

        return Response(status_code=status_code, headers=headers, media_type=media_type)

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes(CHUNK_SIZE):
                yield chunk
        except httpx.HTTPError as exc:  # client disconnected or upstream dropped
            log.debug("stream %s interrupted: %s", video_id, exc)
        finally:
            await upstream.aclose()

    return StreamingResponse(body(), status_code=status_code, headers=headers, media_type=media_type)


# ------------------------------------------------------------------------ playlists
def _playlist_or_404(playlist_id: int) -> dict:
    pl = db.get_playlist(playlist_id)
    if pl is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return pl


@app.get("/api/playlists", response_model=list[schemas.PlaylistSummary])
async def list_playlists():
    return db.list_playlists()


@app.post("/api/playlists", response_model=schemas.PlaylistDetail, status_code=201)
async def create_playlist(payload: schemas.PlaylistCreate):
    pl = db.create_playlist(payload.name)
    pl["tracks"] = []
    return pl


@app.get("/api/playlists/{playlist_id}", response_model=schemas.PlaylistDetail)
async def get_playlist(playlist_id: int):
    return _playlist_or_404(playlist_id)


@app.patch("/api/playlists/{playlist_id}", response_model=schemas.PlaylistDetail)
@app.put("/api/playlists/{playlist_id}", response_model=schemas.PlaylistDetail)
async def rename_playlist(playlist_id: int, payload: schemas.PlaylistRename):
    pl = db.rename_playlist(playlist_id, payload.name)
    if pl is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return pl


@app.delete("/api/playlists/{playlist_id}", response_model=schemas.Message)
async def delete_playlist(playlist_id: int):
    if not db.delete_playlist(playlist_id):
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return {"message": "Playlist deleted."}


@app.get("/api/playlists/{playlist_id}/tracks", response_model=list[schemas.PlaylistTrack])
async def get_playlist_tracks(playlist_id: int):
    tracks = db.get_playlist_tracks(playlist_id)
    if tracks is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return tracks


@app.post("/api/playlists/{playlist_id}/tracks", response_model=schemas.PlaylistTrack, status_code=201)
async def add_playlist_track(playlist_id: int, track: schemas.Track):
    added = db.add_playlist_track(playlist_id, track.model_dump())
    if added is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return added


@app.delete("/api/playlists/{playlist_id}/tracks", response_model=schemas.Message)
async def clear_playlist(playlist_id: int):
    """Clear Playlist: remove every track but keep the playlist itself."""
    removed = db.clear_playlist(playlist_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return {"message": f"Cleared {removed} track(s) from the playlist."}


@app.post("/api/playlists/{playlist_id}/tracks/restore", response_model=list[schemas.PlaylistTrack])
async def restore_playlist_tracks(playlist_id: int, tracks: list[schemas.Track]):
    """Undo helper for 'Clear Playlist': re-append the given tracks in order."""
    restored = db.restore_playlist_tracks(playlist_id, [t.model_dump() for t in tracks])
    if restored is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return restored


@app.delete("/api/playlists/{playlist_id}/tracks/{track_id}", response_model=schemas.Message)
async def remove_playlist_track(playlist_id: int, track_id: int):
    _playlist_or_404(playlist_id)
    if not db.remove_playlist_track(playlist_id, track_id):
        raise HTTPException(status_code=404, detail="Track not found in this playlist.")
    return {"message": "Track removed."}


@app.put("/api/playlists/{playlist_id}/reorder", response_model=list[schemas.PlaylistTrack])
async def reorder_playlist(playlist_id: int, payload: schemas.ReorderRequest):
    try:
        tracks = db.reorder_playlist(playlist_id, payload.track_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if tracks is None:
        raise HTTPException(status_code=404, detail="Playlist not found.")
    return tracks


# ---------------------------------------------------------------------------- likes
@app.get("/api/likes", response_model=list[schemas.LikedTrack])
async def list_likes():
    return db.list_likes()


@app.get("/api/likes/{video_id}", response_model=schemas.LikeStatus)
async def like_status(video_id: str):
    return {"video_id": video_id, "liked": db.is_liked(video_id)}


@app.post("/api/likes/{video_id}", response_model=schemas.LikeStatus)
async def like_track(video_id: str, track: Optional[schemas.Track] = None):
    _validate_video_id(video_id)
    data = track.model_dump() if track else {}
    data["video_id"] = video_id
    db.like(data)
    return {"video_id": video_id, "liked": True}


@app.post("/api/likes/{video_id}/toggle", response_model=schemas.LikeStatus)
async def toggle_like(video_id: str, track: Optional[schemas.Track] = None):
    _validate_video_id(video_id)
    data = track.model_dump() if track else {}
    data["video_id"] = video_id
    return {"video_id": video_id, "liked": db.toggle_like(data)}


@app.delete("/api/likes/{video_id}", response_model=schemas.LikeStatus)
async def unlike_track(video_id: str):
    db.unlike(video_id)
    return {"video_id": video_id, "liked": False}


# -------------------------------------------------------------------------- history
@app.get("/api/history", response_model=list[schemas.HistoryEntry])
async def list_history(limit: int = Query(50, ge=1, le=200)):
    return db.list_history(limit)


@app.post("/api/history", response_model=schemas.HistoryEntry, status_code=201)
async def record_play(track: schemas.Track):
    return db.add_history(track.model_dump())


@app.delete("/api/history", response_model=schemas.Message)
async def clear_history():
    n = db.clear_history()
    return {"message": f"Cleared {n} history entries."}


# ------------------------------------------------------------------------- frontend
@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), reload=True)
