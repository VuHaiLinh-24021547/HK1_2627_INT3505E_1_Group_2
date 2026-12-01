"""Riot Games API client with 14-region routing, 2-tier Redis Token Bucket limiter, and 429 Retry-After handling."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable
from urllib.parse import quote

import httpx
from flask import current_app

from ..extensions import get_redis

log = logging.getLogger("app.services.riot_client")

_ACCOUNT_HOSTS = {
    "vn2": "asia.api.riotgames.com",
    "sg2": "asia.api.riotgames.com",
    "tw2": "asia.api.riotgames.com",
    "oc1": "asia.api.riotgames.com",
    "kr": "asia.api.riotgames.com",
    "jp1": "asia.api.riotgames.com",
    "euw1": "europe.api.riotgames.com",
    "eun1": "europe.api.riotgames.com",
    "tr1": "europe.api.riotgames.com",
    "ru": "europe.api.riotgames.com",
    "na1": "americas.api.riotgames.com",
    "br1": "americas.api.riotgames.com",
    "la1": "americas.api.riotgames.com",
    "la2": "americas.api.riotgames.com",
}

_MATCH_HOSTS = {
    "vn2": "sea.api.riotgames.com",
    "sg2": "sea.api.riotgames.com",
    "tw2": "sea.api.riotgames.com",
    "oc1": "sea.api.riotgames.com",
    "kr": "asia.api.riotgames.com",
    "jp1": "asia.api.riotgames.com",
    "euw1": "europe.api.riotgames.com",
    "eun1": "europe.api.riotgames.com",
    "tr1": "europe.api.riotgames.com",
    "ru": "europe.api.riotgames.com",
    "na1": "americas.api.riotgames.com",
    "br1": "americas.api.riotgames.com",
    "la1": "americas.api.riotgames.com",
    "la2": "americas.api.riotgames.com",
}

SUPPORTED_REGIONS = frozenset(_ACCOUNT_HOSTS.keys())


class RiotClientError(Exception):
    """Base exception for Riot API client failures."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class RiotNotFoundError(RiotClientError):
    """Raised when Riot API returns HTTP 404."""

    def __init__(self, message: str = "Resource not found on Riot API."):
        super().__init__(404, "RIOT_NOT_FOUND", message)


class RiotRateLimitError(RiotClientError):
    """Raised when Riot API returns HTTP 429 and retries are exhausted."""

    def __init__(self, retry_after: float = 1.0, message: str = "Riot API rate limit exceeded."):
        super().__init__(429, "RIOT_RATE_LIMITED", message)
        self.retry_after = retry_after


class RiotUpstreamError(RiotClientError):
    """Raised on Riot API auth/upstream/network errors (mapped to 502 Bad Gateway at API boundary)."""

    def __init__(self, status_code: int = 502, message: str = "Riot Games API upstream request failed."):
        super().__init__(status_code, "RIOT_UPSTREAM_ERROR", message)


def normalize_region(region: str) -> str:
    """Validate and normalize a Riot platform region code."""
    norm = (region or "").strip().lower()
    if norm not in SUPPORTED_REGIONS:
        raise ValueError(f"Unsupported Riot region '{region}'.")
    return norm


def get_platform_host(region: str) -> str:
    """Return the platform host (`{region}.api.riotgames.com`) for Summoner-V4 / League-V4."""
    norm = normalize_region(region)
    return f"{norm}.api.riotgames.com"


def get_account_host(region: str) -> str:
    """Return the regional host (`asia`/`europe`/`americas`) for Account-V1."""
    norm = normalize_region(region)
    return _ACCOUNT_HOSTS[norm]


def get_match_host(region: str) -> str:
    """Return the regional host (`sea`/`asia`/`europe`/`americas`) for Match-V5."""
    norm = normalize_region(region)
    return _MATCH_HOSTS[norm]


def infer_region_from_match_id(match_id: str) -> str:
    """Infer normalized Riot platform region from match_id prefix (e.g. `VN2_123` -> `vn2`)."""
    prefix = (match_id or "").split("_", 1)[0].strip().lower()
    return normalize_region(prefix)


