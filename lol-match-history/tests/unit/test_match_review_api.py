"""Unit & integration tests for GET /api/v1/matches/<matchId>/review."""
from __future__ import annotations

import httpx
import respx

from app.cli import DEMO_PUUID, seed_demo_data
from app.extensions import db
from app.ml.model import train_win_probability_model
from app.models import Match, MatchTimeline


def _mock_riot_timeline_payload(match_id: str, puuids: list[str]) -> dict:
    return {
        "metadata": {"matchId": match_id, "participants": puuids},
        "info": {
            "frameInterval": 60000,
            "participants": [{"participantId": i + 1, "puuid": p} for i, p in enumerate(puuids)],
            "frames": [
                {
                    "timestamp": 0,
                    "participantFrames": {
                        str(i + 1): {
                            "participantId": i + 1,
                            "totalGold": 500,
                            "xp": 0,
                            "level": 1,
                            "minionsKilled": 0,
                            "jungleMinionsKilled": 0,
                            "position": {"x": 1000 + i * 200, "y": 1000 + i * 200},
                        }
                        for i in range(10)
                    },
                    "events": [],
                },
                {
                    "timestamp": 600000,
                    "participantFrames": {
                        str(i + 1): {
                            "participantId": i + 1,
                            "totalGold": 3600 if i < 5 else 3100,
                            "xp": 4200 if i < 5 else 3900,
                            "level": 9 if i < 5 else 8,
                            "minionsKilled": 80,
                            "jungleMinionsKilled": 5,
                            "position": {"x": 7000 + i * 100, "y": 7200 + i * 100},
                        }
                        for i in range(10)
                    },
                    "events": [
                        {
                            "timestamp": 310000,
                            "type": "ITEM_PURCHASED",
                            "participantId": 3,
                            "itemId": 3006,
                        },
                        {
                            "timestamp": 590000,
                            "type": "CHAMPION_KILL",
                            "killerId": 3,
                            "victimId": 8,
                            "assistingParticipantIds": [2],
                            "position": {"x": 7400, "y": 7500},
                        },
                    ],
                },
            ],
        },
    }


def test_match_review_full_payload_with_seeded_data_and_focus_puuid(app, client, auth_headers):
    with app.app_context():
        seed_demo_data()
        match = db.session.query(Match).order_by(Match.match_id.asc()).first()
        assert match is not None
        match_id = match.match_id

    resp = client.get(
        f"/api/v1/matches/{match_id}/review?focusPuuid={DEMO_PUUID}",
        headers=auth_headers(["matches:read"]),
    )
    assert resp.status_code == 200
    assert "X-Trace-Id" in resp.headers
    body = resp.get_json()

    assert body["matchId"] == match_id
    assert body["region"] == "vn2"
    assert body["focusPuuid"] == DEMO_PUUID
    assert len(body["teams"]) == 2
    for team in body["teams"]:
        assert {"teamId", "win", "kills", "barons", "dragons", "heralds", "voidGrubs", "towers", "inhibitors", "bans"} <= set(
            team.keys()
        )

    assert len(body["participants"]) == 10
    focus_entries = [p for p in body["participants"] if p["isFocus"]]
    assert len(focus_entries) == 1
    assert focus_entries[0]["puuid"] == DEMO_PUUID
    assert focus_entries[0]["participantId"] is not None
    assert isinstance(focus_entries[0]["itemPurchases"], list)

    tl = body["timeline"]
    assert tl is not None
    assert tl["intervalMs"] == 60000
    assert len(tl["frames"]) > 0
    assert len(tl["participantFrames"]) == len(tl["frames"])
    assert isinstance(tl["keyEvents"], list)
    assert isinstance(tl["itemEvents"], list)
    assert isinstance(tl["killEvents"], list)

    analytics = body["analytics"]
    assert analytics["modelSource"] in {"lightgbm", "heuristic"}
    assert 0.0 <= analytics["initialBlueWinRate"] <= 100.0
    assert len(analytics["laneMatchups"]) == 5
    assert len(analytics["winProbabilityFrames"]) == len(tl["frames"])
    assert len(analytics["playerContributions"]) == 10
    assert any(c["isFocus"] for c in analytics["playerContributions"])


def test_match_review_uses_trained_lightgbm_model(app, client, auth_headers, tmp_path):
    model_file = tmp_path / "win_prob_model.pkl"
    app.config["ML_MODEL_PATH"] = str(model_file)

    with app.app_context():
        seed_demo_data()
        train_win_probability_model(output_path=model_file, min_matches=6)
        match_id = db.session.query(Match.match_id).order_by(Match.match_id.asc()).limit(1).scalar()

    resp = client.get(
        f"/api/v1/matches/{match_id}/review?focusPuuid={DEMO_PUUID}",
        headers=auth_headers(["matches:read"]),
    )
    assert resp.status_code == 200
    analytics = resp.get_json()["analytics"]
    assert analytics["modelSource"] == "lightgbm"
    assert analytics["modelMetrics"] is not None
    assert len(analytics["eventTimeline"]) > 0


