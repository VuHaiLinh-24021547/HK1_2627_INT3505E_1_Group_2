"""Snowball BFS match crawler bot collecting ranked matches with timelines & coordinates."""
from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any, Callable

from sqlalchemy import select

from ..extensions import db
from ..models import MatchTimeline
from .riot_client import RiotClient, RiotClientError, RiotNotFoundError, normalize_region
from .sync_service import parse_riot_match
from .timeline_service import parse_riot_timeline

log = logging.getLogger("app.services.crawler_service")

MIN_MATCH_DURATION_SEC = 600
DEFAULT_QUEUE_ID = 420


def resolve_seed_puuids(
    riot_client: RiotClient,
    region: str,
    seed_riot_id: str | None = None,
    tier: str = "challenger",
    max_seeds: int = 10,
) -> list[str]:
    """Resolve starting seed PUUIDs from `"GameName#TagLine"` or League-V4 apex entries."""
    norm_region = normalize_region(region)
    if seed_riot_id:
        if "#" not in seed_riot_id:
            raise ValueError("seed_riot_id must be in 'GameName#TagLine' format.")
        game_name, tag_line = seed_riot_id.split("#", 1)
        account = riot_client.get_account_by_riot_id(norm_region, game_name.strip(), tag_line.strip())
        puuid = account.get("puuid")
        return [puuid] if puuid else []

    candidate_tiers = [tier.strip().lower()] + [
        t for t in ("challenger", "grandmaster", "master") if t != tier.strip().lower()
    ]
    entries: list[dict[str, Any]] = []
    for cand_tier in candidate_tiers:
        league = riot_client.get_apex_league(norm_region, tier=cand_tier)
        entries = list(league.get("entries") or [])
        if entries:
            break
    entries.sort(key=lambda e: int(e.get("leaguePoints") or 0), reverse=True)

    puuids: list[str] = []
    for entry in entries:
        if len(puuids) >= max_seeds:
            break
        puuid = entry.get("puuid")
        if not puuid and entry.get("summonerId"):
            try:
                summ = riot_client.get_summoner_by_id(norm_region, str(entry["summonerId"]))
                puuid = summ.get("puuid")
            except RiotNotFoundError:
                continue
        if puuid and puuid not in puuids:
            puuids.append(str(puuid))
    return puuids


def crawl_matches(
    region: str = "vn2",
    target_matches: int = 200,
    queue_id: int | None = DEFAULT_QUEUE_ID,
    seed_riot_id: str | None = None,
    tier: str = "challenger",
    matches_per_player: int = 20,
    min_duration_sec: int = MIN_MATCH_DURATION_SEC,
    riot_client: RiotClient | None = None,
    progress_every: int = 10,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Crawl ranked matches via BFS snowball over participants, skipping remakes and duplicates."""
    norm_region = normalize_region(region)
    client = riot_client or RiotClient.from_current_app()
    owns_client = riot_client is None

    try:
        seed_puuids = resolve_seed_puuids(
            client,
            norm_region,
            seed_riot_id=seed_riot_id,
            tier=tier,
        )
        queue: deque[str] = deque(seed_puuids)
        visited_puuids: set[str] = set()
        seen_match_ids: set[str] = set(db.session.execute(select(MatchTimeline.match_id)).scalars().all())

        crawled_ids: list[str] = []
        skipped_existing = 0
        skipped_remake = 0
        skipped_no_timeline = 0
        not_found = 0

        while queue and len(crawled_ids) < target_matches:
            puuid = queue.popleft()
            if puuid in visited_puuids:
                continue
            visited_puuids.add(puuid)

            try:
                match_ids = client.get_match_ids_by_puuid(
                    norm_region,
                    puuid,
                    count=matches_per_player,
                    queue_id=queue_id,
                )
            except RiotNotFoundError:
                continue
            except RiotClientError as exc:
                if exc.status_code in {401, 403}:
                    raise
                log.warning("Skipping player %s after Riot error (%s)", puuid[:12], exc.code)
                time.sleep(float(getattr(exc, "retry_after", 2.0)))
                continue

            for mid in match_ids:
                if len(crawled_ids) >= target_matches:
                    break
                if mid in seen_match_ids:
                    skipped_existing += 1
                    continue
                seen_match_ids.add(mid)

                try:
                    raw_match = client.get_match_detail(norm_region, mid)
                except RiotNotFoundError:
                    not_found += 1
                    continue
                except RiotClientError as exc:
                    if exc.status_code in {401, 403}:
                        raise
                    log.warning("Skipping match %s detail after Riot error (%s)", mid, exc.code)
                    time.sleep(float(getattr(exc, "retry_after", 2.0)))
                    continue

                info = raw_match.get("info") or {}
                duration = int(info.get("gameDuration") or 0)
                participants_raw = info.get("participants") or []
                if duration < min_duration_sec or len(participants_raw) < 10:
                    skipped_remake += 1
                    continue

                try:
                    raw_timeline = client.get_match_timeline(norm_region, mid)
                except RiotNotFoundError:
                    skipped_no_timeline += 1
                    continue
                except RiotClientError as exc:
                    if exc.status_code in {401, 403}:
                        raise
                    log.warning("Skipping match %s timeline after Riot error (%s)", mid, exc.code)
                    time.sleep(float(getattr(exc, "retry_after", 2.0)))
                    continue

                match_obj, participant_objs = parse_riot_match(raw_match, norm_region)
                interval_ms, frames_out, events_out = parse_riot_timeline(raw_timeline)
                if not frames_out:
                    skipped_no_timeline += 1
                    continue

                db.session.merge(match_obj)
                for p_obj in participant_objs:
                    db.session.merge(p_obj)
                db.session.merge(
                    MatchTimeline(
                        match_id=match_obj.match_id,
                        interval_ms=interval_ms,
                        frames_jsonb=frames_out,
                        events_jsonb=events_out,
                    )
                )
                db.session.commit()
                crawled_ids.append(match_obj.match_id)
                count_now = len(crawled_ids)
                if progress_every > 0 and (count_now % progress_every == 0 or count_now == target_matches):
                    log.info("Crawl progress [%s]: %d/%d matches (latest=%s)", norm_region, count_now, target_matches, match_obj.match_id)
                    if progress_callback is not None:
                        progress_callback(count_now, target_matches, match_obj.match_id)

                for p_raw in participants_raw:
                    p_puuid = p_raw.get("puuid")
                    if p_puuid and p_puuid not in visited_puuids:
                        queue.append(str(p_puuid))

        return {
            "region": norm_region,
            "target": target_matches,
            "crawledNew": len(crawled_ids),
            "skippedExisting": skipped_existing,
            "skippedRemake": skipped_remake,
            "skippedNoTimeline": skipped_no_timeline,
            "notFound": not_found,
            "visitedPlayers": len(visited_puuids),
            "crawledMatchIds": crawled_ids,
        }
    finally:
        if owns_client:
            client.close()
