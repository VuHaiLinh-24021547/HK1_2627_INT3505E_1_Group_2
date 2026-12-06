"""Lazy-fetch and normalization service for Riot Match-V5 Timelines."""
from __future__ import annotations

import logging
from typing import Any

from flask import current_app

from ..exceptions import ApiError
from ..extensions import db
from ..models import Match, MatchTimeline
from .riot_client import RiotClient, RiotClientError, RiotNotFoundError, infer_region_from_match_id, normalize_region

log = logging.getLogger("app.services.timeline_service")

_KEY_EVENT_TYPES = frozenset({"CHAMPION_KILL", "ELITE_MONSTER_KILL", "BUILDING_KILL"})
_ITEM_EVENT_TYPES = frozenset({"ITEM_PURCHASED", "ITEM_SOLD", "ITEM_DESTROYED", "ITEM_UNDO"})
_KEPT_EVENT_TYPES = _KEY_EVENT_TYPES | _ITEM_EVENT_TYPES


def _extract_pid_puuid_map(raw_timeline: dict[str, Any]) -> dict[int, str]:
    pid_map: dict[int, str] = {}
    info = raw_timeline.get("info") or {}
    for entry in info.get("participants") or []:
        if isinstance(entry, dict) and entry.get("participantId") is not None and entry.get("puuid"):
            pid_map[int(entry["participantId"])] = str(entry["puuid"])
    if not pid_map:
        meta_puuids = (raw_timeline.get("metadata") or {}).get("participants") or []
        for idx, puuid in enumerate(meta_puuids[:10], start=1):
            if puuid:
                pid_map[idx] = str(puuid)
    return pid_map


