from __future__ import annotations

import pytest

from app import create_app
from app.api.auth import issue_access_token
from app.config import DEFAULT_SCOPES
from app.extensions import db
from app.models import Match, MatchParticipant, Player

TEST_PUUID = "test-puuid-player1-vn2-00000000000000000000000000000000000000000001"


@pytest.fixture
def app():
    application = create_app("test")
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(app):
    def _make(scopes: list[str] | None = None, sub: str = "demo-client") -> dict[str, str]:
        with app.app_context():
            token, _ = issue_access_token(sub, scopes if scopes is not None else DEFAULT_SCOPES)
        return {"Authorization": f"Bearer {token}"}

    return _make


@pytest.fixture
def seeded_db(app):
    """Insert a real Player and 10 Matches + MatchParticipants into the test database."""
    with app.app_context():
        player = Player(
            puuid=TEST_PUUID,
            region="vn2",
            game_name="Player1",
            tag_line="VN2",
            profile_icon_id=588,
            summoner_level=240,
            solo_tier="EMERALD",
            solo_rank="II",
            solo_lp=64,
            solo_wins=42,
            solo_losses=38,
        )
        db.session.add(player)

        base_ts = 1763700000000
        champs = [157, 266, 64, 222, 412]
        for i in range(10):
            match_id = f"VN2_492817{260 + i}"
            game_creation = base_ts + i * 3_600_000
            duration = 1620 + i * 95
            win = i % 2 == 0
            champ_id = champs[i % len(champs)]
            kills = 8 + (i % 5)
            deaths = 2 + (i % 3)
            assists = 6 + (i % 4)
            cs_total = 210 + i * 8

            match = Match(
                match_id=match_id,
                region="vn2",
                queue_id=420 if i < 8 else 440,
                game_creation=game_creation,
                game_duration=duration,
                patch_version="16.23",
                winning_team_id=100 if win else 200,
                teams_jsonb=[
                    {"teamId": 100, "win": win},
                    {"teamId": 200, "win": not win},
                ],
            )
            db.session.add(match)
            db.session.add(
                MatchParticipant(
                    match_id=match_id,
                    puuid=TEST_PUUID,
                    riot_id_name="Player1",
                    riot_id_tagline="VN2",
                    team_id=100,
                    team_position="MIDDLE",
                    champion_id=champ_id,
                    win=win,
                    kills=kills,
                    deaths=deaths,
                    assists=assists,
                    cs_total=cs_total,
                    gold_earned=12400 + i * 320,
                    damage_to_champs=24500 + i * 900,
                    vision_score=24 + i,
                    items_jsonb=[3153, 3031, 6673, 3006, 3026, 0, 3363],
                    runes_jsonb={"keystoneId": 8008},
                    spells_jsonb=[4, 14],
                    game_creation=game_creation,
                )
            )
            db.session.add(
                MatchParticipant(
                    match_id=match_id,
                    puuid=f"enemy-puuid-{i}",
                    riot_id_name="EnemyMid",
                    riot_id_tagline="VN2",
                    team_id=200,
                    team_position="MIDDLE",
                    champion_id=103,
                    win=not win,
                    kills=4,
                    deaths=6,
                    assists=5,
                    cs_total=190,
                    gold_earned=10800,
                    damage_to_champs=19000,
                    vision_score=18,
                    items_jsonb=[6655, 3020, 3089, 0, 0, 0, 3340],
                    runes_jsonb={"styles": [{"selections": [{"perk": 8112}]}]},
                    spells_jsonb=[4, 14],
                    game_creation=game_creation,
                )
            )
        db.session.commit()
    return TEST_PUUID
