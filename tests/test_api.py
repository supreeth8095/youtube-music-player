"""Automated API tests for WaveTube (no network access required)."""
from __future__ import annotations

import importlib
import sys
import os
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WAVETUBE_DB", str(tmp_path / "test.db"))
    from app import main

    importlib.reload(main)
    main.db = main.db_module.Database(tmp_path / "test.db")
    with TestClient(main.app) as c:
        c.app_module = main  # type: ignore[attr-defined]
        yield c


def track(n: int) -> dict:
    return {
        "video_id": f"vid{n:08d}",
        "title": f"Song {n}",
        "artist": f"Artist {n}",
        "duration": 60 * n,
        "thumbnail": f"https://i.ytimg.com/vi/vid{n:08d}/hqdefault.jpg",
    }


# ---------------------------------------------------------------- basic
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_index_serves_ui(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "WaveTube" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


# ---------------------------------------------------------------- search
def test_search_empty_query_rejected(client):
    assert client.get("/api/search", params={"q": ""}).status_code == 400
    assert client.get("/api/search", params={"q": "    "}).status_code == 400
    assert client.get("/api/search").status_code == 400


def test_search_mocked(client, monkeypatch):
    async def fake_search(query, limit=15):
        assert query == "lofi hip hop"
        return [track(i) | {"duration_text": "1:00", "webpage_url": "https://youtu.be/x"} for i in range(1, limit + 1)]

    monkeypatch.setattr(client.app_module.youtube, "search", fake_search)
    r = client.get("/api/search", params={"q": "  lofi   hip hop ", "limit": 3})
    assert r.status_code == 200
    data = r.json()
    assert data["query"] == "lofi hip hop"
    assert data["count"] == 3
    assert data["results"][0]["video_id"] == "vid00000001"


def test_search_failure_returns_502(client, monkeypatch):
    from app.services.youtube import YouTubeError

    async def boom(query, limit=15):
        raise YouTubeError("network down")

    monkeypatch.setattr(client.app_module.youtube, "search", boom)
    r = client.get("/api/search", params={"q": "anything"})
    assert r.status_code == 502
    assert "network down" in r.json()["detail"]


# ---------------------------------------------------------------- playlists
def test_playlist_crud(client):
    assert client.get("/api/playlists").json() == []

    r = client.post("/api/playlists", json={"name": "  Road   Trip "})
    assert r.status_code == 201
    pl = r.json()
    assert pl["name"] == "Road Trip"
    assert pl["track_count"] == 0
    pid = pl["id"]

    assert client.post("/api/playlists", json={"name": "   "}).status_code == 422

    r = client.patch(f"/api/playlists/{pid}", json={"name": "Night Drive"})
    assert r.status_code == 200 and r.json()["name"] == "Night Drive"

    assert client.get(f"/api/playlists/{pid}").json()["name"] == "Night Drive"
    assert len(client.get("/api/playlists").json()) == 1

    assert client.delete(f"/api/playlists/{pid}").status_code == 200
    assert client.get(f"/api/playlists/{pid}").status_code == 404
    assert client.delete(f"/api/playlists/{pid}").status_code == 404
    assert client.get("/api/playlists/999").status_code == 404


def test_playlist_tracks_add_remove_reorder_clear(client):
    pid = client.post("/api/playlists", json={"name": "Mix"}).json()["id"]
    row_ids = []
    for n in range(1, 5):
        r = client.post(f"/api/playlists/{pid}/tracks", json=track(n))
        assert r.status_code == 201
        row_ids.append(r.json()["id"])

    tracks = client.get(f"/api/playlists/{pid}/tracks").json()
    assert [t["title"] for t in tracks] == ["Song 1", "Song 2", "Song 3", "Song 4"]
    assert [t["position"] for t in tracks] == [0, 1, 2, 3]

    summary = client.get("/api/playlists").json()[0]
    assert summary["track_count"] == 4
    assert summary["cover"] == track(1)["thumbnail"]
    assert len(summary["covers"]) == 4

    # reorder: reverse
    r = client.put(f"/api/playlists/{pid}/reorder", json={"track_ids": list(reversed(row_ids))})
    assert r.status_code == 200
    assert [t["title"] for t in r.json()] == ["Song 4", "Song 3", "Song 2", "Song 1"]

    # reorder with unknown id -> 400
    assert client.put(f"/api/playlists/{pid}/reorder", json={"track_ids": [9999]}).status_code == 400

    # remove one track
    r = client.delete(f"/api/playlists/{pid}/tracks/{row_ids[2]}")  # Song 3 (third inserted row)
    assert r.status_code == 200
    tracks = client.get(f"/api/playlists/{pid}/tracks").json()
    assert [t["title"] for t in tracks] == ["Song 4", "Song 2", "Song 1"]
    assert [t["position"] for t in tracks] == [0, 1, 2]
    assert client.delete(f"/api/playlists/{pid}/tracks/{row_ids[2]}").status_code == 404

    # clear playlist (keeps the playlist)
    r = client.delete(f"/api/playlists/{pid}/tracks")
    assert r.status_code == 200
    assert client.get(f"/api/playlists/{pid}/tracks").json() == []
    assert client.get(f"/api/playlists/{pid}").json()["track_count"] == 0

    # undo clear -> restore
    r = client.post(f"/api/playlists/{pid}/tracks/restore", json=[track(4), track(2), track(1)])
    assert r.status_code == 200
    assert [t["title"] for t in r.json()] == ["Song 4", "Song 2", "Song 1"]

    assert client.delete("/api/playlists/999/tracks").status_code == 404
    assert client.post("/api/playlists/999/tracks", json=track(1)).status_code == 404


# ---------------------------------------------------------------- likes
def test_likes(client):
    assert client.get("/api/likes").json() == []
    vid = track(1)["video_id"]
    r = client.post(f"/api/likes/{vid}", json=track(1))
    assert r.status_code == 200 and r.json()["liked"] is True
    client.post(f"/api/likes/{vid}", json=track(1))  # idempotent
    likes = client.get("/api/likes").json()
    assert len(likes) == 1 and likes[0]["title"] == "Song 1"
    assert client.get(f"/api/likes/{vid}").json()["liked"] is True

    r = client.post(f"/api/likes/{vid}/toggle", json=track(1))
    assert r.json()["liked"] is False

    client.post(f"/api/likes/{vid}", json=track(1))
    r = client.delete(f"/api/likes/{vid}")
    assert r.status_code == 200 and r.json()["liked"] is False
    assert client.get("/api/likes").json() == []


# ---------------------------------------------------------------- history
def test_history(client):
    assert client.get("/api/history").json() == []
    for n in (1, 2, 3):
        assert client.post("/api/history", json=track(n)).status_code == 201
    client.post("/api/history", json=track(1))  # replay moves to top, no duplicate
    hist = client.get("/api/history").json()
    assert [h["title"] for h in hist] == ["Song 1", "Song 3", "Song 2"]
    assert len(client.get("/api/history", params={"limit": 2}).json()) == 2
    assert client.delete("/api/history").status_code == 200
    assert client.get("/api/history").json() == []


# ---------------------------------------------------------------- streaming
AUDIO = bytes(range(256)) * 1024  # 256 KiB of deterministic bytes


class FakeUpstream:
    """Stands in for YouTube's googlevideo server; honours Range requests."""

    def __init__(self, statuses=None):
        self.statuses = list(statuses or [])
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(dict(request.headers))
        if self.statuses:
            status = self.statuses.pop(0)
            if status >= 400:
                return httpx.Response(status, content=b"denied")
        rng = request.headers.get("range")
        if not rng and "range" in request.url.params:
            rng = "bytes=" + request.url.params["range"]
        if rng:
            spec = rng.split("=")[1]
            start_s, _, end_s = spec.partition("-")
            start = int(start_s)
            end = int(end_s) if end_s else len(AUDIO) - 1
            if start >= len(AUDIO):
                return httpx.Response(416, headers={"Content-Range": f"bytes */{len(AUDIO)}"})
            end = min(end, len(AUDIO) - 1)
            body = AUDIO[start : end + 1]
            return httpx.Response(
                206,
                content=body,
                headers={
                    "Content-Type": "audio/mp4",
                    "Content-Range": f"bytes {start}-{end}/{len(AUDIO)}",
                    "Accept-Ranges": "bytes",
                },
            )
        return httpx.Response(200, content=AUDIO, headers={"Content-Type": "audio/mp4", "Accept-Ranges": "bytes"})


@pytest.fixture()
def fake_youtube(client, monkeypatch):
    from app.services import youtube

    youtube._stream_cache.clear()
    calls = {"resolve": 0, "force": 0}

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        calls["resolve"] += 1
        if force_refresh:
            calls["force"] += 1
        return youtube.StreamInfo(
            video_id=video_id,
            candidates=[youtube.StreamCandidate(
                url=f"https://media.example/{video_id}?clen={len(AUDIO)}",
                headers={"User-Agent": "test"}, content_type="audio/mp4", ext="m4a",
                format_id="140", protocol="https", client="default")],
        )

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    upstream = FakeUpstream()
    client.app_module.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(upstream.handler))
    return upstream, calls


