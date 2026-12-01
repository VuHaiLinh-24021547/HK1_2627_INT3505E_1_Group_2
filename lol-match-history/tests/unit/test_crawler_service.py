from __future__ import annotations

import httpx
import pytest
import respx

from app.extensions import db
from app.models import Match, MatchParticipant, MatchTimeline
from app.services.crawler_service import crawl_matches
from app.services.riot_client import RiotClient


def _riot_match_payload(match_id: str, duration: int, seed_puuids: list[str]) -> dict:
    roles = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
    participants = []
    for i in range(10):
        team_id = 100 if i < 5 else 200
        participants.append(
            {
                "puuid": seed_puuids[i],
                "riotIdGameName": f"Player{i}",
                "riotIdTagline": "VN2",
                "teamId": team_id,
                "teamPosition": roles[i % 5],
                "championId": 100 + i,
                "win": team_id == 100,
                "kills": 5,
                "deaths": 3,
                "assists": 7,
                "totalMinionsKilled": 180,
                "neutralMinionsKilled": 15,
                "goldEarned": 12000,
                "totalDamageDealtToChampions": 18000,
                "visionScore": 20,
                "item0": 3153,
                "summoner1Id": 4,
                "summoner2Id": 14,
                "perks": {"styles": [{"selections": [{"perk": 8008}]}]},
            }
        )
    return {
        "metadata": {"matchId": match_id},
        "info": {
            "queueId": 420,
            "gameCreation": 1763800000000,
            "gameDuration": duration,
            "gameVersion": "16.23.1.1",
            "teams": [
                {"teamId": 100, "win": True, "objectives": {"champion": {"kills": 25}}, "bans": []},
                {"teamId": 200, "win": False, "objectives": {"champion": {"kills": 15}}, "bans": []},
            ],
            "participants": participants,
        },
    }


def _riot_timeline_payload() -> dict:
    return {
        "info": {
            "frameInterval": 60000,
            "frames": [
                {
                    "timestamp": 0,
                    "participantFrames": {
                        str(pid): {"participantId": pid, "totalGold": 500, "xp": 0, "level": 1, "minionsKilled": 0, "jungleMinionsKilled": 0, "position": {"x": 1000, "y": 1000}}
                        for pid in range(1, 11)
                    },
                    "events": [],
                },
                {
                    "timestamp": 900000,
                    "participantFrames": {
                        str(pid): {"participantId": pid, "totalGold": 5200 if pid <= 5 else 4600, "xp": 6100, "level": 10, "minionsKilled": 120, "jungleMinionsKilled": 10, "position": {"x": 7000, "y": 7000}}
                        for pid in range(1, 11)
                    },
                    "events": [
                        {"timestamp": 600000, "type": "CHAMPION_KILL", "killerId": 3, "victimId": 8, "assistingParticipantIds": [2], "position": {"x": 7400, "y": 7500}}
                    ],
                },
            ],
        }
    }


