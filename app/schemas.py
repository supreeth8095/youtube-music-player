"""Pydantic request/response models for the WaveTube API."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator


class Track(BaseModel):
    """A YouTube track as used across search results, playlists, likes and history."""

    video_id: str = Field(..., min_length=1, max_length=32)
    title: str = Field(default="Untitled", max_length=500)
    artist: str = Field(default="Unknown artist", max_length=300)
    duration: Optional[int] = Field(default=None, ge=0)
    duration_text: Optional[str] = None
    thumbnail: Optional[str] = None
    webpage_url: Optional[str] = None

    @field_validator("video_id")
    @classmethod
    def _strip_id(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("video_id must not be empty")
        return v

    @field_validator("title", mode="before")
    @classmethod
    def _title_default(cls, v):
        return v or "Untitled"

    @field_validator("artist", mode="before")
    @classmethod
    def _artist_default(cls, v):
        return v or "Unknown artist"


class SearchResponse(BaseModel):
    query: str
    count: int
    results: list[Track]


class PlaylistCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Playlist name must not be empty")
        return v


class PlaylistRename(PlaylistCreate):
    pass


class PlaylistSummary(BaseModel):
    id: int
    name: str
    track_count: int = 0
    cover: Optional[str] = None
    covers: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class PlaylistTrack(Track):
    id: int  # row id inside the playlist (unique even if the same song is added twice)
    position: int
    added_at: str


class PlaylistDetail(PlaylistSummary):
    tracks: list[PlaylistTrack] = Field(default_factory=list)


class ReorderRequest(BaseModel):
    track_ids: list[int] = Field(..., description="Playlist track row ids in the desired order")


class LikeRequest(Track):
    pass


class LikedTrack(Track):
    liked_at: str


class LikeStatus(BaseModel):
    video_id: str
    liked: bool


class HistoryEntry(Track):
    id: int
    played_at: str


class Message(BaseModel):
    message: str
