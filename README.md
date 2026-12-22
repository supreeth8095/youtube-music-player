# WaveTube — Ad-free YouTube Music Player

A local web app that lets you **search YouTube by song name**, play songs instantly with **on-the-fly audio streaming** (no MP3 downloads, no ads), and manage **playlists, liked songs and listening history** — all in a modern dark music-player UI.

Built with **Python + FastAPI + yt-dlp** on the backend and a **zero-build HTML/CSS/JS** frontend. No Node.js/npm, no VLC, and no database server required.

---

## Features

- 🔎 **Search by song name** like YouTube (`/` focuses the search bar), with mood/genre chips on Home (Lo-fi Chill, Bollywood Hits, Acoustic, Synthwave, Focus Piano, Deep House, …).
- ▶️ **On-the-fly streaming** — audio is proxied in small chunks to the browser's native HTML5 `<audio>` player. Nothing is saved to disk. Seeking works (HTTP Range requests).
- 📃 **Playlist management** — create, view, rename, delete, **add** tracks (from the “+” picker on any song), **remove** tracks, **reorder** (move up/down buttons or drag & drop) and **Clear playlist** (with confirmation and an **Undo** toast).
- 🔁 **Sequential playlist playback** — *Play All* or clicking any track in a playlist / Liked Songs / search results loads that whole list **in order into the queue** and **automatically advances** to the next track when one finishes. Stream errors show a toast and automatically skip to the next track (or offer *Retry* at the end of the queue).
- ❤️ **Liked Songs** and 🕘 **Recently Played**.
- 🎛️ **Player bar** — artwork, title, channel, like, shuffle, previous, play/pause, next, repeat (off / all / one), seekable progress bar with elapsed/total time, volume + mute, and a **Queue** drawer (Now playing / Next up, jump to a track, remove, clear).
- ⌨️ **Keyboard shortcuts**, loading skeletons, toast notifications and clear error states.
- 💾 Library stored locally in SQLite (`data/library.db`, created automatically).
- 📱 Responsive layout for smaller screens.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.10+, FastAPI, Uvicorn |
| YouTube access | yt-dlp (search + resolving the direct audio stream URL) |
| Streaming proxy | httpx (`AsyncClient`, streamed responses, Range forwarding) |
| Storage | SQLite via Python's standard `sqlite3` |
| Frontend | Plain HTML, CSS and JavaScript (no build step) |
| Tests | pytest + FastAPI `TestClient` |

## How on-the-fly streaming works

1. When you press play, the browser's `<audio>` element sets its source to `/api/stream/{video_id}`.
2. The backend uses **yt-dlp** (`download=False`) to extract the list of **direct HTTPS audio stream URLs** for that video. HLS (`m3u8`) and DASH manifest formats are ignored because the browser's `<audio>` element cannot play them directly. Candidates are ordered by preference (Opus/WebM itag 251 → AAC/M4A itag 140 → 250 → 249 → 139, with progressive muxed MP4 as a last resort) and cached in memory for 20 minutes, so seeking or replaying doesn't call yt-dlp again. If YouTube's default player client fails (for example with *"The page needs to be reloaded"*), WaveTube automatically retries extraction with other clients (`android_vr`, `tv_samsung`, `ios`, `web_safari`, `tv`). No cookies, Deno or Node.js are required for local use.
3. FastAPI then **proxies** that stream with `httpx`: it forwards the browser's `Range` header to YouTube and streams the response back in 64 KB chunks, preserving `206 Partial Content`, `Content-Range`, `Content-Length` and `Accept-Ranges: bytes`. YouTube sometimes answers individual stream URLs with a temporary **HTTP 403**. When that happens the proxy tries the same format with the `range=` query form, then the next candidate format, retries, and finally re-resolves fresh URLs (also trying other player clients) before giving up. The `Content-Type` sent to the browser always matches the actual container (`audio/webm` or `audio/mp4`).
4. The browser's **native HTML5 `<audio>` player** plays the chunks as they arrive and requests further byte ranges when you seek.
5. **HLS fallback:** if no client returns a direct HTTPS audio format, or every direct format keeps being refused, and `ffmpeg` is installed, WaveTube takes YouTube's HLS (`m3u8`) audio (audio-only renditions first, then low-resolution muxed ones) and pipes it through `ffmpeg` (`-vn -c:a libmp3lame -b:a 128k -f mp3 pipe:1`). The MP3 bytes are streamed to the browser as they are produced (`200 OK`, `audio/mpeg`, `Accept-Ranges: none`), with nothing written to disk. WaveTube waits for ffmpeg's first audio bytes before answering, so a broken HLS URL moves on to the next candidate or returns a clean error instead of an empty response. The ffmpeg process is stopped and reaped when the track ends or the listener skips/disconnects. HLS playback is a continuous stream, so seeking inside the track is not available in this mode.

