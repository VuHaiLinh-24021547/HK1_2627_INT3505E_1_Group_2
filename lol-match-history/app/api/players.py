"""Player match history endpoint backed by SQLAlchemy + HMAC keyset cursor pagination."""
from __future__ import annotations

from collections import defaultdict
from typing import Literal

from flask import current_app, jsonify
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, case, func, or_, select

from ..constants import INT32_MAX
from ..extensions import db
from ..models import Match, MatchParticipant, Player
from ..services.player_service import get_player_by_riot_id
from . import api_v1, api_v2
from .auth import require_scopes
from .common import extract_keystone, format_riot_id, validate_puuid, validate_query_params
from .errors import ApiError
from .pagination import decode_cursor, encode_cursor


class MatchListQuery(BaseModel):
    # Chặn param lạ để trả 400 UNSUPPORTED_QUERY_PARAMETER thay vì âm thầm bỏ qua.
    model_config = ConfigDict(extra="forbid")
    cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=20, ge=1, le=50)
    queueId: int | None = Field(default=None, ge=0, le=INT32_MAX)
    championId: int | None = Field(default=None, ge=1, le=INT32_MAX)
    sort: Literal["-gameCreation"] = "-gameCreation"


@api_v1.get("/regions/<region>/players/<game_name>/<tag_line>")
@api_v2.get("/regions/<region>/players/<game_name>/<tag_line>")
@require_scopes("players:read")
def get_player_profile(region: str, game_name: str, tag_line: str):
    profile = get_player_by_riot_id(region, game_name, tag_line)
    return jsonify(profile), 200


@api_v1.get("/players/<puuid>/matches")
@api_v2.get("/players/<puuid>/matches")
@require_scopes("matches:read")
def list_player_matches(puuid: str):
    """Trả về lịch sử đấu phân trang cursor, lọc và thống kê tổng hợp của người chơi."""
    validate_puuid(puuid)
    player = db.session.get(Player, puuid)
    if player is None:
        raise ApiError(404, "PLAYER_NOT_FOUND", f"Player '{puuid}' does not exist.")

    q = validate_query_params(MatchListQuery)

    # Bộ lọc chung dùng cho cả summary và truy vấn phân trang
    filters = [MatchParticipant.puuid == puuid]
    if q.queueId is not None:
        filters.append(Match.queue_id == q.queueId)
    if q.championId is not None:
        filters.append(MatchParticipant.champion_id == q.championId)

    # Tính summary trên toàn bộ trận khớp bộ lọc (không phụ thuộc cursor/limit)
    summary_stmt = (
        select(
            func.count(MatchParticipant.match_id),
            func.coalesce(func.sum(case((MatchParticipant.win.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(MatchParticipant.kills), 0),
            func.coalesce(func.sum(MatchParticipant.deaths), 0),
            func.coalesce(func.sum(MatchParticipant.assists), 0),
            func.coalesce(func.sum(MatchParticipant.cs_total), 0),
            func.coalesce(func.sum(Match.game_duration), 0),
        )
        .join(Match, MatchParticipant.match_id == Match.match_id)
        .where(*filters)
    )
    games, wins, k, d, a, cs, dur = db.session.execute(summary_stmt).one()
    games = int(games or 0)
    wins = int(wins or 0)
    k = int(k or 0)
    d = int(d or 0)
    a = int(a or 0)
    cs = int(cs or 0)
    dur = int(dur or 0)

    summary = {
        "games": games,
        "wins": wins,
        "losses": games - wins,
        "winRate": round(wins * 100 / games, 1) if games else 0.0,
        "avgKda": round((k + a) / max(d, 1), 2) if games else 0.0,
        "avgCsPerMin": round(cs / (dur / 60), 2) if dur else 0.0,
    }

    # Giải mã keyset cursor (ký HMAC) để seek tiếp mà không bị lệch trang khi có trận mới
    secret = current_app.config["SECRET_KEY"]
    page_filters = list(filters)
    if q.cursor:
        try:
            gc, mid = decode_cursor(q.cursor, secret)
        except ValueError as exc:
            raise ApiError(400, "INVALID_CURSOR", f"The cursor is invalid or has been tampered with ({exc}).") from None
        page_filters.append(
            or_(
                MatchParticipant.game_creation < gc,
                and_(MatchParticipant.game_creation == gc, MatchParticipant.match_id < mid),
            )
        )

    # Lấy limit + 1 dòng để biết còn trang sau hay không mà không cần COUNT(*)
    page_stmt = (
        select(MatchParticipant, Match)
        .join(Match, MatchParticipant.match_id == Match.match_id)
        .where(*page_filters)
        .order_by(MatchParticipant.game_creation.desc(), MatchParticipant.match_id.desc())
        .limit(q.limit + 1)
    )
    rows = db.session.execute(page_stmt).all()
    has_more = len(rows) > q.limit
    rows = rows[: q.limit]

    # Batch-load 10 người chơi cho tất cả trận trên trang hiện tại (tránh N+1 query)
    match_ids = [m.match_id for _, m in rows]
    participants_by_match: dict[str, list[dict]] = defaultdict(list)
    if match_ids:
        all_parts = (
            db.session.execute(
                select(MatchParticipant)
                .where(MatchParticipant.match_id.in_(match_ids))
                .order_by(MatchParticipant.team_id.asc(), MatchParticipant.puuid.asc())
            )
            .scalars()
            .all()
        )
        for p in all_parts:
            participants_by_match[p.match_id].append(
                {
                    "puuid": p.puuid,
                    "teamId": p.team_id,
                    "championId": p.champion_id,
                    "teamPosition": p.team_position,
                    "riotId": format_riot_id(p.riot_id_name, p.riot_id_tagline),
                }
            )

    data = []
    for mp, match in rows:
        dur_min = match.game_duration / 60 if match.game_duration else 0.0
        data.append(
            {
                "matchId": match.match_id,
                "queueId": match.queue_id,
                "gameCreation": match.game_creation,
                "gameDuration": match.game_duration,
                "patch": match.patch_version,
                "player": {
                    "puuid": mp.puuid,
                    "riotId": format_riot_id(mp.riot_id_name, mp.riot_id_tagline),
                    "teamId": mp.team_id,
                    "teamPosition": mp.team_position,
                    "championId": mp.champion_id,
                    "win": mp.win,
                    "kills": mp.kills,
                    "deaths": mp.deaths,
                    "assists": mp.assists,
                    "kda": round((mp.kills + mp.assists) / max(mp.deaths, 1), 2),
                    "csTotal": mp.cs_total,
                    "csPerMin": round(mp.cs_total / dur_min, 2) if dur_min else 0.0,
                    "goldEarned": mp.gold_earned,
                    "damageToChamps": mp.damage_to_champs,
                    "visionScore": mp.vision_score,
                    "items": list(mp.items_jsonb or []),
                    "spells": list(mp.spells_jsonb or []),
                    "keystoneId": extract_keystone(mp.runes_jsonb),
                },
                "participants": participants_by_match.get(match.match_id, []),
            }
        )

    next_cursor = (
        encode_cursor(rows[-1][1].game_creation, rows[-1][1].match_id, secret)
        if has_more and rows
        else None
    )

    return (
        jsonify(
            {
                "data": data,
                "summary": summary,
                "pagination": {"limit": q.limit, "nextCursor": next_cursor, "hasMore": has_more},
            }
        ),
        200,
    )