class RedisTokenBucketLimiter:
    """Two-tier (short + long window) Token Bucket rate limiter backed by Redis/FakeRedis hashes."""

    def __init__(
        self,
        redis_client: Any,
        short_max: int = 20,
        short_window: float = 1.0,
        long_max: int = 100,
        long_window: float = 120.0,
        key_prefix: str = "riot:tb",
        time_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ):
        self.redis = redis_client
        self.short_max = float(short_max)
        self.short_window = float(short_window)
        self.long_max = float(long_max)
        self.long_window = float(long_window)
        self.key_prefix = key_prefix
        self._time_fn = time_fn or time.time
        self._sleep_fn = sleep_fn or time.sleep
        self._lock = threading.Lock()

    def _refill(self, key: str, capacity: float, window: float, now: float) -> tuple[float, float]:
        raw = self.redis.hgetall(key) or {}
        if not raw:
            return capacity, now
        try:
            tokens = float(raw.get("tokens", capacity))
            updated_at = float(raw.get("updated_at", now))
        except (TypeError, ValueError):
            return capacity, now

        elapsed = max(0.0, now - updated_at)
        rate = capacity / window if window > 0 else capacity
        refilled = min(capacity, tokens + elapsed * rate)
        return refilled, now

    def _save(self, key: str, tokens: float, ts: float, window: float) -> None:
        self.redis.hset(key, mapping={"tokens": f"{tokens:.6f}", "updated_at": f"{ts:.6f}"})
        ttl = max(60, int(window * 2))
        self.redis.expire(key, ttl)

    def acquire(self, bucket: str = "global") -> float:
        """Consume 1 token from both short and long buckets, sleeping if needed. Returns total sleep seconds."""
        total_slept = 0.0
        short_key = f"{self.key_prefix}:{bucket}:short"
        long_key = f"{self.key_prefix}:{bucket}:long"

        while True:
            wait_sec = 0.0
            with self._lock:
                now = self._time_fn()
                s_tokens, _ = self._refill(short_key, self.short_max, self.short_window, now)
                l_tokens, _ = self._refill(long_key, self.long_max, self.long_window, now)

                if s_tokens >= 1.0 and l_tokens >= 1.0:
                    self._save(short_key, s_tokens - 1.0, now, self.short_window)
                    self._save(long_key, l_tokens - 1.0, now, self.long_window)
                    return total_slept

                s_wait = (
                    (1.0 - s_tokens) * (self.short_window / self.short_max)
                    if s_tokens < 1.0 and self.short_max > 0
                    else 0.0
                )
                l_wait = (
                    (1.0 - l_tokens) * (self.long_window / self.long_max)
                    if l_tokens < 1.0 and self.long_max > 0
                    else 0.0
                )
                wait_sec = max(s_wait, l_wait, 0.001)

            self._sleep_fn(wait_sec)
            total_slept += wait_sec


def _parse_retry_after(header_val: str | None, default: float = 1.0) -> float:
    if not header_val:
        return default
    try:
        parsed = float(header_val.strip())
        return max(0.0, parsed)
    except ValueError:
        return default