Because of this, **no VLC installation is needed** and **no full MP3 files are downloaded** — audio only ever passes through memory.

> Note: yt-dlp accesses YouTube outside the official YouTube API. Use WaveTube for personal listening and respect YouTube's Terms of Service and copyright.

## Project structure

```
youtube-music-player/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app: API routes, streaming proxy, static frontend
│   ├── db.py                # SQLite persistence (playlists, likes, history)
│   ├── schemas.py           # Pydantic models
│   ├── services/
│   │   ├── __init__.py
│   │   └── youtube.py       # yt-dlp search + cached stream URL resolver
│   └── static/
│       ├── index.html       # UI markup
│       ├── styles.css       # Dark music-player theme
│       └── app.js           # UI logic, queue & playback engine
├── data/                    # library.db is created here on first start
├── tests/
│   └── test_api.py          # pytest suite (no network needed)
├── Dockerfile               # Render Docker image (Python 3.12 + Deno + ffmpeg)
├── .dockerignore
├── render.yaml              # Render Blueprint (runtime: docker)
├── requirements.txt
├── run.py                   # python run.py
├── pytest.ini
└── README.md
```

## Setup & run

Requires **Python 3.10 or newer** (`python --version`).

### macOS / Linux

```bash
cd youtube-music-player
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

### Windows (PowerShell)

```powershell
cd youtube-music-player
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

(On Windows CMD use `.venv\Scripts\activate.bat` instead of `Activate.ps1`.)

Then open **http://127.0.0.1:8000** in your browser.

