from __future__ import annotations

import fakeredis
import httpx
import pytest
import respx

from app.services.riot_client import (
    SUPPORTED_REGIONS,
    RedisTokenBucketLimiter,
    RiotClient,
    RiotNotFoundError,
    RiotRateLimitError,
    RiotUpstreamError,
    get_account_host,
    get_match_host,
    get_platform_host,
    infer_region_from_match_id,
    normalize_region,
)


def test_region_routing_for_all_14_regions():
    assert len(SUPPORTED_REGIONS) == 14
    expected = {
        "vn2": ("vn2.api.riotgames.com", "asia.api.riotgames.com", "sea.api.riotgames.com"),
        "sg2": ("sg2.api.riotgames.com", "asia.api.riotgames.com", "sea.api.riotgames.com"),
        "tw2": ("tw2.api.riotgames.com", "asia.api.riotgames.com", "sea.api.riotgames.com"),
        "oc1": ("oc1.api.riotgames.com", "asia.api.riotgames.com", "sea.api.riotgames.com"),
        "kr": ("kr.api.riotgames.com", "asia.api.riotgames.com", "asia.api.riotgames.com"),
        "jp1": ("jp1.api.riotgames.com", "asia.api.riotgames.com", "asia.api.riotgames.com"),
        "euw1": ("euw1.api.riotgames.com", "europe.api.riotgames.com", "europe.api.riotgames.com"),
        "eun1": ("eun1.api.riotgames.com", "europe.api.riotgames.com", "europe.api.riotgames.com"),
        "tr1": ("tr1.api.riotgames.com", "europe.api.riotgames.com", "europe.api.riotgames.com"),
        "ru": ("ru.api.riotgames.com", "europe.api.riotgames.com", "europe.api.riotgames.com"),
        "na1": ("na1.api.riotgames.com", "americas.api.riotgames.com", "americas.api.riotgames.com"),
        "br1": ("br1.api.riotgames.com", "americas.api.riotgames.com", "americas.api.riotgames.com"),
        "la1": ("la1.api.riotgames.com", "americas.api.riotgames.com", "americas.api.riotgames.com"),
        "la2": ("la2.api.riotgames.com", "americas.api.riotgames.com", "americas.api.riotgames.com"),
    }
    for region, (plat, acc, match) in expected.items():
        assert normalize_region(f" {region.upper()} ") == region
        assert get_platform_host(region) == plat
        assert get_account_host(region) == acc
        assert get_match_host(region) == match

    assert infer_region_from_match_id("VN2_492817269") == "vn2"
    assert infer_region_from_match_id("KR_12345") == "kr"

    with pytest.raises(ValueError):
        normalize_region("invalid_region")
    with pytest.raises(ValueError):
        infer_region_from_match_id("BAD_123")


def test_token_bucket_two_tier_short_and_long_limits():
    r = fakeredis.FakeRedis(decode_responses=True)
    now = [100.0]
    sleeps: list[float] = []

    def fake_time() -> float:
        return now[0]

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        now[0] += sec

    limiter = RedisTokenBucketLimiter(
        redis_client=r,
        short_max=2,
        short_window=1.0,
        long_max=4,
        long_window=10.0,
        time_fn=fake_time,
        sleep_fn=fake_sleep,
    )

    # First 2 requests use short burst immediately
    assert limiter.acquire("test") == 0.0
    assert limiter.acquire("test") == 0.0
    # 3rd hits short limit (waits 0.5s for 1 token at 2/s)
    slept_3 = limiter.acquire("test")
    assert slept_3 == pytest.approx(0.5, abs=1e-6)
    # 4th hits short limit again (waits 0.5s), consumes 4th long token
    slept_4 = limiter.acquire("test")
    assert slept_4 == pytest.approx(0.5, abs=1e-6)
    # 5th hits long limit (short replenished at 0.5s, long needs 2.5s at 0.4/s -> waits ~2.5s - 0.5s or full 2.5s)
    slept_5 = limiter.acquire("test")
    assert slept_5 >= 1.5
    assert sum(sleeps) >= 2.5


