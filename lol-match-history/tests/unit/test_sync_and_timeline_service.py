from __future__ import annotations

import time
import uuid

import httpx
import pytest
import respx

from app import create_app
from app.api.errors import ApiError
from app.config import DevLiteConfig
from app.extensions import db, get_redis
from app.models import Match, MatchTimeline, Player
from app.services.sync_service import enqueue_sync_job, execute_sync_job
from app.services.timeline_service import get_or_fetch_timeline, serialize_timeline_for_review
from tests.conftest import TEST_PUUID


def _fake_riot_match(match_id: str, game_creation: int = 1763800000000) -> dict:
    participants = []
    roles = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
    for i in range(10):
        team_id = 100 if i < 5 else 200
        puuid = TEST_PUUID if i == 2 else f"other-puuid-{match_id}-{i}"
        participants.append(
            {
                "puuid": puuid,
                "riotIdGameName": "Player1" if i == 2 else f"P{i}",
                "riotIdTagline": "VN2",
                "teamId": team_id,
                "teamPosition": roles[i % 5],
                "championId": 157 if i == 2 else 100 + i,
                "win": team_id == 100,
                "kills": 6,
                "deaths": 2,
                "assists": 8,
                "totalMinionsKilled": 190,
                "neutralMinionsKilled": 20,
                "goldEarned": 13500,
                "totalDamageDealtToChampions": 22000,
                "visionScore": 25,
                "item0": 3153,
                "item1": 3031,
                "summoner1Id": 4,
                "summoner2Id": 14,
                "perks": {"styles": [{"selections": [{"perk": 8008}]}]},
            }
        )
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "queueId": 420,
            "gameCreation": game_creation,
            "gameDuration": 1850,
            "gameVersion": "16.23.621.1234",
            "teams": [
                {
                    "teamId": 100,
                    "win": True,
                    "objectives": {
                        "champion": {"kills": 25},
                        "baron": {"kills": 1},
                        "dragon": {"kills": 3},
                        "riftHerald": {"kills": 1},
                        "horde": {"kills": 3},
                        "tower": {"kills": 8},
                        "inhibitor": {"kills": 1},
                    },
                    "bans": [{"championId": 238}],
                },
                {
                    "teamId": 200,
                    "win": False,
                    "objectives": {"champion": {"kills": 15}},
                    "bans": [],
                },
            ],
            "participants": participants,
        },
    }


def _fake_riot_timeline() -> dict:
    return {
        "metadata": {"participants": [f"puuid-slot-{i}" for i in range(1, 11)]},
        "info": {
            "frameInterval": 60000,
            "participants": [{"participantId": i, "puuid": f"puuid-slot-{i}"} for i in range(1, 11)],
            "frames": [
                {
                    "timestamp": 600000,
                    "participantFrames": {
                        "1": {"participantId": 1, "totalGold": 3500, "xp": 4100, "level": 9, "minionsKilled": 80, "jungleMinionsKilled": 12, "position": {"x": 2400, "y": 12200}},
                        "6": {"participantId": 6, "totalGold": 3100, "xp": 3800, "level": 8, "minionsKilled": 74, "jungleMinionsKilled": 8, "position": {"x": 12000, "y": 2400}},
                    },
                    "events": [
                        {"timestamp": 310000, "type": "ITEM_PURCHASED", "participantId": 3, "itemId": 3006},
                        {"timestamp": 622000, "type": "CHAMPION_KILL", "killerId": 3, "victimId": 8, "assistingParticipantIds": [2], "position": {"x": 7400, "y": 7500}},
                        {"timestamp": 623000, "type": "WARD_PLACED", "creatorId": 3},
                    ],
                }
            ],
        }
    }


@respx.mock
def test_sync_job_dedup_not_found_and_inline_execution(app, client, auth_headers, seeded_db):
    app.config["RIOT_API_KEY"] = "RGAPI-sync-test"
    headers = auth_headers(["players:sync"])

    # VN2_492817260 already exists in seeded_db; VN2_NEW_1 succeeds; VN2_404 returns 404
    respx.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/{seeded_db}/ids").mock(
        return_value=httpx.Response(200, json=["VN2_492817260", "VN2_NEW_1", "VN2_404"])
    )
    detail_existing = respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_492817260").mock(
        return_value=httpx.Response(200, json=_fake_riot_match("VN2_492817260"))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_NEW_1").mock(
        return_value=httpx.Response(200, json=_fake_riot_match("VN2_NEW_1"))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_404").mock(
        return_value=httpx.Response(404)
    )
    respx.get(f"https://vn2.api.riotgames.com/lol/summoner/v4/summoners/by-puuid/{seeded_db}").mock(
        return_value=httpx.Response(200, json={"profileIconId": 777, "summonerLevel": 255})
    )
    respx.get(f"https://vn2.api.riotgames.com/lol/league/v4/entries/by-puuid/{seeded_db}").mock(
        return_value=httpx.Response(
            200,
            json=[{"queueType": "RANKED_SOLO_5x5", "tier": "DIAMOND", "rank": "IV", "leaguePoints": 18, "wins": 50, "losses": 40}],
        )
    )

    try:
        r = client.post(
            f"/api/v1/players/{seeded_db}/sync-jobs",
            json={"region": "vn2", "count": 5},
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert r.status_code == 202
        body = r.get_json()
        assert body["status"] == "finished"
        assert body["result"] == {
            "requested": 3,
            "newMatches": 1,
            "skippedExisting": 1,
            "notFound": 1,
            "importedMatchIds": ["VN2_NEW_1"],
        }
        assert detail_existing.call_count == 0

        with app.app_context():
            assert db.session.get(Match, "VN2_NEW_1") is not None
            player = db.session.get(Player, seeded_db)
            assert player is not None and player.last_synced_at is not None
            assert player.solo_tier == "DIAMOND"
            assert player.solo_lp == 18
            assert player.summoner_level == 255
    finally:
        app.config["RIOT_API_KEY"] = ""


@respx.mock
def test_sync_job_failure_records_error_safely(app, seeded_db):
    secret = "RGAPI-secret-sync-fail"
    app.config["RIOT_API_KEY"] = secret
    app.config["RIOT_MAX_RETRIES"] = 0

    respx.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/{seeded_db}/ids").mock(
        return_value=httpx.Response(503)
    )

    with app.app_context():
        r = get_redis()
        job_id = uuid.uuid4().hex
        r.set(
            f"sync:job:{job_id}",
            '{"jobId":"' + job_id + '","status":"queued","puuid":"' + seeded_db + '","region":"vn2","count":5,"queueId":null}',
            ex=60,
        )
        res = execute_sync_job(job_id)
        assert res["status"] == "failed"
        assert res["error"]["code"] == "RIOT_UPSTREAM_ERROR"
        assert secret not in res["error"]["message"]

    app.config["RIOT_API_KEY"] = ""
    app.config["RIOT_MAX_RETRIES"] = 3