Alternative start command: `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
Optional environment variables for `run.py`: `WAVETUBE_PORT` (default `8000`), `WAVETUBE_HOST` (default `127.0.0.1`), `WAVETUBE_RELOAD=0` to disable auto-reload. `WAVETUBE_DB` changes the database file location.

## Using the app

- **Search**: type a song name and press Enter (or press `/` anywhere to jump to the search bar).
- **Play**: click a song row. The list you clicked in (search results, playlist, Liked Songs, Recently Played) becomes the queue, starting at that song, and plays sequentially.
- **Play All / Shuffle**: buttons at the top of search results and in playlist headers.
- **Add to playlist**: hover a song and click **+**, then pick a playlist or create a new one.
- **Queue**: hover a song and click the queue icon to append it; open the Queue drawer from the player bar.
- **Playlists**: open one from the sidebar to Play All, Rename, **Clear playlist**, Delete, reorder (arrows or drag the grip handle) or remove songs.

## Keyboard shortcuts

| Key | Action |
|---|---|
| `/` | Focus the search bar |
| `Space` | Play / pause (when not typing in a field) |
| `←` / `→` | Seek backward / forward 5 seconds |
| `Shift` + `N` | Next track |
| `Shift` + `P` | Previous track |
| `M` | Mute / unmute |
| `Esc` | Close dialogs / leave the search field |

## API overview

Interactive docs: http://127.0.0.1:8000/docs

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Health check + yt-dlp version |
| GET | `/api/search?q=...&limit=15` | Search YouTube (400 if `q` is empty, 502 if YouTube fails) |
| GET | `/api/stream/{video_id}` | Stream audio (supports `Range`; 200 or 206) |
| GET | `/api/playlists` | List playlists with track counts and cover art |
| POST | `/api/playlists` | Create playlist `{"name": "..."}` |
| GET | `/api/playlists/{id}` | Playlist details with tracks |
| PATCH / PUT | `/api/playlists/{id}` | Rename playlist `{"name": "..."}` |
| DELETE | `/api/playlists/{id}` | Delete playlist |
| GET | `/api/playlists/{id}/tracks` | List tracks |
| POST | `/api/playlists/{id}/tracks` | Add a track |
| DELETE | `/api/playlists/{id}/tracks` | **Clear playlist** (removes all tracks, keeps the playlist) |
| POST | `/api/playlists/{id}/tracks/restore` | Undo a clear (re-append a list of tracks) |
| DELETE | `/api/playlists/{id}/tracks/{track_id}` | Remove one track (`track_id` is the row id) |
| PUT | `/api/playlists/{id}/reorder` | Reorder `{"track_ids": [3, 1, 2]}` |
| GET | `/api/likes` | Liked songs |
| POST / DELETE | `/api/likes/{video_id}` | Like / unlike |
| POST | `/api/likes/{video_id}/toggle` | Toggle like |
| GET | `/api/history?limit=50` | Recently played |
| POST | `/api/history` | Record a play |
| DELETE | `/api/history` | Clear history |

## Tests

```bash
pytest -q
```

The suite covers health, the UI, search validation and mocked search, playlist CRUD, add/remove/reorder/clear/restore of tracks, likes, history, and stream proxying including `Range` → `206`, 403 fallbacks, format-candidate selection (excluding HLS/DASH manifests), Content-Type matching, player-client fallback and ANSI-free error messages. It does not need internet access.

## Troubleshooting

- **Search or playback suddenly stops working / “Sign in to confirm you're not a bot” / format errors** — YouTube changes frequently. Update yt-dlp and restart:
  ```bash
  pip install -U "yt-dlp[default]"
  ```
- **Port 8000 already in use** — run `WAVETUBE_PORT=8080 python run.py` (PowerShell: `$env:WAVETUBE_PORT=8080; python run.py`).
- **No sound** — check the volume slider / mute button in the player bar and your system volume.
- **A song won't play** — some videos are region-locked, age-restricted, private or live streams. WaveTube shows a toast with the real reason and skips to the next track in the queue. Click **Play** (or the toast's **Retry**) to reload the current track.
- **Watch the terminal** — the server logs every resolve and stream attempt, e.g. `resolve P5vvOZRO9JU: client default ok ...` and `stream P5vvOZRO9JU: itag 251 webm/https via default (Range header) -> HTTP 206 audio/webm`. If playback fails, these lines show which format/client YouTube refused.
- **Optional: install Deno** — recent yt-dlp versions use a JavaScript runtime (Deno) to solve YouTube's signature challenges. WaveTube detects Deno automatically (including one installed in `~/.deno/bin` or on `PATH`, or Node on `PATH`) and works without it by falling back across player clients, but it is recommended when you use YouTube cookies. On Render, the `Dockerfile` installs it for you.
- **Reset the library** — stop the app and delete `data/library.db` (it is recreated on the next start).
- **ffmpeg is optional locally** — WaveTube plays YouTube's native direct audio streams without it. If direct streams are unavailable and `ffmpeg` is installed, WaveTube falls back to YouTube's HLS (`m3u8`) audio and converts it to MP3 on the fly (nothing is saved to disk). The Render Docker image includes ffmpeg.

## Deploying to Render (Docker)

WaveTube runs on Render as a **Docker** web service. The included `Dockerfile` builds a `python:3.12-slim` image that contains:

- **Deno** in `/usr/local/bin/deno`: the JavaScript runtime yt-dlp needs to solve YouTube's signature challenges, especially when YouTube cookies are used.
- **ffmpeg**: used for the HLS (`m3u8`) fallback, which converts HLS audio to MP3 and streams it on the fly.

`render.yaml` is a Render Blueprint set to `runtime: docker`, so Render builds the `Dockerfile` and ignores any Python build/start commands. `.dockerignore` keeps caches, local data and virtualenvs out of the image.

### Switching an existing Render service to Docker

Render does not let you change a service's runtime/language after it is created, and an existing Python service keeps its own Build/Start commands from the dashboard (that is why an updated `render.yaml` had no effect). Create a new Docker service from the same repository:

1. Upload the updated project (including `Dockerfile`, `.dockerignore` and `render.yaml`) to the GitHub repository.
2. In the Render Dashboard choose **New → Web Service**, connect the same repository, and set:
   - **Language / Runtime:** `Docker`
   - **Dockerfile Path:** `./Dockerfile`
   - **Instance type:** Free (or your choice)
   - **Health Check Path:** `/api/health`
   - Leave Build/Start commands empty; the Dockerfile's `CMD` starts uvicorn on `$PORT`.
3. If you use YouTube cookies, add the same **Secret File** again: **Environment → Secret Files → Add Secret File**, filename `cookies.txt`, same contents. Secret Files belong to one service, so the new service needs its own copy.
4. Deploy, then open `https://<new-app>.onrender.com/api/health` and check for `"js_runtime": "deno"`, `"ffmpeg_available": true` and, if cookies are used, `"cookies_configured": true`.
5. Once the new service works, suspend or delete the old Python service.

