"""Async match synchronization service with deduplication and RQ / Thread / Inline execution."""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any

import redis as redis_lib
from flask import Flask, current_app
from sqlalchemy import select

from ..constants import SYNC_JOB_PREFIX
from ..extensions import db, get_redis
from ..models import Match, MatchParticipant, Player
from .player_service import invalidate_player_cache
from .riot_client import RiotClient, RiotClientError, RiotNotFoundError

log = logging.getLogger("app.services.sync_service")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_patch_version(game_version: str | None) -> str:
    if not game_version:
        return "0.0"
    parts = game_version.split(".")
    if len(parts) >= 2:
        return f"{parts[0]}.{parts[1]}"
    return game_version[:16]


def parse_riot_match(raw_match: dict[str, Any], region: str) -> tuple[Match, list[MatchParticipant]]:
    """Convert a Riot Match-V5 response dict into `(Match, list[MatchParticipant])` ORM objects."""
    meta = raw_match.get("metadata") or {}
    info = raw_match.get("info") or {}
    match_id = str(meta.get("matchId") or info.get("matchId"))
    game_creation = int(info.get("gameCreation") or 0)
    game_duration = int(info.get("gameDuration") or 0)
    patch_version = _extract_patch_version(info.get("gameVersion"))

    teams_raw = info.get("teams") or []
    teams_out: list[dict[str, Any]] = []
    winning_team_id = 100
    for t in teams_raw:
        team_id = int(t.get("teamId") or 100)
        win = bool(t.get("win"))
        if win:
            winning_team_id = team_id
        objs = t.get("objectives") or {}
        void_grubs = int((objs.get("horde") or {}).get("kills") or (objs.get("voidGrubs") or {}).get("kills") or 0)
        bans = [int(b.get("championId")) for b in (t.get("bans") or []) if b.get("championId") is not None]
        teams_out.append(
            {
                "teamId": team_id,
                "win": win,
                "kills": int((objs.get("champion") or {}).get("kills") or 0),
                "barons": int((objs.get("baron") or {}).get("kills") or 0),
                "dragons": int((objs.get("dragon") or {}).get("kills") or 0),
                "heralds": int((objs.get("riftHerald") or {}).get("kills") or 0),
                "voidGrubs": void_grubs,
                "towers": int((objs.get("tower") or {}).get("kills") or 0),
                "inhibitors": int((objs.get("inhibitor") or {}).get("kills") or 0),
                "bans": bans,
            }
        )

    match_obj = Match(
        match_id=match_id,
        region=region,
        queue_id=int(info.get("queueId") or 0),
        game_creation=game_creation,
        game_duration=game_duration,
        patch_version=patch_version,
        winning_team_id=winning_team_id,
        teams_jsonb=teams_out,
    )

    participants_out: list[MatchParticipant] = []
    for p in info.get("participants") or []:
        puuid = p.get("puuid")
        if not puuid:
            continue
        cs_total = int(p.get("totalMinionsKilled") or 0) + int(p.get("neutralMinionsKilled") or 0)
        items = [int(p.get(f"item{i}") or 0) for i in range(7)]
        spells = [int(p.get("summoner1Id") or 0), int(p.get("summoner2Id") or 0)]
        runes = p.get("perks") if isinstance(p.get("perks"), dict) else {}
        participants_out.append(
            MatchParticipant(
                match_id=match_id,
                puuid=puuid,
                riot_id_name=p.get("riotIdGameName") or p.get("summonerName"),
                riot_id_tagline=p.get("riotIdTagline"),
                team_id=int(p.get("teamId") or 100),
                team_position=p.get("teamPosition") or p.get("individualPosition"),
                champion_id=int(p.get("championId") or 0),
                win=bool(p.get("win")),
                kills=int(p.get("kills") or 0),
                deaths=int(p.get("deaths") or 0),
                assists=int(p.get("assists") or 0),
                cs_total=cs_total,
                gold_earned=int(p.get("goldEarned") or 0),
                damage_to_champs=int(p.get("totalDamageDealtToChampions") or 0),
                vision_score=int(p.get("visionScore") or 0),
                items_jsonb=items,
                runes_jsonb=runes,
                spells_jsonb=spells,
                game_creation=game_creation,
            )
        )

    return match_obj, participants_out


def _save_job(redis_client: Any, job_id: str, job_record: dict[str, Any]) -> None:
    ttl = int(current_app.config.get("SYNC_JOB_TTL_SEC", 86400))
    redis_client.set(f"{SYNC_JOB_PREFIX}{job_id}", json.dumps(job_record), ex=ttl)


def _refresh_player_rank(player: Player, client: RiotClient) -> None:
    """Best-effort refresh of summoner level/icon and Ranked Solo tier/LP during match sync."""
    try:
        summoner = client.get_summoner_by_puuid(player.region, player.puuid)
        if summoner.get("profileIconId") is not None:
            player.profile_icon_id = int(summoner["profileIconId"])
        if summoner.get("summonerLevel") is not None:
            player.summoner_level = int(summoner["summonerLevel"])
        entries = client.get_league_entries_by_puuid(
            player.region,
            player.puuid,
            summoner_id=summoner.get("id"),
        )
        solo = next((e for e in (entries or []) if e.get("queueType") == "RANKED_SOLO_5x5"), None)
        if solo is not None:
            player.solo_tier = solo.get("tier")
            player.solo_rank = solo.get("rank")
            player.solo_lp = int(solo.get("leaguePoints", 0) or 0)
            player.solo_wins = int(solo.get("wins", 0) or 0)
            player.solo_losses = int(solo.get("losses", 0) or 0)
    except Exception as exc:
        log.debug("Skipping optional rank refresh for %s: %s", player.puuid, type(exc).__name__)


