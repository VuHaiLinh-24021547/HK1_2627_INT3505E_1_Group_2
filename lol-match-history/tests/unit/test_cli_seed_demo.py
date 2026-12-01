from __future__ import annotations

from app.cli import DEMO_PUUID, seed_demo_data
from app.extensions import db
from app.models import Match, MatchParticipant, MatchTimeline, Player, StaticAsset


def test_seed_demo_data_idempotent_and_cli_command(app):
    with app.app_context():
        counts1 = seed_demo_data()
        assert counts1 == {
            "players": 1,
            "matches": 10,
            "participants": 100,
            "timelines": 10,
            "staticAssets": 2,
        }

        # Running a second time must be idempotent
        counts2 = seed_demo_data()
        assert counts2 == counts1

        assert db.session.query(Player).count() == 1
        assert db.session.query(Match).count() == 10
        assert db.session.query(MatchParticipant).count() == 100
        assert db.session.query(MatchTimeline).count() == 10
        assert db.session.query(StaticAsset).count() == 2

        player = db.session.get(Player, DEMO_PUUID)
        assert player is not None
        assert player.game_name == "Player1"
        assert player.tag_line == "VN2"

        tl = db.session.get(MatchTimeline, "VN2_492817260")
        assert tl is not None
        assert tl.interval_ms == 60000
        assert len(tl.frames_jsonb) >= 28
        assert tl.frames_jsonb[0]["minute"] == 0
        assert tl.frames_jsonb[1]["minute"] == 1
        assert "participants" in tl.frames_jsonb[0]
        assert len(tl.events_jsonb) > 0

    runner = app.test_cli_runner()
    res = runner.invoke(args=["seed-demo"])
    assert res.exit_code == 0
    assert "Seeded demo data" in res.output
    assert DEMO_PUUID in res.output