@respx.mock
def test_riot_client_endpoints_and_429_retry_after():
    sleeps: list[float] = []
    client = RiotClient(
        api_key="RGAPI-secret-key-do-not-leak",
        max_retries=2,
        sleep_fn=sleeps.append,
    )

    # 1st attempt returns 429 with Retry-After: 2, 2nd succeeds
    acc_route = respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Player1/VN2").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"puuid": "p-123", "gameName": "Player1", "tagLine": "VN2"}),
        ]
    )
    respx.get("https://vn2.api.riotgames.com/lol/summoner/v4/summoners/by-puuid/p-123").mock(
        return_value=httpx.Response(200, json={"id": "sum-1", "profileIconId": 588, "summonerLevel": 240})
    )
    respx.get("https://vn2.api.riotgames.com/lol/league/v4/entries/by-summoner/sum-1").mock(
        return_value=httpx.Response(200, json=[{"queueType": "RANKED_SOLO_5x5", "tier": "DIAMOND", "rank": "IV"}])
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/p-123/ids").mock(
        return_value=httpx.Response(200, json=["VN2_1", "VN2_2"])
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_1").mock(
        return_value=httpx.Response(200, json={"metadata": {"matchId": "VN2_1"}, "info": {}})
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_1/timeline").mock(
        return_value=httpx.Response(200, json={"info": {"frames": []}})
    )

    acc = client.get_account_by_riot_id("vn2", "Player1", "VN2")
    assert acc["puuid"] == "p-123"
    assert acc_route.call_count == 2
    assert sleeps == [2.0]

    summ = client.get_summoner_by_puuid("vn2", "p-123")
    assert summ["summonerLevel"] == 240

    entries = client.get_league_entries_by_puuid("vn2", "p-123", summoner_id="sum-1")
    assert len(entries) == 1

    mids = client.get_match_ids_by_puuid("vn2", "p-123", count=10, queue_id=420)
    assert mids == ["VN2_1", "VN2_2"]
    assert client.get_match_detail("vn2", "VN2_1")["metadata"]["matchId"] == "VN2_1"
    assert client.get_match_timeline("vn2", "VN2_1")["info"] == {"frames": []}
    client.close()


@respx.mock
def test_riot_client_errors_and_secret_safety():
    secret = "RGAPI-super-secret-token-999"
    sleeps: list[float] = []
    client = RiotClient(api_key=secret, max_retries=1, sleep_fn=sleeps.append)

    # 404 -> RiotNotFoundError immediately
    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/NoOne/VN2").mock(
        return_value=httpx.Response(404)
    )
    with pytest.raises(RiotNotFoundError):
        client.get_account_by_riot_id("vn2", "NoOne", "VN2")

    # Exhausted 429 -> RiotRateLimitError
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_429").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "3"})
    )
    with pytest.raises(RiotRateLimitError) as exc_429:
        client.get_match_detail("vn2", "VN2_429")
    assert exc_429.value.retry_after == 3.0
    assert secret not in str(exc_429.value)

    # 5xx retry -> then RiotUpstreamError
    route_503 = respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_503").mock(
        return_value=httpx.Response(503)
    )
    with pytest.raises(RiotUpstreamError) as exc_503:
        client.get_match_detail("vn2", "VN2_503")
    assert route_503.call_count == 2
    assert exc_503.value.status_code == 503
    assert secret not in str(exc_503.value)

    # 401/403 -> RiotUpstreamError without leaking api key
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_403").mock(
        return_value=httpx.Response(403)
    )
    with pytest.raises(RiotUpstreamError) as exc_403:
        client.get_match_detail("vn2", "VN2_403")
    assert exc_403.value.status_code == 403
    assert secret not in str(exc_403.value)

    # TransportError -> retry then RiotUpstreamError
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_NET").mock(
        side_effect=httpx.ConnectError("connection dropped")
    )
    with pytest.raises(RiotUpstreamError) as exc_net:
        client.get_match_detail("vn2", "VN2_NET")
    assert exc_net.value.status_code == 502
    assert secret not in str(exc_net.value)

    # Empty API key -> immediate RiotUpstreamError
    with RiotClient(api_key="") as empty_client:
        with pytest.raises(RiotUpstreamError):
            empty_client.get_match_detail("vn2", "VN2_1")
    client.close()


@respx.mock
def test_riot_client_buckets_by_routing_host():
    r = fakeredis.FakeRedis(decode_responses=True)
    limiter = RedisTokenBucketLimiter(redis_client=r, short_max=20, short_window=1.0, long_max=100, long_window=120.0)
    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Player1/VN2").mock(
        return_value=httpx.Response(200, json={"puuid": "p-1"})
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/p-1/ids").mock(
        return_value=httpx.Response(200, json=["VN2_1"])
    )
    with RiotClient(api_key="RGAPI-bucket-test", limiter=limiter) as rc:
        rc.get_account_by_riot_id("vn2", "Player1", "VN2")
        rc.get_match_ids_by_puuid("vn2", "p-1")

    assert r.hgetall("riot:tb:asia.api.riotgames.com:short") != {}
    assert r.hgetall("riot:tb:sea.api.riotgames.com:short") != {}
