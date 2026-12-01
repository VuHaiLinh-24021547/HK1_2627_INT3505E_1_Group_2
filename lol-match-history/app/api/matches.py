"""Match review endpoint combining scoreboard, lazy-fetched timeline, and LightGBM analytics."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from flask import jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from ..extensions import db
from ..ml.features import resolve_participant_id_map
from ..ml.model import analyze_match_review
from ..models import Match, MatchParticipant
from ..services.riot_client import normalize_region
from ..services.timeline_service import get_or_fetch_timeline, serialize_timeline_for_review
from . import api_v1
from .auth import require_scopes
from .errors import ApiError, pydantic_errors
from .players import _extract_keystone, _format_riot_id

_MATCH_ID_RE = re.compile(r"^[A-Za-z0-9]{2,5}_\d{1,20}$")
_ROLE_ORDER = {"TOP": 0, "JUNGLE": 1, "MIDDLE": 2, "BOTTOM": 3, "UTILITY": 4}


class MatchReviewQuery(BaseModel):
    # Allowlist query parameters strictly per OpenAPI spec.
    model_config = ConfigDict(extra="forbid")
    region: str | None = Field(default=None, min_length=2, max_length=10)
    focusPuuid: str | None = Field(default=None, min_length=1, max_length=78)


def _normalize_teams(match: Match, participants: list[MatchParticipant]) -> list[dict[str, Any]]:
    """Ensure every team entry conforms to `MatchReviewResponse.teams` schema."""
    kills_by_team: dict[int, int] = {100: 0, 200: 0}
    for p in participants:
        if p.team_id in kills_by_team:
            kills_by_team[p.team_id] += int(p.kills or 0)

    raw_teams = match.teams_jsonb if isinstance(match.teams_jsonb, list) else []
    by_id: dict[int, dict[str, Any]] = {}
    for entry in raw_teams:
        if not isinstance(entry, dict) or entry.get("teamId") is None:
            continue
        tid = int(entry["teamId"])
        by_id[tid] = {
            "teamId": tid,
            "win": bool(entry.get("win", tid == match.winning_team_id)),
            "kills": int(entry["kills"]) if entry.get("kills") is not None else kills_by_team.get(tid, 0),
            "barons": int(entry.get("barons") or 0),
            "dragons": int(entry.get("dragons") or 0),
            "heralds": int(entry.get("heralds") or 0),
            "voidGrubs": int(entry.get("voidGrubs") or 0),
            "towers": int(entry.get("towers") or 0),
            "inhibitors": int(entry.get("inhibitors") or 0),
            "bans": [int(b) for b in (entry.get("bans") or [])],
        }

    if not by_id:
        for tid in (100, 200):
            by_id[tid] = {
                "teamId": tid,
                "win": tid == match.winning_team_id,
                "kills": kills_by_team.get(tid, 0),
                "barons": 0,
                "dragons": 0,
                "heralds": 0,
                "voidGrubs": 0,
                "towers": 0,
                "inhibitors": 0,
                "bans": [],
            }

    return [by_id[tid] for tid in sorted(by_id)]


def _group_item_purchases(timeline_payload: dict[str, Any] | None) -> dict[int, list[dict[str, int]]]:
    """Group `ITEM_PURCHASED` timeline events by `participantId` (1..10)."""
    purchases: dict[int, list[dict[str, int]]] = defaultdict(list)
    if not timeline_payload:
        return purchases
    for ev in timeline_payload.get("itemEvents") or []:
        if ev.get("type") != "ITEM_PURCHASED":
            continue
        pid = ev.get("participantId")
        item_id = ev.get("itemId")
        if pid is None or item_id is None:
            continue
        purchases[int(pid)].append(
            {
                "timestampMs": int(ev.get("timestampMs") or 0),
                "itemId": int(item_id),
            }
        )
    return purchases


@api_v1.get("/matches/<match_id>/review")
@require_scopes("matches:read")
def get_match_review(match_id: str):
    """Return scoreboard, lazy-fetched timeline, and LightGBM/heuristic analytics for a match."""
    if not _MATCH_ID_RE.match(match_id):
        raise ApiError(
            400,
            "INVALID_MATCH_ID",
            f"Match ID '{match_id}' does not match the expected Riot match ID format (e.g. VN2_492817269).",
        )

    args: dict[str, str] = {}
    for key in request.args:
        vals = request.args.getlist(key)
        if len(vals) > 1:
            raise ApiError(400, "DUPLICATE_QUERY_PARAMETER", f"Query parameter '{key}' was supplied more than once.")
        args[key] = vals[0]

    try:
        q = MatchReviewQuery.model_validate(args)
    except ValidationError as exc:
        errs = pydantic_errors(exc)
        unknown = [e["field"] for e in errs if e["code"] == "extra_forbidden"]
        if unknown:
            raise ApiError(
                400,
                "UNSUPPORTED_QUERY_PARAMETER",
                f"Unsupported query parameter(s): {', '.join(unknown)}.",
                errors=errs,
            ) from None
        raise ApiError(400, "INVALID_QUERY_PARAMETER", "One or more query parameters are invalid.", errors=errs) from None

    eff_region: str | None = None
    if q.region is not None:
        try:
            eff_region = normalize_region(q.region)
        except ValueError as exc:
            raise ApiError(400, "INVALID_REGION", str(exc)) from None

    match = db.session.get(Match, match_id)
    if match is None:
        raise ApiError(404, "MATCH_NOT_FOUND", f"Match '{match_id}' does not exist.")

    participants = (
        db.session.execute(
            select(MatchParticipant)
            .where(MatchParticipant.match_id == match_id)
            .order_by(MatchParticipant.team_id.asc(), MatchParticipant.puuid.asc())
        )
        .scalars()
        .all()
    )
    participants.sort(
        key=lambda p: (
            p.team_id,
            _ROLE_ORDER.get((p.team_position or "").upper(), 99),
            p.puuid,
        )
    )

    timeline = get_or_fetch_timeline(match_id, region=eff_region)
    timeline_payload = serialize_timeline_for_review(timeline)
    analytics_payload = analyze_match_review(
        match,
        participants,
        timeline,
        focus_puuid=q.focusPuuid,
    )

    pid_map = resolve_participant_id_map(participants, timeline=timeline)
    puuid_to_pid = {p.puuid: pid for pid, p in pid_map.items()}
    purchases_by_pid = _group_item_purchases(timeline_payload)

    dur_min = match.game_duration / 60 if match.game_duration else 0.0
    participants_payload = []
    for mp in participants:
        pid = puuid_to_pid.get(mp.puuid)
        participants_payload.append(
            {
                "puuid": mp.puuid,
                "riotId": _format_riot_id(mp.riot_id_name, mp.riot_id_tagline),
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
                "keystoneId": _extract_keystone(mp.runes_jsonb),
                "runes": mp.runes_jsonb if mp.runes_jsonb else None,
                "isFocus": bool(q.focusPuuid and mp.puuid == q.focusPuuid),
                "participantId": pid,
                "itemPurchases": purchases_by_pid.get(pid, []) if pid is not None else [],
            }
        )

    return (
        jsonify(
            {
                "matchId": match.match_id,
                "region": match.region,
                "queueId": match.queue_id,
                "gameCreation": match.game_creation,
                "gameDuration": match.game_duration,
                "patch": match.patch_version,
                "focusPuuid": q.focusPuuid,
                "teams": _normalize_teams(match, participants),
                "participants": participants_payload,
                "timeline": timeline_payload,
                "analytics": analytics_payload,
            }
        ),
        200,
    )