def parse_riot_timeline(raw_timeline: dict[str, Any]) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract `(interval_ms, frames_jsonb, events_jsonb)` from Riot Match-V5 timeline payload."""
    info = raw_timeline.get("info") or {}
    interval_ms = int(info.get("frameInterval") or 60000)
    pid_puuids = _extract_pid_puuid_map(raw_timeline)

    frames_out: list[dict[str, Any]] = []
    events_out: list[dict[str, Any]] = []

    for idx, frame in enumerate(info.get("frames") or []):
        ts_ms = int(frame.get("timestamp") if frame.get("timestamp") is not None else idx * interval_ms)
        minute = int(round(ts_ms / 60000)) if ts_ms >= 0 else idx

        p_frames_raw = frame.get("participantFrames") or {}
        participants: dict[str, dict[str, Any]] = {}
        blue_gold = 0
        red_gold = 0
        blue_xp = 0
        red_xp = 0

        for pid_key, pf in p_frames_raw.items():
            pid_int = int(pf.get("participantId") or pid_key)
            gold = int(pf.get("totalGold") or 0)
            xp = int(pf.get("xp") or 0)
            level = int(pf.get("level") or 1)
            cs = int(pf.get("minionsKilled") or 0) + int(pf.get("jungleMinionsKilled") or 0)
            pos = pf.get("position") or {}
            x = pos.get("x")
            y = pos.get("y")

            if pid_int <= 5:
                blue_gold += gold
                blue_xp += xp
            else:
                red_gold += gold
                red_xp += xp

            entry_out: dict[str, Any] = {
                "gold": gold,
                "level": level,
                "cs": cs,
                "x": int(x) if x is not None else None,
                "y": int(y) if y is not None else None,
            }
            if pid_int in pid_puuids:
                entry_out["puuid"] = pid_puuids[pid_int]
            participants[str(pid_int)] = entry_out

        frames_out.append(
            {
                "minute": minute,
                "timestampMs": ts_ms,
                "blueGold": blue_gold,
                "redGold": red_gold,
                "blueGoldDiff": blue_gold - red_gold,
                "blueXp": blue_xp,
                "redXp": red_xp,
                "blueXpDiff": blue_xp - red_xp,
                "participants": participants,
            }
        )

        for ev in frame.get("events") or []:
            ev_type = ev.get("type")
            if ev_type not in _KEPT_EVENT_TYPES:
                continue
            item: dict[str, Any] = {
                "timestampMs": int(ev.get("timestamp") if ev.get("timestamp") is not None else ts_ms),
                "type": ev_type,
            }
            for field_name in (
                "killerId",
                "victimId",
                "assistingParticipantIds",
                "monsterType",
                "monsterSubType",
                "killerTeamId",
                "buildingType",
                "laneType",
                "towerType",
                "teamId",
                "participantId",
                "itemId",
                "beforeId",
                "afterId",
            ):
                if ev.get(field_name) is not None:
                    item[field_name] = ev[field_name]
            pos = ev.get("position")
            if isinstance(pos, dict) and pos.get("x") is not None and pos.get("y") is not None:
                item["position"] = {"x": int(pos["x"]), "y": int(pos["y"])}
            events_out.append(item)

    return interval_ms, frames_out, events_out


def get_or_fetch_timeline(
    match_id: str,
    region: str | None = None,
    riot_client: RiotClient | None = None,
) -> MatchTimeline | None:
    """Return existing DB `MatchTimeline`, or lazy-fetch from Riot API and persist it."""
    existing = db.session.get(MatchTimeline, match_id)
    if existing is not None:
        return existing

    match = db.session.get(Match, match_id)
    if match is None:
        raise ApiError(404, "MATCH_NOT_FOUND", f"Match '{match_id}' does not exist.")

    try:
        eff_region = normalize_region(region) if region else (match.region or infer_region_from_match_id(match_id))
    except ValueError as exc:
        raise ApiError(400, "INVALID_REGION", str(exc)) from None

    if riot_client is None and not (current_app.config.get("RIOT_API_KEY") or "").strip():
        log.warning("Skipping timeline lazy-fetch for %s: RIOT_API_KEY is not configured.", match_id)
        return None

    client = riot_client or RiotClient.from_current_app()
    owns_client = riot_client is None
    try:
        raw_tl = client.get_match_timeline(eff_region, match_id)
    except RiotNotFoundError:
        return None
    except RiotClientError as exc:
        raise ApiError(
            502,
            "RIOT_UPSTREAM_ERROR",
            exc.message,
            upstreamStatus=exc.status_code,
        ) from None
    finally:
        if owns_client:
            client.close()

    interval_ms, frames_out, events_out = parse_riot_timeline(raw_tl)
    tl = MatchTimeline(
        match_id=match_id,
        interval_ms=interval_ms,
        frames_jsonb=frames_out,
        events_jsonb=events_out,
    )
    merged = db.session.merge(tl)
    db.session.commit()
    return merged


def serialize_timeline_for_review(timeline: MatchTimeline | None) -> dict[str, Any] | None:
    """Project `MatchTimeline` ORM data into the OpenAPI `MatchReviewResponse.timeline` schema."""
    if timeline is None:
        return None

    frames_summary: list[dict[str, Any]] = []
    participant_frames: list[dict[str, Any]] = []

    for f in timeline.frames_jsonb or []:
        minute = int(f.get("minute") or 0)
        ts_ms = int(f.get("timestampMs") if f.get("timestampMs") is not None else minute * 60000)
        frames_summary.append(
            {
                "minute": minute,
                "timestampMs": ts_ms,
                "blueGold": int(f.get("blueGold") or 0),
                "redGold": int(f.get("redGold") or 0),
                "blueGoldDiff": int(f.get("blueGoldDiff") or 0),
                "blueXp": int(f.get("blueXp") or 0),
                "redXp": int(f.get("redXp") or 0),
                "blueXpDiff": int(f.get("blueXpDiff") or 0),
            }
        )
        p_clean: dict[str, dict[str, Any]] = {}
        for pid_str, pf in (f.get("participants") or {}).items():
            p_clean[str(pid_str)] = {
                "gold": int(pf.get("gold") or 0),
                "level": int(pf.get("level") or 1),
                "cs": int(pf.get("cs") or 0),
                "x": pf.get("x"),
                "y": pf.get("y"),
            }
        participant_frames.append(
            {
                "minute": minute,
                "timestampMs": ts_ms,
                "participants": p_clean,
            }
        )

    events = sorted(list(timeline.events_jsonb or []), key=lambda e: int(e.get("timestampMs") or 0))
    key_events = [ev for ev in events if ev.get("type") in _KEY_EVENT_TYPES]
    item_events = [ev for ev in events if ev.get("type") in _ITEM_EVENT_TYPES]
    kill_events = [
        {
            "timestampMs": int(ev.get("timestampMs") or 0),
            "killerId": ev.get("killerId"),
            "victimId": ev.get("victimId"),
            "assistingParticipantIds": list(ev.get("assistingParticipantIds") or []),
            "position": ev.get("position"),
        }
        for ev in events
        if ev.get("type") == "CHAMPION_KILL"
    ]

    return {
        "intervalMs": int(timeline.interval_ms or 60000),
        "frames": frames_summary,
        "keyEvents": key_events,
        "participantFrames": participant_frames,
        "itemEvents": item_events,
        "killEvents": kill_events,
    }
