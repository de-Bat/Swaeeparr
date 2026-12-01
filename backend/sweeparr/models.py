from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)


class Service(Base):
    __tablename__ = "service"
    provider_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    subscribed: Mapped[bool] = mapped_column(default=False)
    hebrew_default: Mapped[str] = mapped_column(default="unknown")
    uhd_implies_hdr: Mapped[bool] = mapped_column(default=False)
    jw_provider_id: Mapped[int | None] = mapped_column(default=None)
    tmdb_provider_id: Mapped[int | None] = mapped_column(default=None)
    show_badge: Mapped[bool] = mapped_column(default=False)


class Title(Base):
    __tablename__ = "title"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]  # 'movie' | 'series'
    jellyfin_id: Mapped[str | None] = mapped_column(default=None)
    tmdb_id: Mapped[int | None] = mapped_column(default=None)
    tvdb_id: Mapped[int | None] = mapped_column(default=None)
    imdb_id: Mapped[str | None] = mapped_column(default=None)
    name: Mapped[str]
    year: Mapped[int | None] = mapped_column(default=None)
    poster_url: Mapped[str | None] = mapped_column(default=None)
    ended: Mapped[bool] = mapped_column(default=False)
    radarr_id: Mapped[int | None] = mapped_column(default=None)
    sonarr_id: Mapped[int | None] = mapped_column(default=None)


class Unit(Base):
    """One per movie or per season."""

    __tablename__ = "unit"
    id: Mapped[int] = mapped_column(primary_key=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("title.id"))
    season: Mapped[int | None] = mapped_column(default=None)
    size_bytes: Mapped[int] = mapped_column(default=0)
    local_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    offers_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    verdict: Mapped[str | None] = mapped_column(default=None)
    checks_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(default=None)
    evaluated_at: Mapped[datetime | None] = mapped_column(default=None)
    user_confirmed: Mapped[bool] = mapped_column(default=False)
    never_suggest: Mapped[bool] = mapped_column(default=False)
    # sorted [check_name, service_id] pairs (scan.assumption_basis) at confirm time; None if unconfirmed
    confirmed_assumed_json: Mapped[Any] = mapped_column(JSON, nullable=True, default=None)
    # matched rule names, e.g. ["streaming"], ["subtitles"], ["streaming", "subtitles"]
    rules_json: Mapped[Any] = mapped_column(JSON, nullable=True, default=None)


class Copy(Base):
    """One Jellyfin copy of a movie (duplicate detection)."""

    __tablename__ = "copy"
    id: Mapped[int] = mapped_column(primary_key=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("title.id"))
    jellyfin_item_id: Mapped[str]
    path: Mapped[str]
    res: Mapped[int] = mapped_column(default=0)
    hdr: Mapped[bool] = mapped_column(default=False)
    hebrew_subs: Mapped[bool] = mapped_column(default=False)
    size_bytes: Mapped[int] = mapped_column(default=0)
    tracked: Mapped[bool] = mapped_column(default=False)
    keep: Mapped[bool] = mapped_column(default=True)
    keep_by_user: Mapped[bool] = mapped_column(default=False)


class JwCache(Base):
    __tablename__ = "jw_cache"
    key: Mapped[str] = mapped_column(primary_key=True)
    fetched_at: Mapped[datetime]
    payload: Mapped[Any] = mapped_column(JSON, nullable=True)


class History(Base):
    __tablename__ = "history"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime]
    title_name: Mapped[str]
    season: Mapped[int | None] = mapped_column(default=None)
    size_bytes: Mapped[int] = mapped_column(default=0)
    service_name: Mapped[str | None] = mapped_column(default=None)
    actions_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    warnings_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(default="sweeparr")
    # delete | tool_run | tool_toggle | tool_settings | duplicate_delete
    kind: Mapped[str] = mapped_column(default="delete")


class User(Base):
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