def test_stream_full_200(client, fake_youtube):
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 200
    assert r.content == AUDIO
    assert r.headers["content-type"].startswith("audio/")
    assert r.headers["accept-ranges"] == "bytes"


def test_stream_range_206(client, fake_youtube):
    upstream, _ = fake_youtube
    r = client.get("/api/stream/abcdefghijk", headers={"Range": "bytes=0-65535"})
    assert r.status_code == 206
    assert r.headers["content-range"] == f"bytes 0-65535/{len(AUDIO)}"
    assert r.headers["content-length"] == "65536"
    assert r.headers["accept-ranges"] == "bytes"
    assert r.content == AUDIO[:65536]
    assert upstream.requests[0]["range"] == "bytes=0-65535"

    r = client.get("/api/stream/abcdefghijk", headers={"Range": "bytes=1000-"})
    assert r.status_code == 206
    assert r.content == AUDIO[1000:]


def test_stream_range_not_satisfiable(client, fake_youtube):
    r = client.get("/api/stream/abcdefghijk", headers={"Range": f"bytes={len(AUDIO) + 10}-"})
    assert r.status_code == 416


def test_stream_retries_after_403(client, fake_youtube):
    """A single 403 on the Range-header request falls back to the &range= query form."""
    upstream, calls = fake_youtube
    upstream.statuses = [403]
    r = client.get("/api/stream/abcdefghijk", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert r.content == AUDIO[:100]
    assert r.headers["content-range"] == f"bytes 0-99/{len(AUDIO)}"
    assert len(upstream.requests) == 2


def test_stream_persistent_403_returns_502(client, fake_youtube):
    upstream, _ = fake_youtube
    upstream.statuses = [403] * 50
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 502
    assert "403" in r.json()["detail"]


def test_stream_invalid_video_id(client):
    assert client.get("/api/stream/bad$id!").status_code == 400


def test_stream_resolve_failure_returns_502(client, monkeypatch):
    from app.services import youtube

    async def boom(video_id, force_refresh=False):
        raise youtube.YouTubeError("Video unavailable")

    monkeypatch.setattr(youtube, "resolve_stream", boom)
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 502
    assert "Video unavailable" in r.json()["detail"]


def test_stream_cache_ttl():
    import time

    from app.services import youtube

    info = youtube.StreamInfo(video_id="abcdefghijk", resolved_at=time.time())
    assert youtube._is_fresh(info)
    info.resolved_at = time.time() - youtube.STREAM_TTL_SECONDS - 1
    assert not youtube._is_fresh(info)


# ---------------------------------------------------------------- format selection / fallbacks
def _fmt(fid, ext, proto="https", acodec="mp4a.40.2", vcodec="none", abr=100, url=None):
    return {"format_id": fid, "ext": ext, "protocol": proto, "acodec": acodec, "vcodec": vcodec,
            "abr": abr, "url": url or f"https://rr.googlevideo.com/videoplayback?itag={fid}&clen=1000"}


def test_candidates_exclude_hls_and_dash_manifests():
    from app.services import youtube

    info = {"formats": [
        _fmt("233", "mp4", proto="m3u8", url="https://manifest.googlevideo.com/api/manifest/hls/x.m3u8"),
        _fmt("234", "mp4", proto="m3u8_native"),
        _fmt("140-dash", "m4a", proto="http_dash_segments"),
        _fmt("137", "mp4", acodec="none", vcodec="avc1"),  # video only
        _fmt("251", "webm", acodec="opus", abr=140),
        _fmt("140", "m4a", abr=129),
        _fmt("18", "mp4", vcodec="avc1.42001E", abr=96),
    ]}
    cands = youtube.pick_candidates(info, "default")
    ids = [c.format_id for c in cands]
    assert ids == ["251", "140", "18"]
    assert all(c.protocol == "https" for c in cands)
    assert cands[-1].audio_only is False


def test_candidate_preference_order():
    from app.services import youtube

    info = {"formats": [_fmt("139", "m4a", abr=49), _fmt("249", "webm", acodec="opus", abr=53),
                        _fmt("140", "m4a", abr=129), _fmt("250", "webm", acodec="opus", abr=70),
                        _fmt("251", "webm", acodec="opus", abr=140)]}
    assert [c.format_id for c in youtube.pick_candidates(info, "default")] == ["251", "140", "250", "249", "139"]


def test_content_type_matches_container():
    from app.services import youtube

    assert youtube._content_type({"ext": "webm", "acodec": "opus", "vcodec": "none"}) == "audio/webm"
    assert youtube._content_type({"ext": "m4a", "acodec": "mp4a.40.2", "vcodec": "none"}) == "audio/mp4"
    assert youtube._content_type({"ext": "mp4", "acodec": "mp4a.40.2", "vcodec": "avc1"}) == "video/mp4"
    assert youtube._content_type({"ext": "weird", "acodec": "opus"}) == "audio/webm"


def test_clean_error_strips_ansi():
    from app.services.youtube import clean_error

    msg = clean_error("[0;31mERROR:[0m [youtube] P5vvOZRO9JU: The page needs to be reloaded.")
    assert msg == "The page needs to be reloaded."
    assert "" not in msg


def test_client_fallback_on_reload_error(monkeypatch):
    from app.services import youtube

    tried = []

    def fake_extract(video_id, client):
        tried.append(client)
        if client is None:
            raise Exception("[0;31mERROR:[0m [youtube] x: The page needs to be reloaded.")
        return {"formats": [_fmt("251", "webm", acodec="opus")], "title": "t", "duration": 10}

    monkeypatch.setattr(youtube, "_extract_sync", fake_extract)
    monkeypatch.setattr(youtube, "_preferred_client", None)
    info = youtube._resolve_sync("abcdefghijk")
    assert tried[0] is None and tried[1] == "android_vr"
    assert info.client == "android_vr"
    assert info.candidates[0].content_type == "audio/webm"


class CandidateUpstream(FakeUpstream):
    """First candidate URL always 403, second serves audio."""

    def handler(self, request: httpx.Request) -> httpx.Response:
        if "itag=251" in str(request.url):
            self.requests.append(dict(request.headers))
            return httpx.Response(403, content=b"denied")
        return super().handler(request)


def test_stream_falls_back_to_next_candidate_format(client, monkeypatch):
    from app.services import youtube

    youtube._stream_cache.clear()

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        mk = lambda itag, ext, ct: youtube.StreamCandidate(
            url=f"https://media.example/{video_id}?itag={itag}&clen={len(AUDIO)}", headers={}, content_type=ct,
            ext=ext, format_id=itag, protocol="https", client="default")
        return youtube.StreamInfo(video_id=video_id, candidates=[mk("251", "webm", "audio/webm"), mk("140", "m4a", "audio/mp4")])

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    up = CandidateUpstream()
    client.app_module.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(up.handler))
    r = client.get("/api/stream/abcdefghijk", headers={"Range": "bytes=0-65535"})
    assert r.status_code == 206
    assert r.headers["content-type"] == "audio/mp4"
    assert r.content == AUDIO[:65536]