Alternatively, use **New → Blueprint**: Render reads `render.yaml` and creates a Docker service named `wavetube`.

### Creating a new Docker Web Service

Choose **New → Web Service**, connect the repository, select **Docker** as the runtime, keep the Dockerfile path `./Dockerfile`, set the health check path to `/api/health`, and deploy.

### Checking the deploy

The startup logs show:

```
JavaScript runtime for yt-dlp: deno
YouTube cookies configured: True
ffmpeg available: True (HLS fallback enabled)
```

If playback fails, the logs show what each player client returned, e.g. `client web returned no direct (https) audio formats (formats=3, direct=0, hls=0, sample ...)` and whether the HLS fallback was used (`HLS fallback ... -> ffmpeg MP3 pipe started`).

### 3. YouTube cookies (only if YouTube blocks the server)

YouTube sometimes challenges requests from cloud/datacenter IPs ("Sign in to confirm you're not a bot"), which makes search or playback fail on Render even though it works locally. Supplying YouTube cookies from a logged-in browser session usually fixes this.

WaveTube looks for cookies in this order:

1. **`YT_COOKIES_FILE`** — environment variable with the path to a Netscape-format `cookies.txt`.
2. **`YT_COOKIES_B64`** — environment variable containing the `cookies.txt` content encoded as base64.
3. **`/etc/secrets/cookies.txt`** — Render's default location for **Secret Files**; detected automatically.

**Using a Render Secret File (easiest):**

1. Export YouTube cookies in Netscape format with a browser extension such as "Get cookies.txt LOCALLY" while logged in to YouTube (see the [yt-dlp cookie guide](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies)).
2. In the Render service open **Environment → Secret Files → Add Secret File**, set the filename to `cookies.txt` and paste the file contents.
3. Save. Render redeploys and WaveTube picks up `/etc/secrets/cookies.txt` automatically.

**Using `YT_COOKIES_B64`:**

```bash
# macOS / Linux
base64 -w 0 cookies.txt      # macOS: base64 -i cookies.txt
```

```powershell
# Windows PowerShell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("cookies.txt"))
```

Add the result as the environment variable `YT_COOKIES_B64` in Render.

Check `https://<your-app>.onrender.com/api/health`: it should report both `"cookies_configured": true` (when cookies are loaded) and `"js_runtime": "deno"`. It never reveals cookie contents or filesystem paths. If `js_runtime` is `null`, Deno was not installed; check that the build command installed it and redeploy.

> **Security:** cookies grant access to the Google account they belong to. Use a **secondary/throwaway Google account**, never your main one, and don't commit `cookies.txt` to GitHub. WaveTube copies the cookies into a private temporary file because yt-dlp needs to write to the cookie file and Render Secret Files are read-only.

### 4. Free-tier notes

- Playlists, liked songs and history are stored in the local SQLite file `data/library.db`. On Render's free tier the filesystem is **ephemeral**: the library resets on every redeploy, restart, or when the service spins down after inactivity. To keep it, attach a **Render Disk** (paid) mounted at e.g. `/var/data` and set `WAVETUBE_DB=/var/data/library.db`.
- Free services sleep after inactivity, so the first request after a pause can take up to a minute.
- `run.py` also works on Render: it binds to `0.0.0.0` and disables auto-reload when the `RENDER` environment variable is present, and respects `HOST` and `PORT`.