def test_enqueue_sync_job_thread_and_rq_fallback(tmp_path, monkeypatch):
    db_file = tmp_path / "thread_sync.db"
    monkeypatch.setattr(DevLiteConfig, "SECRET_KEY", "test-thread-secret-key")
    monkeypatch.setattr(DevLiteConfig, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{db_file.as_posix()}")
    app = create_app("devlite")
    app.config["RIOT_API_KEY"] = "RGAPI-thread-test"

    with app.app_context():
        db.create_all()
        db.session.add(Player(puuid=TEST_PUUID, region="vn2", game_name="Player1", tag_line="VN2"))
        db.session.commit()

        r = get_redis()
        job_id = uuid.uuid4().hex
        r.set(
            f"sync:job:{job_id}",
            '{"jobId":"' + job_id + '","status":"queued","puuid":"' + TEST_PUUID + '","region":"vn2","count":5,"queueId":null}',
            ex=60,
        )

        with respx.mock(assert_all_called=False) as router:
            router.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/{TEST_PUUID}/ids").mock(
                return_value=httpx.Response(200, json=[])
            )
            mode = enqueue_sync_job(job_id, app=app)
            assert mode == "thread"

            deadline = time.monotonic() + 3.0
            raw = None
            while time.monotonic() < deadline:
                raw = r.get(f"sync:job:{job_id}")
                if raw and '"finished"' in raw:
                    break
                time.sleep(0.05)
            assert raw is not None and '"finished"' in raw

        # Also test rq mode with USE_FAKE_REDIS=True falls back cleanly to thread
        app.config["SYNC_MODE"] = "rq"
        job_id2 = uuid.uuid4().hex
        r.set(
            f"sync:job:{job_id2}",
            '{"jobId":"' + job_id2 + '","status":"queued","puuid":"' + TEST_PUUID + '","region":"vn2","count":5,"queueId":null}',
            ex=60,
        )
        with respx.mock(assert_all_called=False) as router:
            router.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/{TEST_PUUID}/ids").mock(
                return_value=httpx.Response(200, json=[])
            )
            assert enqueue_sync_job(job_id2, app=app) == "thread"
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if '"finished"' in (r.get(f"sync:job:{job_id2}") or ""):
                    break
                time.sleep(0.05)

        db.session.remove()
        db.engine.dispose()


@respx.mock
def test_timeline_lazy_fetch_and_db_hit(app, seeded_db):
    app.config["RIOT_API_KEY"] = "RGAPI-tl-test"
    tl_route = respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_492817260/timeline").mock(
        return_value=httpx.Response(200, json=_fake_riot_timeline())
    )

    try:
        with app.app_context():
            # First call lazy-fetches from Riot API and persists to DB
            tl1 = get_or_fetch_timeline("VN2_492817260")
            assert tl1 is not None
            assert tl_route.call_count == 1
            assert tl1.frames_jsonb[0]["blueGoldDiff"] == 400
            assert tl1.frames_jsonb[0]["participants"]["1"]["cs"] == 92
            assert tl1.frames_jsonb[0]["participants"]["1"]["puuid"] == "puuid-slot-1"
            assert [e["type"] for e in tl1.events_jsonb] == ["ITEM_PURCHASED", "CHAMPION_KILL"]

            serialized = serialize_timeline_for_review(tl1)
            assert serialized is not None
            assert serialized["intervalMs"] == 60000
            assert serialized["frames"][0]["blueGoldDiff"] == 400
            assert "puuid" not in serialized["participantFrames"][0]["participants"]["1"]
            assert len(serialized["keyEvents"]) == 1
            assert len(serialized["itemEvents"]) == 1
            assert len(serialized["killEvents"]) == 1
            assert serialize_timeline_for_review(None) is None

            # Second call reads from DB with 0 Riot requests
            tl2 = get_or_fetch_timeline("VN2_492817260")
            assert tl2 is not None
            assert tl_route.call_count == 1

            # Non-existent Match -> ApiError 404
            with pytest.raises(ApiError) as exc_nf:
                get_or_fetch_timeline("VN2_DOES_NOT_EXIST")
            assert exc_nf.value.status == 404

            # Invalid region override -> ApiError 400
            with pytest.raises(ApiError) as exc_reg:
                get_or_fetch_timeline("VN2_492817261", region="mars")
            assert exc_reg.value.status == 400

            assert db.session.get(MatchTimeline, "VN2_492817260") is not None
    finally:
        app.config["RIOT_API_KEY"] = ""
