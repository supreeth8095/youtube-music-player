"""SQLite persistence for playlists, liked songs and play history (stdlib sqlite3)."""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "library.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS playlists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id  INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    video_id     TEXT NOT NULL,
    title        TEXT NOT NULL,
    artist       TEXT NOT NULL,
    duration     INTEGER,
    thumbnail    TEXT,
    position     INTEGER NOT NULL,
    added_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_pl ON playlist_tracks(playlist_id, position);

CREATE TABLE IF NOT EXISTS likes (
    video_id   TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    artist     TEXT NOT NULL,
    duration   INTEGER,
    thumbnail  TEXT,
    liked_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id   TEXT NOT NULL,
    title      TEXT NOT NULL,
    artist     TEXT NOT NULL,
    duration   INTEGER,
    thumbnail  TEXT,
    played_at  TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def format_duration(seconds: Optional[int]) -> Optional[str]:
    if seconds is None:
        return None
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return None
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def thumb_for(video_id: str, thumbnail: Optional[str] = None) -> str:
    return thumbnail or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


class Database:
    """Small thread-safe wrapper around sqlite3 (one short-lived connection per operation)."""

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path or os.environ.get("WAVETUBE_DB") or DEFAULT_DB_PATH)
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ setup
    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with self._lock:
                yield conn
                conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # -------------------------------------------------------------- playlists
    def _playlist_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        covers = [
            thumb_for(r["video_id"], r["thumbnail"])
            for r in conn.execute(
                "SELECT video_id, thumbnail FROM playlist_tracks WHERE playlist_id=? ORDER BY position, id LIMIT 4",
                (row["id"],),
            )
        ]
        count = conn.execute(
            "SELECT COUNT(*) FROM playlist_tracks WHERE playlist_id=?", (row["id"],)
        ).fetchone()[0]
        return {
            "id": row["id"],
            "name": row["name"],
            "track_count": count,
            "cover": covers[0] if covers else None,
            "covers": covers,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_playlists(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM playlists ORDER BY updated_at DESC, id DESC").fetchall()
            return [self._playlist_row(conn, r) for r in rows]

    def create_playlist(self, name: str) -> dict[str, Any]:
        ts = now_iso()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO playlists(name, created_at, updated_at) VALUES (?,?,?)", (name, ts, ts)
            )
            row = conn.execute("SELECT * FROM playlists WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._playlist_row(conn, row)

    def get_playlist(self, playlist_id: int) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
            if row is None:
                return None
            data = self._playlist_row(conn, row)
            data["tracks"] = self._tracks(conn, playlist_id)
            return data

    def rename_playlist(self, playlist_id: int, name: str) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE playlists SET name=?, updated_at=? WHERE id=?", (name, now_iso(), playlist_id)
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
            data = self._playlist_row(conn, row)
            data["tracks"] = self._tracks(conn, playlist_id)
            return data

    def delete_playlist(self, playlist_id: int) -> bool:
        with self._conn() as conn:
            conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (playlist_id,))
            cur = conn.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
            return cur.rowcount > 0

    def playlist_exists(self, playlist_id: int) -> bool:
        with self._conn() as conn:
            return conn.execute("SELECT 1 FROM playlists WHERE id=?", (playlist_id,)).fetchone() is not None

    # -------------------------------------------------------- playlist tracks
    def _tracks(self, conn: sqlite3.Connection, playlist_id: int) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM playlist_tracks WHERE playlist_id=? ORDER BY position, id", (playlist_id,)
        ).fetchall()
        return [self._track_row(r) for r in rows]

    @staticmethod
    def _track_row(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d.pop("playlist_id", None)
        d["thumbnail"] = thumb_for(d["video_id"], d.get("thumbnail"))
        d["duration_text"] = format_duration(d.get("duration"))
        d["webpage_url"] = f"https://www.youtube.com/watch?v={d['video_id']}"
        return d

    def get_playlist_tracks(self, playlist_id: int) -> Optional[list[dict[str, Any]]]:
        if not self.playlist_exists(playlist_id):
            return None
        with self._conn() as conn:
            return self._tracks(conn, playlist_id)

    def add_playlist_track(self, playlist_id: int, track: dict[str, Any]) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM playlists WHERE id=?", (playlist_id,)).fetchone() is None:
                return None
            pos = conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 FROM playlist_tracks WHERE playlist_id=?",
                (playlist_id,),
            ).fetchone()[0]
            cur = conn.execute(
                """INSERT INTO playlist_tracks(playlist_id, video_id, title, artist, duration, thumbnail, position, added_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    playlist_id,
                    track["video_id"],
                    track.get("title") or "Untitled",
                    track.get("artist") or "Unknown artist",
                    track.get("duration"),
                    track.get("thumbnail"),
                    pos,
                    now_iso(),
                ),
            )
            conn.execute("UPDATE playlists SET updated_at=? WHERE id=?", (now_iso(), playlist_id))
            row = conn.execute("SELECT * FROM playlist_tracks WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._track_row(row)

    def remove_playlist_track(self, playlist_id: int, track_row_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id=? AND id=?", (playlist_id, track_row_id)
            )
            if cur.rowcount:
                self._renumber(conn, playlist_id)
                conn.execute("UPDATE playlists SET updated_at=? WHERE id=?", (now_iso(), playlist_id))
            return cur.rowcount > 0

    def clear_playlist(self, playlist_id: int) -> Optional[int]:
        """Remove all tracks from a playlist. Returns number removed, or None if the playlist is missing."""
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM playlists WHERE id=?", (playlist_id,)).fetchone() is None:
                return None
            cur = conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (playlist_id,))
            conn.execute("UPDATE playlists SET updated_at=? WHERE id=?", (now_iso(), playlist_id))
            return cur.rowcount

    def restore_playlist_tracks(self, playlist_id: int, tracks: Iterable[dict[str, Any]]) -> Optional[list[dict[str, Any]]]:
        """Used by the UI's 'Undo clear': append the given tracks in order."""
        if not self.playlist_exists(playlist_id):
            return None
        for t in tracks:
            self.add_playlist_track(playlist_id, t)
        return self.get_playlist_tracks(playlist_id)

    def _renumber(self, conn: sqlite3.Connection, playlist_id: int) -> None:
        ids = [
            r[0]
            for r in conn.execute(
                "SELECT id FROM playlist_tracks WHERE playlist_id=? ORDER BY position, id", (playlist_id,)
            )
        ]
        for i, rid in enumerate(ids):
            conn.execute("UPDATE playlist_tracks SET position=? WHERE id=?", (i, rid))

    def reorder_playlist(self, playlist_id: int, track_ids: list[int]) -> Optional[list[dict[str, Any]]]:
        """Apply a new order. Track ids missing from the list keep their relative order at the end."""
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM playlists WHERE id=?", (playlist_id,)).fetchone() is None:
                return None
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM playlist_tracks WHERE playlist_id=? ORDER BY position, id", (playlist_id,)
                )
            ]
            existing_set = set(existing)
            unknown = [t for t in track_ids if t not in existing_set]
            if unknown:
                raise ValueError(f"Unknown track ids for this playlist: {unknown}")
            seen: list[int] = []
            for t in track_ids:
                if t not in seen:
                    seen.append(t)
            final = seen + [t for t in existing if t not in seen]
            for i, rid in enumerate(final):
                conn.execute("UPDATE playlist_tracks SET position=? WHERE id=?", (i, rid))
            conn.execute("UPDATE playlists SET updated_at=? WHERE id=?", (now_iso(), playlist_id))
            return self._tracks(conn, playlist_id)

    # ------------------------------------------------------------------ likes
    @staticmethod
    def _simple_track(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["thumbnail"] = thumb_for(d["video_id"], d.get("thumbnail"))
        d["duration_text"] = format_duration(d.get("duration"))
        d["webpage_url"] = f"https://www.youtube.com/watch?v={d['video_id']}"
        return d

    def list_likes(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM likes ORDER BY liked_at DESC, rowid DESC").fetchall()
            return [self._simple_track(r) for r in rows]

    def is_liked(self, video_id: str) -> bool:
        with self._conn() as conn:
            return conn.execute("SELECT 1 FROM likes WHERE video_id=?", (video_id,)).fetchone() is not None

    def like(self, track: dict[str, Any]) -> dict[str, Any]:
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO likes(video_id, title, artist, duration, thumbnail, liked_at) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(video_id) DO UPDATE SET title=excluded.title, artist=excluded.artist,
                   duration=COALESCE(excluded.duration, likes.duration),
                   thumbnail=COALESCE(excluded.thumbnail, likes.thumbnail)""",
                (
                    track["video_id"],
                    track.get("title") or "Untitled",
                    track.get("artist") or "Unknown artist",
                    track.get("duration"),
                    track.get("thumbnail"),
                    now_iso(),
                ),
            )
            row = conn.execute("SELECT * FROM likes WHERE video_id=?", (track["video_id"],)).fetchone()
            return self._simple_track(row)

    def toggle_like(self, track: dict[str, Any]) -> bool:
        if self.is_liked(track["video_id"]):
            self.unlike(track["video_id"])
            return False
        self.like(track)
        return True

    def unlike(self, video_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM likes WHERE video_id=?", (video_id,))
            return cur.rowcount > 0

    # ---------------------------------------------------------------- history
    def add_history(self, track: dict[str, Any], keep: int = 200) -> dict[str, Any]:
        with self._conn() as conn:
            # Keep one entry per song: replaying moves it to the top.
            conn.execute("DELETE FROM history WHERE video_id=?", (track["video_id"],))
            cur = conn.execute(
                "INSERT INTO history(video_id, title, artist, duration, thumbnail, played_at) VALUES (?,?,?,?,?,?)",
                (
                    track["video_id"],
                    track.get("title") or "Untitled",
                    track.get("artist") or "Unknown artist",
                    track.get("duration"),
                    track.get("thumbnail"),
                    now_iso(),
                ),
            )
            conn.execute(
                "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)", (keep,)
            )
            row = conn.execute("SELECT * FROM history WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._simple_track(row)

    def list_history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [self._simple_track(r) for r in rows]

    def clear_history(self) -> int:
        with self._conn() as conn:
            return conn.execute("DELETE FROM history").rowcount
