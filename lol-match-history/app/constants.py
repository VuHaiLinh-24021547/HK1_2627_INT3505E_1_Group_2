"""Shared constants and Redis key prefixes used across API and service layers."""
from __future__ import annotations

INT32_MAX = 2_147_483_647

PLAYER_RIOTID_CACHE_PREFIX = "player:riotid:"
SYNC_COOLDOWN_PREFIX = "sync:cooldown:"
SYNC_JOB_PREFIX = "sync:job:"