def test_frontend_play_button_retries_failed_audio(client):
    js = client.get("/static/app.js").text
    assert "function needsReload()" in js
    assert "audio.error" in js
    assert "stripAnsi" in js


# ---------------------------------------------------------------- Render / cookies
import base64 as _b64
import os as _os
import stat as _stat

COOKIES = b"# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tTESTCOOKIE\tabc\n"


@pytest.fixture()
def cookie_env(monkeypatch, tmp_path):
    from app.services import youtube

    for k in ("YT_COOKIES_FILE", "YT_COOKIES_B64"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(youtube, "RENDER_SECRET_COOKIES", tmp_path / "no-secret" / "cookies.txt")
    monkeypatch.setattr(youtube, "_cookie_state", {"key": None, "path": None})
    monkeypatch.setattr(youtube.tempfile, "gettempdir", lambda: str(tmp_path))
    return youtube


def test_cookies_none_by_default(cookie_env):
    assert cookie_env.get_cookies_file() is None
    assert cookie_env.cookies_configured() is False


def test_cookies_from_file_env(cookie_env, tmp_path):
    src = tmp_path / "mine.txt"
    src.write_bytes(COOKIES)
    os.chmod(src, 0o444)  # read-only, like a mounted secret
    cookie_env.os.environ["YT_COOKIES_FILE"] = str(src)
    path = cookie_env.get_cookies_file()
    assert path and Path(path) != src
    assert Path(path).read_bytes().endswith(COOKIES)
    assert _stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert os.access(path, os.W_OK)
    assert cookie_env.cookies_configured() is True
    os.chmod(src, 0o644)


def test_cookies_from_base64(cookie_env):
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    path = cookie_env.get_cookies_file()
    assert path and b"TESTCOOKIE" in Path(path).read_bytes()
    assert cookie_env.get_cookies_file() == path  # decoded once, reused


def test_cookies_invalid_base64_ignored(cookie_env):
    cookie_env.os.environ["YT_COOKIES_B64"] = "not base64!!"
    assert cookie_env.get_cookies_file() is None


def test_cookies_autodetect_render_secret(cookie_env, tmp_path):
    secret = tmp_path / "etc-secrets" / "cookies.txt"
    secret.parent.mkdir()
    secret.write_bytes(COOKIES)
    cookie_env.RENDER_SECRET_COOKIES = secret
    assert cookie_env.cookies_configured() is True
    secret.write_bytes(b"")  # empty file is ignored
    assert cookie_env.cookies_configured() is False


def test_cookiefile_passed_to_ytdlp(cookie_env, monkeypatch):
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    seen = []

    class FakeYDL:
        def __init__(self, opts):
            seen.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {"entries": [], "formats": []}

    monkeypatch.setattr(cookie_env.yt_dlp, "YoutubeDL", FakeYDL)
    cookie_env._search_sync("anything", 3)
    cookie_env._extract_sync("abcdefghijk", None)
    assert len(seen) == 2 and all("cookiefile" in o for o in seen)


def test_cookie_clients_skip_unsupported(cookie_env, monkeypatch):
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    monkeypatch.setattr(cookie_env, "_preferred_client", None)
    order = cookie_env._client_order_for_request()
    assert "android_vr" not in order and "ios" not in order and None in order


def test_health_reports_cookie_status(client, cookie_env):
    data = client.get("/api/health").json()
    assert data["cookies_configured"] is False
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    data = client.get("/api/health").json()
    assert data["cookies_configured"] is True
    assert "TESTCOOKIE" not in str(data) and "wavetube-cookies" not in str(data)


# ---------------------------------------------------------------- JS runtime (Deno)
def _fake_exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    os.chmod(path, 0o755)
    return path


@pytest.fixture()
def js_env(monkeypatch, tmp_path):
    from app.services import youtube

    monkeypatch.delenv("YT_JS_RUNTIME_PATH", raising=False)
    root = tmp_path / "project"
    home = tmp_path / "home"
    pathdir = tmp_path / "pathbin"
    for d in (root, home, pathdir):
        d.mkdir()
    monkeypatch.setattr(youtube, "PROJECT_ROOT", root)
    monkeypatch.setattr(youtube.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("PATH", str(pathdir))
    # Hide the Deno binary shipped by the `deno` pip package (lives next to the Python executable).
    pybin = tmp_path / "pybin"
    pybin.mkdir()
    monkeypatch.setattr(youtube.sys, "executable", str(pybin / "python"))
    monkeypatch.setattr(youtube.sysconfig, "get_path", lambda name, *a, **k: str(pybin))
    monkeypatch.setitem(sys.modules, "deno", None)
    youtube._js_test_dirs = (root, home, pathdir)  # type: ignore[attr-defined]
    return youtube


def test_detect_js_runtime_none(js_env):
    assert js_env.detect_js_runtime() == (None, None)
    assert js_env.js_runtime_name() is None


def test_detect_js_runtime_priority(js_env, tmp_path):
    root, home, pathdir = js_env._js_test_dirs
    node = _fake_exe(pathdir / "node")
    assert js_env.detect_js_runtime() == ("node", str(node))
    deno_path = _fake_exe(pathdir / "deno")
    assert js_env.detect_js_runtime() == ("deno", str(deno_path))
    home_deno = _fake_exe(home / ".deno" / "bin" / "deno")
    assert js_env.detect_js_runtime() == ("deno", str(home_deno))
    proj_deno = _fake_exe(root / ".deno" / "bin" / "deno")
    assert js_env.detect_js_runtime() == ("deno", str(proj_deno))
    custom = _fake_exe(tmp_path / "custom" / "deno")
    js_env.os.environ["YT_JS_RUNTIME_PATH"] = str(custom)
    assert js_env.detect_js_runtime() == ("deno", str(custom))


def test_detect_js_runtime_ignores_bad_env_and_non_executable(js_env, tmp_path):
    root, home, pathdir = js_env._js_test_dirs
    js_env.os.environ["YT_JS_RUNTIME_PATH"] = str(tmp_path / "missing" / "deno")
    not_exec = root / ".deno" / "bin" / "deno"
    not_exec.parent.mkdir(parents=True)
    not_exec.write_text("")
    os.chmod(not_exec, 0o644)
    assert js_env.detect_js_runtime() == (None, None)


def test_js_runtime_options_wired_into_ytdlp(js_env, monkeypatch, tmp_path):
    root, home, pathdir = js_env._js_test_dirs
    proj_deno = _fake_exe(root / ".deno" / "bin" / "deno")
    seen = []

    class FakeYDL:
        def __init__(self, opts):
            seen.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {"entries": [], "formats": []}

    real_ydl = js_env.yt_dlp.YoutubeDL
    monkeypatch.setattr(js_env.yt_dlp, "YoutubeDL", FakeYDL)
    js_env._search_sync("anything", 3)
    js_env._extract_sync("abcdefghijk", None)
    assert len(seen) == 2
    for o in seen:
        assert o["js_runtimes"] == {"deno": {"path": str(proj_deno)}}
        assert o["remote_components"] == ["ejs:github"]
    assert seen[1]["ignore_no_formats_error"] is True
    assert "format" not in seen[1]

    # Options are accepted by the real yt-dlp option validation.
    import yt_dlp

    with real_ydl({"quiet": True, **{k: seen[1][k] for k in ("js_runtimes", "remote_components")}}) as ydl:
        assert "deno" in ydl.params["js_runtimes"]


def test_no_js_runtime_leaves_options_unset(js_env, monkeypatch):
    opts: dict = {}
    assert js_env._apply_js_runtime(opts) is None
    assert "js_runtimes" not in opts and "remote_components" not in opts


def test_cookie_client_chain_includes_default_and_web(cookie_env, monkeypatch):
    monkeypatch.setattr(cookie_env, "_preferred_client", None)
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    order = cookie_env._client_order_for_request()
    assert order[0] is None and "web" in order and "tv_samsung" in order
    assert "android_vr" not in order and "ios" not in order


def test_health_reports_js_runtime(client, js_env):
    data = client.get("/api/health").json()
    assert data["js_runtime"] is None
    root, home, pathdir = js_env._js_test_dirs
    proj_deno = _fake_exe(root / ".deno" / "bin" / "deno")
    data = client.get("/api/health").json()
    assert data["js_runtime"] == "deno"
    assert str(proj_deno) not in str(data) and str(root) not in str(data)


# ---------------------------------------------------------------- Docker / HLS fallback
def _hls(fid, proto="m3u8_native", acodec=None, vcodec="none", audio_ext="mp4", height=None, note=None, tbr=None):
    f = {"format_id": fid, "ext": "mp4", "protocol": proto, "acodec": acodec, "vcodec": vcodec,
         "audio_ext": audio_ext, "height": height, "tbr": tbr,
         "url": f"https://manifest.googlevideo.com/api/manifest/hls_playlist/itag/{fid}/index.m3u8"}
    if note:
        f["format_note"] = note
    return f


def test_hls_candidates_ordering_when_only_hls():
    from app.services import youtube

    info = {"formats": [
        _hls("232", acodec="none", vcodec="avc1.64001F", audio_ext="none", height=720, tbr=380),
        _hls("602", acodec="none", vcodec="vp09", audio_ext="none", height=144, tbr=100),  # video only
        _hls("93", proto="m3u8", acodec="mp4a.40.2", vcodec="avc1", height=360, tbr=500),
        _hls("91", proto="m3u8", acodec="mp4a.40.5", vcodec="avc1", height=144, tbr=100),
        _hls("233", note="Default, low"),
        _hls("234", note="Default, high"),
        _fmt("140-dash", "m4a", proto="http_dash_segments"),
    ]}
    assert youtube.pick_candidates(info, "default") == []
    hls = youtube.pick_hls_candidates(info, "default")
    assert [c.format_id for c in hls] == ["234", "233", "91", "93"]
    assert all(c.is_hls for c in hls)
    assert hls[0].audio_only is True and hls[-1].audio_only is False
    summary = youtube.format_summary(info)
    assert "hls=6" in summary and "233:m3u8_native" in summary


def test_resolve_uses_hls_when_no_direct(monkeypatch):
    from app.services import youtube

    monkeypatch.setattr(youtube, "cookies_configured", lambda: False)
    monkeypatch.setattr(youtube, "_preferred_client", None)
    monkeypatch.setattr(youtube, "_extract_sync", lambda vid, client, use_cookies=True: {
        "formats": [_hls("234", note="Default, high")], "title": "t", "duration": 5})
    info = youtube._resolve_sync("abcdefghijk")
    assert info.candidates == [] and [c.format_id for c in info.hls_candidates] == ["234"]
    assert youtube._usable(info)


def test_cookie_clients_then_cookieless_android_vr(cookie_env, monkeypatch):
    cookie_env.os.environ["YT_COOKIES_B64"] = _b64.b64encode(COOKIES).decode()
    monkeypatch.setattr(cookie_env, "_preferred_client", None)
    tried = []

    def fake_extract(video_id, client, use_cookies=True):
        tried.append((client, use_cookies))
        if client == "android_vr" and not use_cookies:
            return {"formats": [_fmt("18", "mp4", vcodec="avc1")]}
        return {"formats": []}

    monkeypatch.setattr(cookie_env, "_extract_sync", fake_extract)
    info = cookie_env._resolve_sync("abcdefghijk")
    assert tried[:5] == [(None, True), ("web", True), ("tv_samsung", True), ("web_safari", True), ("tv", True)]
    assert tried[-1] == ("android_vr", False)
    assert info.candidates and info.client == "android_vr (no cookies)"


def test_health_reports_ffmpeg(client, monkeypatch):
    from app.services import youtube

    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: "/usr/bin/ffmpeg")
    assert client.get("/api/health").json()["ffmpeg_available"] is True
    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: None)
    assert client.get("/api/health").json()["ffmpeg_available"] is False


