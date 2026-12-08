"""SQLAlchemy 2.0 models matching the PostgreSQL DDL (with SQLite JSON fallback)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .extensions import db

JSONBType = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Player(db.Model):
    __tablename__ = "players"

    puuid: Mapped[str] = mapped_column(String(78), primary_key=True)
    region: Mapped[str] = mapped_column(String(10), nullable=False)
    game_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tag_line: Mapped[str] = mapped_column(String(16), nullable=False)
    profile_icon_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summoner_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    solo_tier: Mapped[str | None] = mapped_column(String(16), nullable=True)
    solo_rank: Mapped[str | None] = mapped_column(String(8), nullable=True)
    solo_lp: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    solo_wins: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    solo_losses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_players_riotid", "region", func.lower(game_name), func.lower(tag_line)),
    )


class Match(db.Model):
    __tablename__ = "matches"

    match_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    region: Mapped[str] = mapped_column(String(10), nullable=False)
    queue_id: Mapped[int] = mapped_column(Integer, nullable=False)
    game_creation: Mapped[int] = mapped_column(BigInteger, nullable=False)
    game_duration: Mapped[int] = mapped_column(Integer, nullable=False)
    patch_version: Mapped[str] = mapped_column(String(16), nullable=False)
    winning_team_id: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    teams_jsonb: Mapped[list | dict] = mapped_column(JSONBType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    participants: Mapped[list[MatchParticipant]] = relationship(
        "MatchParticipant",
        back_populates="match",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    timeline: Mapped[MatchTimeline | None] = relationship(
        "MatchTimeline",
        back_populates="match",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class MatchParticipant(db.Model):
    __tablename__ = "match_participants"

    match_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )
    puuid: Mapped[str] = mapped_column(String(78), primary_key=True)
    riot_id_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    riot_id_tagline: Mapped[str | None] = mapped_column(String(16), nullable=True)
    team_id: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    team_position: Mapped[str | None] = mapped_column(String(16), nullable=True)
    champion_id: Mapped[int] = mapped_column(Integer, nullable=False)
    win: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kills: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    deaths: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    assists: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    cs_total: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    gold_earned: Mapped[int] = mapped_column(Integer, nullable=False)
    damage_to_champs: Mapped[int] = mapped_column(Integer, nullable=False)
    vision_score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    items_jsonb: Mapped[list] = mapped_column(JSONBType, nullable=False)
    runes_jsonb: Mapped[dict] = mapped_column(JSONBType, nullable=False)
    spells_jsonb: Mapped[list] = mapped_column(JSONBType, nullable=False)
    game_creation: Mapped[int] = mapped_column(BigInteger, nullable=False)

    match: Mapped[Match] = relationship("Match", back_populates="participants")

    __table_args__ = (
        Index("idx_mp_puuid_recent", "puuid", game_creation.desc()),
        Index("idx_mp_puuid_champ", "puuid", "champion_id"),
        Index("idx_mp_puuid_gc_match", "puuid", game_creation.desc(), match_id.desc()),
    )


class MatchTimeline(db.Model):
    __tablename__ = "match_timelines"

    match_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )
    interval_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=60000, server_default="60000")
    frames_jsonb: Mapped[list] = mapped_column(JSONBType, nullable=False)
    events_jsonb: Mapped[list] = mapped_column(JSONBType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    match: Mapped[Match] = relationship("Match", back_populates="timeline")


class StaticAsset(db.Model):
    __tablename__ = "static_assets"

    patch_version: Mapped[str] = mapped_column(String(16), primary_key=True)
    lang: Mapped[str] = mapped_column(String(10), primary_key=True, default="vi_VN", server_default="vi_VN")
    champions_jsonb: Mapped[dict] = mapped_column(JSONBType, nullable=False)
    items_jsonb: Mapped[dict] = mapped_column(JSONBType, nullable=False)
    runes_jsonb: Mapped[dict] = mapped_column(JSONBType, nullable=False)
    spells_jsonb: Mapped[dict] = mapped_column(JSONBType, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


class AppLog(db.Model):
    __tablename__ = "app_logs"

    id: Mapped[int] = mapped_column(
        Integer().with_variant(BigInteger(), "postgresql"), primary_key=True, autoincrement=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    logger_name: Mapped[str] = mapped_column(String(128), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    method: Mapped[str | None] = mapped_column(String(16), nullable=True)
    path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    subject: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    exc_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("idx_app_logs_created_at", created_at.desc()),
        Index("idx_app_logs_level_created", "level", created_at.desc()),
        Index("idx_app_logs_trace_id", "trace_id"),
    )