def execute_sync_job(job_id: str, riot_client: RiotClient | None = None) -> dict[str, Any]:
    """Run a queued sync job: fetch match IDs, deduplicate against DB, persist new matches."""
    r = get_redis()
    raw = r.get(f"{SYNC_JOB_PREFIX}{job_id}")
    if not raw:
        raise KeyError(f"Sync job '{job_id}' not found in Redis.")

    job: dict[str, Any] = json.loads(raw)
    job["status"] = "started"
    job["startedAt"] = _now_iso()
    _save_job(r, job_id, job)

    puuid = job["puuid"]
    region = job["region"]
    count = int(job.get("count", 20))
    queue_id = job.get("queueId")

    client = riot_client or RiotClient.from_current_app()
    owns_client = riot_client is None
    try:
        match_ids = client.get_match_ids_by_puuid(region, puuid, count=count, queue_id=queue_id)
        existing_ids: set[str] = set()
        if match_ids:
            existing_ids = set(
                db.session.execute(select(Match.match_id).where(Match.match_id.in_(match_ids))).scalars().all()
            )

        new_ids = [mid for mid in match_ids if mid not in existing_ids]
        skipped_existing = len(match_ids) - len(new_ids)
        not_found = 0
        imported_ids: list[str] = []

        for mid in new_ids:
            try:
                raw_match = client.get_match_detail(region, mid)
            except RiotNotFoundError:
                not_found += 1
                continue
            match_obj, participants = parse_riot_match(raw_match, region)
            db.session.merge(match_obj)
            for participant in participants:
                db.session.merge(participant)
            imported_ids.append(mid)

        player = db.session.get(Player, puuid)
        if player is not None:
            _refresh_player_rank(player, client)
            player.last_synced_at = datetime.now(timezone.utc)
            invalidate_player_cache(player.region, player.game_name, player.tag_line, r)

        db.session.commit()

        job["status"] = "finished"
        job["finishedAt"] = _now_iso()
        job["result"] = {
            "requested": len(match_ids),
            "newMatches": len(imported_ids),
            "skippedExisting": skipped_existing,
            "notFound": not_found,
            "importedMatchIds": imported_ids,
        }
        job["error"] = None
        _save_job(r, job_id, job)
        return job
    except RiotClientError as exc:
        db.session.rollback()
        log.warning("Sync job %s failed with Riot error code=%s status=%s", job_id, exc.code, exc.status_code)
        job["status"] = "failed"
        job["finishedAt"] = _now_iso()
        job["error"] = {"code": exc.code, "message": exc.message}
        _save_job(r, job_id, job)
        return job
    except Exception as exc:
        db.session.rollback()
        log.exception("Sync job %s failed unexpectedly: %s", job_id, type(exc).__name__)
        job["status"] = "failed"
        job["finishedAt"] = _now_iso()
        job["error"] = {"code": "SYNC_FAILED", "message": "Unexpected error during match synchronization."}
        _save_job(r, job_id, job)
        return job
    finally:
        if owns_client:
            client.close()


def run_sync_job_in_app(app: Flask, job_id: str) -> dict[str, Any]:
    """Execute `execute_sync_job` inside a Flask application context (used by background threads)."""
    with app.app_context():
        return execute_sync_job(job_id)


def rq_sync_job_entry(job_id: str, config_name: str | None = None) -> dict[str, Any]:
    """Picklable top-level entrypoint for RQ workers."""
    from .. import create_app

    app = create_app(config_name or os.getenv("APP_ENV") or "dev")
    return run_sync_job_in_app(app, job_id)


def enqueue_sync_job(job_id: str, app: Flask | None = None) -> str:
    """Dispatch sync job according to `SYNC_MODE` (`inline`, `thread`, or `rq`). Returns effective mode."""
    target_app = app or current_app._get_current_object()  # type: ignore[attr-defined]
    mode = str(target_app.config.get("SYNC_MODE", "thread")).strip().lower()

    if mode == "inline":
        if not (target_app.config.get("RIOT_API_KEY") or "").strip():
            return "queued"
        execute_sync_job(job_id)
        return "inline"

    if mode == "rq" and not target_app.config.get("USE_FAKE_REDIS", False):
        try:
            from rq import Queue

            conn = redis_lib.Redis.from_url(target_app.config.get("REDIS_URL", "redis://localhost:6379/0"))
            q = Queue("sync", connection=conn)
            q.enqueue(rq_sync_job_entry, job_id, os.getenv("APP_ENV"))
            return "rq"
        except Exception as exc:
            log.warning("RQ enqueue unavailable (%s); falling back to thread mode.", type(exc).__name__)

    t = threading.Thread(
        target=run_sync_job_in_app,
        args=(target_app, job_id),
        name=f"sync-{job_id[:8]}",
        daemon=True,
    )
    t.start()
    return "thread"
