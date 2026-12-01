from __future__ import annotations

import httpx
import respx

from app.extensions import db, get_redis
from app.models import Player
from app.services.player_service import get_player_by_riot_id, player_riotid_cache_key


def test_get_player_endpoint_cache_db_and_live_cooldown(app, client, auth_headers, seeded_db):
    headers = auth_headers(["players:read"])

    # 1. DB hit (Player1#VN2 seeded by seeded_db) -> 200 and populates Redis cache
    r1 = client.get("/api/v1/regions/VN2/players/player1/vn2", headers=headers)
    assert r1.status_code == 200
    body = r1.get_json()
    assert body["puuid"] == seeded_db
    assert body["riotId"] == "Player1#VN2"
    assert body["soloTier"] == "EMERALD"
    assert body["soloWinRate"] == 52.5
    assert body["canSync"] is True
    assert body["cooldownRemainingSec"] == 0

    # 2. Set active cooldown in Redis, ensure Redis cache hit STILL reflects live cooldown!
    with app.app_context():
        r = get_redis()
        assert r.get(player_riotid_cache_key("vn2", "player1", "vn2")) is not None
        r.set(f"sync:cooldown:{seeded_db}", "1", ex=75)

    r2 = client.get("/api/v1/regions/vn2/players/Player1/VN2", headers=headers)
    assert r2.status_code == 200
    body2 = r2.get_json()
    assert body2["canSync"] is False
    assert 1 <= body2["cooldownRemainingSec"] <= 75

    # 3. Invalid region -> 400 RFC 9457
    r_bad_reg = client.get("/api/v1/regions/mars/players/Player1/VN2", headers=headers)
    assert r_bad_reg.status_code == 400
    assert r_bad_reg.get_json()["code"] == "INVALID_REGION"

    # 4. Missing player with no RIOT_API_KEY -> 404
    r_404 = client.get("/api/v1/regions/vn2/players/Ghost/VN2", headers=headers)
    assert r_404.status_code == 404
    assert r_404.get_json()["code"] == "PLAYER_NOT_FOUND"

    # 5. Insufficient scope -> 403
    r_403 = client.get("/api/v1/regions/vn2/players/Player1/VN2", headers=auth_headers(["matches:read"]))
    assert r_403.status_code == 403


@respx.mock
def test_get_player_riot_fallback_upserts_and_maps_errors(app, client, auth_headers):
    app.config["RIOT_API_KEY"] = "RGAPI-test-key"
    headers = auth_headers(["players:read"])

    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Faker/KR1").mock(
        return_value=httpx.Response(200, json={"puuid": "faker-puuid-1", "gameName": "Faker", "tagLine": "KR1"})
    )
    respx.get("https://kr.api.riotgames.com/lol/summoner/v4/summoners/by-puuid/faker-puuid-1").mock(
        return_value=httpx.Response(200, json={"id": "sum-faker", "profileIconId": 10, "summonerLevel": 500})
    )
    respx.get("https://kr.api.riotgames.com/lol/league/v4/entries/by-summoner/sum-faker").mock(
        return_value=httpx.Response(
            200,
            json=[{"queueType": "RANKED_SOLO_5x5", "tier": "CHALLENGER", "rank": "I", "leaguePoints": 1200, "wins": 100, "losses": 50}],
        )
    )

    resp = client.get("/api/v1/regions/kr/players/Faker/KR1", headers=headers)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["puuid"] == "faker-puuid-1"
    assert data["soloTier"] == "CHALLENGER"
    assert data["soloLp"] == 1200

    with app.app_context():
        saved = db.session.get(Player, "faker-puuid-1")
        assert saved is not None
        assert saved.solo_tier == "CHALLENGER"

    # Riot 404 -> API 404
    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Missing/KR1").mock(
        return_value=httpx.Response(404)
    )
    r_404 = client.get("/api/v1/regions/kr/players/Missing/KR1", headers=headers)
    assert r_404.status_code == 404
    assert r_404.get_json()["code"] == "PLAYER_NOT_FOUND"

    # Riot 503 -> API 502 with upstreamStatus
    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Down/KR1").mock(
        return_value=httpx.Response(503)
    )
    with app.app_context():
        app.config["RIOT_MAX_RETRIES"] = 0
        try:
            r_502 = client.get("/api/v1/regions/kr/players/Down/KR1", headers=headers)
            assert r_502.status_code == 502
            assert r_502.get_json()["code"] == "RIOT_UPSTREAM_ERROR"
            assert r_502.get_json()["upstreamStatus"] == 503
        finally:
            app.config["RIOT_MAX_RETRIES"] = 3
            app.config["RIOT_API_KEY"] = ""
            # Ensure helper direct call check
            assert get_player_by_riot_id("kr", "Faker", "KR1")["puuid"] == "faker-puuid-1"