def _fake_ffmpeg(tmp_path, body: bytes) -> Path:
    """A fake ffmpeg: records its pid, writes `body` to stdout (or nothing if body is empty)."""
    script = tmp_path / f"fake_ffmpeg_{len(body)}"
    payload = tmp_path / f"payload_{len(body)}.bin"
    payload.write_bytes(body)
    pidfile = tmp_path / "pids.txt"
    script.write_text(
        "#!/bin/sh\n"
        f"echo $$ >> {pidfile}\n"
        + (f"cat {payload}\n" if body else "echo 'boom: bad url' >&2\nexit 1\n")
    )
    os.chmod(script, 0o755)
    return script


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Zombies still respond to kill(pid, 0); check /proc state.
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except OSError:
        return True


def _hls_info(video_id, direct=None):
    from app.services import youtube

    hls = youtube.StreamCandidate(
        url="https://manifest.googlevideo.com/api/manifest/hls_playlist/itag/234/index.m3u8",
        headers={"User-Agent": "UA", "Referer": "https://www.youtube.com/"}, content_type="audio/mpeg",
        ext="mp4", format_id="234", protocol="m3u8_native", client="default", is_hls=True)
    return youtube.StreamInfo(video_id=video_id, candidates=list(direct or []), hls_candidates=[hls])


