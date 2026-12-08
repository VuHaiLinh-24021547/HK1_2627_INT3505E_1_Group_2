"""Player lookup and profile serialization service (Redis -> DB -> Riot API)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from flask import current_app
from sqlalchemy import func, select

from ..constants import PLAYER_RIOTID_CACHE_PREFIX, SYNC_COOLDOWN_PREFIX
from ..exceptions import ApiError
from ..extensions import db, get_redis
from ..models import Player
from .riot_client import RiotClient, RiotClientError, RiotNotFoundError, normalize_region


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def get_sync_cooldown_status(puuid: str, redis_client: Any | None = None) -> tuple[bool, int]:
    """Return `(can_sync, cooldown_remaining_sec)` from Redis TTL."""
    r = redis_client or get_redis()
    ttl = int(r.ttl(f"{SYNC_COOLDOWN_PREFIX}{puuid}"))
    if ttl > 0:
        return False, ttl
    return True, 0


def serialize_player(player: Player | dict[str, Any], redis_client: Any | None = None) -> dict[str, Any]:
    """Serialize a `Player` ORM object or cached dict into the OpenAPI `PlayerProfile` schema."""
    if isinstance(player, dict):
        puuid = player["puuid"]
        wins = int(player.get("soloWins", 0) or 0)
        losses = int(player.get("soloLosses", 0) or 0)
        total = wins + losses
        can_sync, remaining = get_sync_cooldown_status(puuid, redis_client)
        return {
            **player,
            "soloWinRate": round(wins * 100 / total, 1) if total > 0 else None,
            "canSync": can_sync,
            "cooldownRemainingSec": remaining,
        }

    wins = int(player.solo_wins or 0)
    losses = int(player.solo_losses or 0)
    total = wins + losses
    can_sync, remaining = get_sync_cooldown_status(player.puuid, redis_client)
    return {
        "puuid": player.puuid,
        "region": player.region,
        "gameName": player.game_name,
        "tagLine": player.tag_line,
        "riotId": f"{player.game_name}#{player.tag_line}",
        "profileIconId": player.profile_icon_id,
        "summonerLevel": player.summoner_level,
        "soloTier": player.solo_tier,
        "soloRank": player.solo_rank,
        "soloLp": int(player.solo_lp or 0),
        "soloWins": wins,
        "soloLosses": losses,
        "soloWinRate": round(wins * 100 / total, 1) if total > 0 else None,
        "lastSyncedAt": _iso_utc(player.last_synced_at),
        "updatedAt": _iso_utc(player.updated_at),
        "canSync": can_sync,
        "cooldownRemainingSec": remaining,
    }


def player_riotid_cache_key(region: str, game_name: str, tag_line: str) -> str:
    return f"{PLAYER_RIOTID_CACHE_PREFIX}{region.lower()}:{game_name.strip().lower()}:{tag_line.strip().lower()}"


def invalidate_player_cache(region: str, game_name: str, tag_line: str, redis_client: Any | None = None) -> None:
    r = redis_client or get_redis()
    r.delete(player_riotid_cache_key(region, game_name, tag_line))


def get_player_by_riot_id(
    region: str,
    game_name: str,
    tag_line: str,
    riot_client: RiotClient | None = None,
) -> dict[str, Any]:
    """Lookup player profile in order: Redis cache -> DB -> Riot API (upserting & caching)."""
    try:
        norm_region = normalize_region(region)
    except ValueError as exc:
        raise ApiError(400, "INVALID_REGION", str(exc)) from None

    clean_name = (game_name or "").strip()
    clean_tag = (tag_line or "").strip()
    has_control = any(ord(ch) < 32 or ord(ch) == 127 for ch in (game_name or "") + (tag_line or ""))
    if has_control or not clean_name or len(clean_name) > 16 or not clean_tag or len(clean_tag) > 5:
        raise ApiError(
            400,
            "INVALID_RIOT_ID",
            "gameName (1-16 chars) and tagLine (1-5 chars) are required and must not contain control characters.",
        )

    r = get_redis()
    cache_ttl = int(current_app.config.get("PLAYER_CACHE_TTL_SEC", 300))
    cache_key = player_riotid_cache_key(norm_region, clean_name, clean_tag)

    cached_raw = r.get(cache_key)
    if cached_raw:
        try:
            cached = json.loads(cached_raw)
            return serialize_player(cached, r)
        except (json.JSONDecodeError, KeyError, TypeError):
            r.delete(cache_key)

    stmt = select(Player).where(
        Player.region == norm_region,
        func.lower(Player.game_name) == clean_name.lower(),
        func.lower(Player.tag_line) == clean_tag.lower(),
    )
    existing = db.session.execute(stmt).scalar_one_or_none()
    if existing is not None:
        profile = serialize_player(existing, r)
        r.set(cache_key, json.dumps(profile), ex=cache_ttl)
        return profile

    if riot_client is None and not (current_app.config.get("RIOT_API_KEY") or "").strip():
        raise ApiError(404, "PLAYER_NOT_FOUND", f"Player '{clean_name}#{clean_tag}' in '{norm_region}' was not found.")

    client = riot_client or RiotClient.from_current_app()
    owns_client = riot_client is None
    try:
        account = client.get_account_by_riot_id(norm_region, clean_name, clean_tag)
        puuid = account["puuid"]
        resolved_name = account.get("gameName") or clean_name
        resolved_tag = account.get("tagLine") or clean_tag

        summoner = client.get_summoner_by_puuid(norm_region, puuid)
        entries = client.get_league_entries_by_puuid(norm_region, puuid, summoner_id=summoner.get("id"))
    except RiotNotFoundError:
        raise ApiError(
            404,
            "PLAYER_NOT_FOUND",
            f"Player '{clean_name}#{clean_tag}' in '{norm_region}' was not found.",
        ) from None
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

    solo = next((e for e in (entries or []) if e.get("queueType") == "RANKED_SOLO_5x5"), None)
    existing_by_puuid = db.session.get(Player, puuid)
    last_synced_at = existing_by_puuid.last_synced_at if existing_by_puuid else None

    player = Player(
        puuid=puuid,
        region=norm_region,
        game_name=resolved_name,
        tag_line=resolved_tag,
        profile_icon_id=summoner.get("profileIconId"),
        summoner_level=summoner.get("summonerLevel"),
        solo_tier=solo.get("tier") if solo else None,
        solo_rank=solo.get("rank") if solo else None,
        solo_lp=int(solo.get("leaguePoints", 0)) if solo else 0,
        solo_wins=int(solo.get("wins", 0)) if solo else 0,
        solo_losses=int(solo.get("losses", 0)) if solo else 0,
        last_synced_at=last_synced_at,
    )
    merged = db.session.merge(player)
    db.session.commit()

    profile = serialize_player(merged, r)
    r.set(cache_key, json.dumps(profile), ex=cache_ttl)
    if resolved_name.lower() != clean_name.lower() or resolved_tag.lower() != clean_tag.lower():
        r.set(player_riotid_cache_key(norm_region, resolved_name, resolved_tag), json.dumps(profile), ex=cache_ttl)
    return profile
