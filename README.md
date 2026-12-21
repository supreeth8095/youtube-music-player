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
2. The backend uses **yt-dlp** (`download=False`) to extract the list of **direct HTTPS audio stream URLs** for that video. HLS (`m3u8`) and DASH manifest formats are ignored because the browser's `<audio>` element cannot play them directly. Candidates are ordered by preference (Opus/WebM itag 251 → AAC/M4A itag 140 → 250 → 249 → 139, with progressive muxed MP4 as a last resort) and cached in memory for 20 minutes, so seeking or replaying doesn't call yt-dlp again. If YouTube's default player client fails (for example with *"The page needs to be reloaded"*), WaveTube automatically retries extraction with other clients (`android_vr`, `tv_samsung`, `ios`, `web_safari`, `tv`). No cookies, Deno or Node.js are required.
3. FastAPI then **proxies** that stream with `httpx`: it forwards the browser's `Range` header to YouTube and streams the response back in 64 KB chunks, preserving `206 Partial Content`, `Content-Range`, `Content-Length` and `Accept-Ranges: bytes`. YouTube sometimes answers individual stream URLs with a temporary **HTTP 403**. When that happens the proxy tries the same format with the `range=` query form, then the next candidate format, retries, and finally re-resolves fresh URLs (also trying other player clients) before giving up. The `Content-Type` sent to the browser always matches the actual container (`audio/webm` or `audio/mp4`).
4. The browser's **native HTML5 `<audio>` player** plays the chunks as they arrive and requests further byte ranges when you seek.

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
- **Optional: install Deno** — recent yt-dlp versions recommend a JavaScript runtime (Deno) for YouTube extraction. WaveTube works without it by falling back across player clients, but installing Deno can make extraction more robust if YouTube changes again.
- **Reset the library** — stop the app and delete `data/library.db` (it is recreated on the next start).
- **ffmpeg is not required** — WaveTube never converts or downloads audio; the browser plays YouTube's native audio streams.