def _wait_dead(pids, timeout=5.0):
    import time

    end = time.time() + timeout
    while time.time() < end and any(_pid_alive(p) for p in pids):
        time.sleep(0.1)
    return not any(_pid_alive(p) for p in pids)


MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 4000


def test_stream_hls_fallback_when_no_direct(client, monkeypatch, tmp_path):
    import sys

    if sys.platform == "win32":
        pytest.skip("fake ffmpeg shell script")
    from app.services import youtube

    fake = _fake_ffmpeg(tmp_path, MP3)
    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: str(fake))

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        info = _hls_info(video_id)
        youtube._stream_cache[video_id] = info
        return info

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg"
    assert r.headers["accept-ranges"] == "none"
    assert r.content.startswith(b"ID3") and MP3[:64] == r.content[:64]
    pids = [int(x) for x in (tmp_path / "pids.txt").read_text().split()]
    assert pids and _wait_dead(pids), "ffmpeg process was not cleaned up"


def test_stream_hls_fallback_after_direct_403(client, monkeypatch, tmp_path):
    import sys

    if sys.platform == "win32":
        pytest.skip("fake ffmpeg shell script")
    from app.services import youtube

    fake = _fake_ffmpeg(tmp_path, MP3)
    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: str(fake))
    monkeypatch.setattr("app.main.RETRY_BUDGET_SECONDS", 0.0)
    direct = youtube.StreamCandidate(url="https://media.example/a?itag=140&clen=100", headers={}, content_type="audio/mp4",
                                     ext="m4a", format_id="140", protocol="https", client="default")

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        info = _hls_info(video_id, [direct])
        youtube._stream_cache[video_id] = info
        return info

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    client.app_module.app.state.http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(403, content=b"denied")))
    r = client.get("/api/stream/abcdefghijk", headers={"Range": "bytes=0-1000"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
    assert r.content.startswith(b"ID3")
    pids = [int(x) for x in (tmp_path / "pids.txt").read_text().split()]
    assert _wait_dead(pids)


def test_stream_hls_ffmpeg_failure_returns_502(client, monkeypatch, tmp_path):
    import sys

    if sys.platform == "win32":
        pytest.skip("fake ffmpeg shell script")
    from app.services import youtube

    fake = _fake_ffmpeg(tmp_path, b"")
    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: str(fake))

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        info = _hls_info(video_id)
        youtube._stream_cache[video_id] = info
        return info

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 502


def test_stream_hls_without_ffmpeg_returns_502(client, monkeypatch):
    from app.services import youtube

    monkeypatch.setattr(youtube, "detect_ffmpeg", lambda: None)

    async def fake_resolve(video_id, force_refresh=False, skip_clients=None):
        info = _hls_info(video_id)
        youtube._stream_cache[video_id] = info
        return info

    monkeypatch.setattr(youtube, "resolve_stream", fake_resolve)
    r = client.get("/api/stream/abcdefghijk")
    assert r.status_code == 502
    assert "ffmpeg" in r.json()["detail"]


def test_ffmpeg_command_passes_headers():
    from app import main
    from app.services import youtube

    cand = _hls_info("abcdefghijk").hls_candidates[0]
    cmd = main._ffmpeg_command("/usr/bin/ffmpeg", cand)
    assert cmd[-8:] == ["-vn", "-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", "pipe:1"]
    assert cmd[cmd.index("-user_agent") + 1] == "UA"
    assert cmd[cmd.index("-headers") + 1] == "Referer: https://www.youtube.com/\r\n"
    assert "-reconnect" in cmd and cand.url in cmd
