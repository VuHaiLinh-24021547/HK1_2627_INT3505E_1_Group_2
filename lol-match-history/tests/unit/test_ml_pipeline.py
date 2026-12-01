from __future__ import annotations

import pytest

from app.cli import DEMO_PUUID, seed_demo_data
from app.extensions import db
from app.ml.features import extract_match_frames_dataset
from app.ml.model import analyze_match_review, train_win_probability_model
from app.ml.stats_store import MatchupStatsStore, duration_to_phase, minute_to_phase
from app.models import Match, MatchParticipant, MatchTimeline


def test_matchup_stats_store_leave_one_match_out_prevents_leakage():
    store = MatchupStatsStore(prior_weight=6.0)
    parts_1 = [
        {"teamId": 100, "teamPosition": "TOP", "championId": 266, "win": True},
        {"teamId": 100, "teamPosition": "MIDDLE", "championId": 157, "win": True},
        {"teamId": 200, "teamPosition": "TOP", "championId": 122, "win": False},
        {"teamId": 200, "teamPosition": "MIDDLE", "championId": 103, "win": False},
    ]
    store.add_match(parts_1, duration_sec=2100)  # late phase

    # Without Leave-One-Match-Out, the single win raises initial WR above 0.5
    wr_leaky, games_leaky = store.compute_initial_win_rate(parts_1, exclude_blue_win=None)
    assert games_leaky[0]["games"] == 1
    assert wr_leaky > 0.5

    # With Leave-One-Match-Out, subtracting this match's own outcome yields exact 0.5 prior!
    wr_clean, games_clean = store.compute_initial_win_rate(parts_1, exclude_blue_win=True)
    assert games_clean[0]["games"] == 0
    assert wr_clean == pytest.approx(0.5, abs=1e-9)

    # Scaling features with Leave-One-Match-Out on the sole late-phase match must also revert to 0.0
    t_diff, s_diff = store.compute_scaling_features(parts_1, minute=35, exclude_blue_win=True, exclude_phase="late")
    assert t_diff == pytest.approx(0.0, abs=1e-9)
    assert s_diff == pytest.approx(0.0, abs=1e-9)

    # Serialization round-trip
    reloaded = MatchupStatsStore.from_dict(store.to_dict())
    assert reloaded.compute_initial_win_rate(parts_1, exclude_blue_win=True)[0] == pytest.approx(0.5, abs=1e-9)
    assert duration_to_phase(1200) == "early"
    assert duration_to_phase(1700) == "mid"
    assert duration_to_phase(2100) == "late"
    assert minute_to_phase(10) == "early"
    assert minute_to_phase(28) == "mid"
    assert minute_to_phase(36) == "late"