@respx.mock
def test_match_review_lazy_fetches_timeline_and_caches_in_db(app, client, auth_headers):
    app.config["RIOT_API_KEY"] = "RGAPI-test-review"
    with app.app_context():
        seed_demo_data()
        match = db.session.query(Match).order_by(Match.match_id.asc()).first()
        assert match is not None
        match_id = match.match_id
        puuids = [p.puuid for p in sorted(match.participants, key=lambda x: (x.team_id, x.puuid))]
        # Delete existing timeline to force lazy-fetch
        existing_tl = db.session.get(MatchTimeline, match_id)
        if existing_tl:
            db.session.delete(existing_tl)
            db.session.commit()

    route = respx.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline").mock(
        return_value=httpx.Response(200, json=_mock_riot_timeline_payload(match_id, puuids))
    )

    r1 = client.get(f"/api/v1/matches/{match_id}/review?region=vn2", headers=auth_headers(["matches:read"]))
    assert r1.status_code == 200
    assert route.call_count == 1
    body1 = r1.get_json()
    assert body1["timeline"] is not None
    assert len(body1["timeline"]["killEvents"]) == 1
    p3 = next(p for p in body1["participants"] if p["participantId"] == 3)
    assert any(item["itemId"] == 3006 for item in p3["itemPurchases"])

    # Second call must read persisted timeline from DB without calling Riot API again
    r2 = client.get(f"/api/v1/matches/{match_id}/review", headers=auth_headers(["matches:read"]))
    assert r2.status_code == 200
    assert route.call_count == 1


@respx.mock
def test_match_review_upstream_riot_error_returns_502(app, client, auth_headers):
    app.config["RIOT_API_KEY"] = "RGAPI-test-review"
    with app.app_context():
        seed_demo_data()
        match = db.session.query(Match).order_by(Match.match_id.asc()).first()
        match_id = match.match_id
        existing_tl = db.session.get(MatchTimeline, match_id)
        if existing_tl:
            db.session.delete(existing_tl)
            db.session.commit()

    respx.get(f"https://sea.api.riotgames.com/lol/match/v5/matches/{match_id}/timeline").mock(
        return_value=httpx.Response(503, json={"status": {"message": "Service unavailable"}})
    )

    resp = client.get(f"/api/v1/matches/{match_id}/review", headers=auth_headers(["matches:read"]))
    assert resp.status_code == 502
    assert resp.headers["Content-Type"].startswith("application/problem+json")
    assert resp.get_json()["code"] == "RIOT_UPSTREAM_ERROR"


def test_match_review_auth_and_validation_errors(app, client, auth_headers):
    # 401 without token
    r_no_auth = client.get("/api/v1/matches/VN2_492817269/review")
    assert r_no_auth.status_code == 401

    # 403 insufficient scope
    r_scope = client.get("/api/v1/matches/VN2_492817269/review", headers=auth_headers(["players:read"]))
    assert r_scope.status_code == 403
    assert r_scope.get_json()["code"] == "INSUFFICIENT_SCOPE"

    headers = auth_headers(["matches:read"])

    # 400 invalid matchId format
    r_bad_id = client.get("/api/v1/matches/invalid-id/review", headers=headers)
    assert r_bad_id.status_code == 400
    assert r_bad_id.get_json()["code"] == "INVALID_MATCH_ID"

    # 400 unsupported query parameter
    r_extra = client.get("/api/v1/matches/VN2_492817269/review?foo=bar", headers=headers)
    assert r_extra.status_code == 400
    assert r_extra.get_json()["code"] == "UNSUPPORTED_QUERY_PARAMETER"

    # 400 duplicate query parameter
    r_dup = client.get("/api/v1/matches/VN2_492817269/review?region=vn2&region=kr", headers=headers)
    assert r_dup.status_code == 400
    assert r_dup.get_json()["code"] == "DUPLICATE_QUERY_PARAMETER"

    # 400 invalid region
    r_reg = client.get("/api/v1/matches/VN2_492817269/review?region=mars", headers=headers)
    assert r_reg.status_code == 400
    assert r_reg.get_json()["code"] == "INVALID_REGION"

    # 400 invalid focusPuuid (exceeds 78 chars)
    r_focus = client.get(f"/api/v1/matches/VN2_492817269/review?focusPuuid={'x' * 90}", headers=headers)
    assert r_focus.status_code == 400
    assert r_focus.get_json()["code"] == "INVALID_QUERY_PARAMETER"

    # 404 match not found
    r_404 = client.get("/api/v1/matches/VN2_999999999/review", headers=headers)
    assert r_404.status_code == 404
    assert r_404.get_json()["code"] == "MATCH_NOT_FOUND"


def test_match_review_handles_missing_timeline_and_empty_teams_jsonb(app, client, auth_headers):
    app.config["RIOT_API_KEY"] = ""
    with app.app_context():
        seed_demo_data()
        match = db.session.query(Match).order_by(Match.match_id.asc()).first()
        assert match is not None
        match_id = match.match_id
        match.teams_jsonb = []
        existing_tl = db.session.get(MatchTimeline, match_id)
        if existing_tl:
            db.session.delete(existing_tl)
        db.session.commit()

    resp = client.get(
        f"/api/v1/matches/{match_id}/review",
        headers=auth_headers(["matches:read"]),
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["timeline"] is None
    assert len(body["teams"]) == 2
    assert {t["teamId"] for t in body["teams"]} == {100, 200}
    assert sum(t["kills"] for t in body["teams"]) == sum(p["kills"] for p in body["participants"])
    assert body["analytics"] is not None
    assert all(p["itemPurchases"] == [] for p in body["participants"])