@respx.mock
def test_crawl_matches_bfs_remake_dedup_and_no_timeline(app):
    # Seed from Challenger league (entry 1 lacks puuid -> falls back to summoner-v4)
    respx.get("https://vn2.api.riotgames.com/lol/league/v4/challengerleagues/by-queue/RANKED_SOLO_5x5").mock(
        return_value=httpx.Response(200, json={"entries": [{"summonerId": "sum-1", "leaguePoints": 1100}]})
    )
    respx.get("https://vn2.api.riotgames.com/lol/summoner/v4/summoners/sum-1").mock(
        return_value=httpx.Response(200, json={"puuid": "seed-puuid-0"})
    )

    p_list_1 = [f"seed-puuid-{i}" for i in range(10)]
    p_list_2 = [f"snowball-puuid-{i}" for i in range(10)]

    # seed-puuid-0 has: existing match, remake (<600s), no-timeline match, and valid VN2_CRAWL_1
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/seed-puuid-0/ids").mock(
        return_value=httpx.Response(200, json=["VN2_ALREADY", "VN2_REMAKE", "VN2_NO_TL", "VN2_CRAWL_1"])
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_REMAKE").mock(
        return_value=httpx.Response(200, json=_riot_match_payload("VN2_REMAKE", 240, p_list_1))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_NO_TL").mock(
        return_value=httpx.Response(200, json=_riot_match_payload("VN2_NO_TL", 1600, p_list_1))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_NO_TL/timeline").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_CRAWL_1").mock(
        return_value=httpx.Response(200, json=_riot_match_payload("VN2_CRAWL_1", 1700, p_list_1))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_CRAWL_1/timeline").mock(
        return_value=httpx.Response(200, json=_riot_timeline_payload())
    )

    # BFS snowball discovers seed-puuid-1 from VN2_CRAWL_1 and crawls VN2_CRAWL_2
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/seed-puuid-1/ids").mock(
        return_value=httpx.Response(200, json=["VN2_CRAWL_1", "VN2_CRAWL_2"])
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_CRAWL_2").mock(
        return_value=httpx.Response(200, json=_riot_match_payload("VN2_CRAWL_2", 1800, p_list_2))
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/VN2_CRAWL_2/timeline").mock(
        return_value=httpx.Response(200, json=_riot_timeline_payload())
    )

    with app.app_context():
        # Pre-seed VN2_ALREADY with timeline to verify dedup
        db.session.add(
            Match(
                match_id="VN2_ALREADY",
                region="vn2",
                queue_id=420,
                game_creation=1763700000000,
                game_duration=1700,
                patch_version="16.23",
                winning_team_id=100,
                teams_jsonb=[],
            )
        )
        db.session.add(MatchTimeline(match_id="VN2_ALREADY", interval_ms=60000, frames_jsonb=[{"minute": 0}], events_jsonb=[]))
        db.session.commit()

        progress_events: list[tuple[int, int, str]] = []
        rc = RiotClient(api_key="RGAPI-crawl-test")
        summary = crawl_matches(
            region="vn2",
            target_matches=2,
            riot_client=rc,
            progress_every=1,
            progress_callback=lambda done, total, mid: progress_events.append((done, total, mid)),
        )
        rc.close()

        assert len(progress_events) == 2
        assert progress_events[-1] == (2, 2, "VN2_CRAWL_2")

        assert summary["crawledNew"] == 2
        assert summary["crawledMatchIds"] == ["VN2_CRAWL_1", "VN2_CRAWL_2"]
        assert summary["skippedExisting"] >= 1
        assert summary["skippedRemake"] == 1
        assert summary["skippedNoTimeline"] == 1
        assert summary["visitedPlayers"] == 2

        assert db.session.get(Match, "VN2_CRAWL_1") is not None
        assert db.session.get(Match, "VN2_CRAWL_2") is not None
        assert db.session.get(Match, "VN2_REMAKE") is None
        assert db.session.query(MatchParticipant).filter_by(match_id="VN2_CRAWL_1").count() == 10
        assert db.session.get(MatchTimeline, "VN2_CRAWL_1") is not None


@respx.mock
def test_crawl_matches_cli_with_seed_riot_id_and_apex_validation(app):
    app.config["RIOT_API_KEY"] = "RGAPI-cli-crawl"
    respx.get("https://asia.api.riotgames.com/riot/account/v1/accounts/by-riot-id/Player1/VN2").mock(
        return_value=httpx.Response(200, json={"puuid": "seed-cli-0"})
    )
    respx.get("https://sea.api.riotgames.com/lol/match/v5/matches/by-puuid/seed-cli-0/ids").mock(
        return_value=httpx.Response(200, json=[])
    )

    try:
        runner = app.test_cli_runner()
        res = runner.invoke(args=["crawl-matches", "--region", "vn2", "--target", "5", "--seed", "Player1#VN2"])
        assert res.exit_code == 0
        assert "Crawled 0 new matches in vn2" in res.output

        rc = RiotClient(api_key="RGAPI-cli-crawl")
        with pytest.raises(ValueError):
            rc.get_apex_league("vn2", tier="iron")
        rc.close()
    finally:
        app.config["RIOT_API_KEY"] = ""