class RiotClient:
    """Synchronous HTTP client for Riot Games APIs with rate limiting and 429 retry support."""

    def __init__(
        self,
        api_key: str,
        limiter: RedisTokenBucketLimiter | None = None,
        timeout: float = 10.0,
        max_retries: int = 3,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ):
        self._api_key = (api_key or "").strip()
        self.limiter = limiter
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self._sleep_fn = sleep_fn or time.sleep
        self._owns_client = http_client is None
        self._client = http_client

    @classmethod
    def from_current_app(cls) -> "RiotClient":
        cfg = current_app.config
        limiter = RedisTokenBucketLimiter(
            redis_client=get_redis(),
            short_max=int(cfg.get("RIOT_RATE_LIMIT_SHORT_MAX", 20)),
            short_window=float(cfg.get("RIOT_RATE_LIMIT_SHORT_WINDOW", 1.0)),
            long_max=int(cfg.get("RIOT_RATE_LIMIT_LONG_MAX", 100)),
            long_window=float(cfg.get("RIOT_RATE_LIMIT_LONG_WINDOW", 120.0)),
        )
        return cls(
            api_key=cfg.get("RIOT_API_KEY", ""),
            limiter=limiter,
            timeout=float(cfg.get("RIOT_HTTP_TIMEOUT_SEC", 10.0)),
            max_retries=int(cfg.get("RIOT_MAX_RETRIES", 3)),
        )

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "RiotClient":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout)
        return self._client

    def _request_json(
        self,
        host: str,
        path: str,
        params: dict[str, Any] | None = None,
        bucket: str | None = None,
    ) -> Any:
        if not self._api_key:
            raise RiotUpstreamError(502, "RIOT_API_KEY is not configured.")

        url = f"https://{host}{path}"
        headers = {"X-Riot-Token": self._api_key}
        client = self._get_client()
        eff_bucket = bucket or host

        for attempt in range(self.max_retries + 1):
            if self.limiter is not None:
                self.limiter.acquire(eff_bucket)

            try:
                resp = client.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                log.warning("Riot transport error host=%s path=%s attempt=%d err=%s", host, path, attempt, type(exc).__name__)
                if attempt < self.max_retries:
                    self._sleep_fn(0.25 * (2**attempt))
                    continue
                raise RiotUpstreamError(502, f"Network error reaching Riot API ({type(exc).__name__}).") from exc

            status = resp.status_code
            if 200 <= status < 300:
                return resp.json()

            if status == 404:
                raise RiotNotFoundError(f"Riot resource not found at {path}.")

            if status == 429:
                retry_after = _parse_retry_after(resp.headers.get("Retry-After"), default=1.0)
                if attempt < self.max_retries:
                    log.info("Riot 429 rate limited host=%s path=%s retry_after=%.2fs", host, path, retry_after)
                    self._sleep_fn(retry_after)
                    continue
                raise RiotRateLimitError(retry_after=retry_after, message=f"Riot API rate limit exceeded on {path}.")

            if status in {401, 403}:
                log.error("Riot authentication/authorization failed host=%s status=%d", host, status)
                raise RiotUpstreamError(status, f"Riot API rejected credentials (HTTP {status}).")

            if status >= 500:
                log.warning("Riot upstream %d host=%s path=%s attempt=%d", status, host, path, attempt)
                if attempt < self.max_retries:
                    self._sleep_fn(0.25 * (2**attempt))
                    continue
                raise RiotUpstreamError(status, f"Riot API returned upstream status {status}.")

            raise RiotUpstreamError(status, f"Riot API returned unexpected status {status}.")

        raise RiotUpstreamError(502, "Riot API request failed after retries.")

    def get_account_by_riot_id(self, region: str, game_name: str, tag_line: str) -> dict[str, Any]:
        host = get_account_host(region)
        path = f"/riot/account/v1/accounts/by-riot-id/{quote(game_name, safe='')}/{quote(tag_line, safe='')}"
        return self._request_json(host, path)

    def get_summoner_by_puuid(self, region: str, puuid: str) -> dict[str, Any]:
        host = get_platform_host(region)
        path = f"/lol/summoner/v4/summoners/by-puuid/{quote(puuid, safe='')}"
        return self._request_json(host, path)

    def get_league_entries_by_puuid(
        self,
        region: str,
        puuid: str,
        summoner_id: str | None = None,
    ) -> list[dict[str, Any]]:
        host = get_platform_host(region)
        if summoner_id:
            try:
                path = f"/lol/league/v4/entries/by-summoner/{quote(summoner_id, safe='')}"
                return self._request_json(host, path)
            except RiotNotFoundError:
                pass
        path = f"/lol/league/v4/entries/by-puuid/{quote(puuid, safe='')}"
        return self._request_json(host, path)

    def get_match_ids_by_puuid(
        self,
        region: str,
        puuid: str,
        count: int = 20,
        start: int = 0,
        queue_id: int | None = None,
    ) -> list[str]:
        host = get_match_host(region)
        path = f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids"
        params: dict[str, Any] = {"start": start, "count": count}
        if queue_id is not None:
            params["queue"] = queue_id
        return self._request_json(host, path, params=params)

    def get_match_detail(self, region: str, match_id: str) -> dict[str, Any]:
        host = get_match_host(region)
        path = f"/lol/match/v5/matches/{quote(match_id, safe='')}"
        return self._request_json(host, path)

    def get_match_timeline(self, region: str, match_id: str) -> dict[str, Any]:
        host = get_match_host(region)
        path = f"/lol/match/v5/matches/{quote(match_id, safe='')}/timeline"
        return self._request_json(host, path)

    def get_apex_league(
        self,
        region: str,
        tier: str = "challenger",
        queue: str = "RANKED_SOLO_5x5",
    ) -> dict[str, Any]:
        norm_tier = (tier or "challenger").strip().lower()
        if norm_tier not in {"challenger", "grandmaster", "master"}:
            raise ValueError(f"Unsupported apex tier '{tier}'. Expected challenger, grandmaster, or master.")
        host = get_platform_host(region)
        path = f"/lol/league/v4/{norm_tier}leagues/by-queue/{quote(queue, safe='')}"
        return self._request_json(host, path)

    def get_summoner_by_id(self, region: str, summoner_id: str) -> dict[str, Any]:
        host = get_platform_host(region)
        path = f"/lol/summoner/v4/summoners/{quote(summoner_id, safe='')}"
        return self._request_json(host, path)