def test_feature_extraction_lightgbm_training_and_review_inference(app, tmp_path):
    model_file = tmp_path / "win_prob_model.pkl"
    app.config["ML_MODEL_PATH"] = str(model_file)

    with app.app_context():
        seed_demo_data()

        # Verify heuristic fallback before training
        m0 = db.session.get(Match, "VN2_492817260")
        # Query participants sorted by (team_id, puuid) just like SQL to test canonical role pid mapping
        p0 = (
            db.session.query(MatchParticipant)
            .filter_by(match_id="VN2_492817260")
            .order_by(MatchParticipant.team_id.asc(), MatchParticipant.puuid.asc())
            .all()
        )
        t0 = db.session.get(MatchTimeline, "VN2_492817260")

        heur = analyze_match_review(m0, p0, t0, focus_puuid=DEMO_PUUID, model_path=model_file)
        assert heur["modelSource"] == "heuristic"
        assert len(heur["playerContributions"]) == 10
        assert len(heur["winProbabilityFrames"]) == len(t0.frames_jsonb)
        assert len(heur["eventTimeline"]) >= 1
        assert len(heur["highlights"]) >= 1

        # Regression check #1: pid=3 (Blue MIDDLE Player1 Yasuo=157) kills pid=8 (Red MIDDLE Ahri=103) assisted by pid=2 (LeeSin=64)
        kill_ev = next(e for e in heur["eventTimeline"] if e["kind"] == "CHAMPION_KILL")
        assert kill_ev["killerChampionId"] == 157
        assert kill_ev["victimChampionId"] == 103
        assert kill_ev["assistChampionIds"] == [64]

        # Verify feature extraction
        store = MatchupStatsStore()
        store.add_match(p0, m0.game_duration)
        rows = extract_match_frames_dataset(m0, p0, t0, store, leave_one_out=True)
        assert len(rows) == len(t0.frames_jsonb)
        assert rows[0]["features"].shape == (18,)

        # Train LightGBM on the 10 seeded matches (8 train, 2 val)
        metrics = train_win_probability_model(output_path=model_file, min_matches=6)
        assert model_file.is_file()
        assert metrics["trainMatches"] == 8
        assert metrics["valMatches"] == 2
        assert metrics["logLoss"] >= 0.0
        assert metrics["auc"] is None or (0.0 <= metrics["auc"] <= 1.0)

        # Inference using the trained LightGBM bundle
        lgbm_out = analyze_match_review(m0, p0, t0, focus_puuid=DEMO_PUUID, model_path=model_file)
        assert lgbm_out["modelSource"] == "lightgbm"
        assert lgbm_out["modelMetrics"] is not None
        assert 0.0 <= lgbm_out["initialBlueWinRate"] <= 100.0
        assert len(lgbm_out["laneMatchups"]) == 5
        assert len(lgbm_out["winProbabilityFrames"]) == len(t0.frames_jsonb)
        assert len(lgbm_out["eventTimeline"]) == 3  # ITEM_PURCHASED excluded from highlight timeline
        assert len(lgbm_out["highlights"]) == 3
        assert len(lgbm_out["playerContributions"]) == 10

        focus_contrib = next(c for c in lgbm_out["playerContributions"] if c["isFocus"])
        assert focus_contrib["puuid"] == DEMO_PUUID
        assert focus_contrib["totalImpact"] == pytest.approx(
            focus_contrib["combatImpact"] + focus_contrib["objectiveImpact"] + focus_contrib["laningImpact"],
            abs=0.05,
        )

    # Verify CLI `flask train-win-model`
    runner = app.test_cli_runner()
    cli_out = tmp_path / "cli_model.pkl"
    res = runner.invoke(args=["train-win-model", "--output", str(cli_out), "--min-matches", "6"])
    assert res.exit_code == 0
    assert cli_out.is_file()
    assert "Trained LightGBM win model" in res.output


def test_instantaneous_wpa_delta_unaffected_by_passive_gold_drift(app, tmp_path):
    """Regression check #2: Red taking Dragon after 10m of Blue passive farming must decrease Blue win prob."""
    missing_model = tmp_path / "no_model.pkl"
    with app.app_context():
        seed_demo_data()
        m0 = db.session.get(Match, "VN2_492817260")
        p0 = db.session.query(MatchParticipant).filter_by(match_id="VN2_492817260").all()
        custom_tl = MatchTimeline(
            match_id="VN2_492817260",
            interval_ms=60000,
            frames_jsonb=[
                {"minute": 0, "timestampMs": 0, "blueGoldDiff": 0, "blueXpDiff": 0, "participants": {}},
                {"minute": 3, "timestampMs": 180000, "blueGoldDiff": 300, "blueXpDiff": 100, "participants": {}},
                {"minute": 14, "timestampMs": 840000, "blueGoldDiff": 4200, "blueXpDiff": 2500, "participants": {}},
                {"minute": 15, "timestampMs": 900000, "blueGoldDiff": 4000, "blueXpDiff": 2400, "participants": {}},
            ],
            events_jsonb=[
                {"timestampMs": 180000, "type": "CHAMPION_KILL", "killerId": 3, "victimId": 8, "assistingParticipantIds": []},
                {"timestampMs": 840000, "type": "ELITE_MONSTER_KILL", "monsterType": "DRAGON", "killerTeamId": 200, "killerId": 7},
            ],
        )
        out = analyze_match_review(m0, p0, custom_tl, focus_puuid=DEMO_PUUID, model_path=missing_model)
        dragon_ev = out["eventTimeline"][1]
        assert dragon_ev["kind"] == "ELITE_MONSTER_KILL"
        assert dragon_ev["probDelta"] < 0.0  # Blue focus team lost win probability when Red took Dragon

        red_jg = next(c for c in out["playerContributions"] if c["teamId"] == 200 and c["teamPosition"] == "JUNGLE")
        assert red_jg["objectiveImpact"] > 0.0
