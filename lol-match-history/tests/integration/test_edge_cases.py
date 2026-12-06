"""Integration tests for boundary and malformed input edge cases across API endpoints."""
from __future__ import annotations

import pytest


class TestRiotIdEdgeCases:
    def test_game_name_exceeds_16_chars_returns_400(self, client, auth_headers):
        long_name = "A" * 17
        resp = client.get(
            f"/api/v1/regions/vn2/players/{long_name}/VN2",
            headers=auth_headers(["players:read"]),
        )
        assert resp.status_code == 400
        assert resp.headers["Content-Type"].startswith("application/problem+json")
        assert resp.get_json()["code"] == "INVALID_RIOT_ID"

    def test_tag_line_exceeds_4_chars_returns_400(self, client, auth_headers):
        long_tag = "T" * 5
        resp = client.get(
            f"/api/v1/regions/vn2/players/Player1/{long_tag}",
            headers=auth_headers(["players:read"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_RIOT_ID"

    def test_riot_id_exact_max_length_passes_validation(self, client, auth_headers):
        max_name = "A" * 16
        max_tag = "T" * 4
        resp = client.get(
            f"/api/v1/regions/vn2/players/{max_name}/{max_tag}",
            headers=auth_headers(["players:read"]),
        )
        # Passes validation and reaches lookup -> 404 in offline mode (no Riot key)
        assert resp.status_code == 404
        assert resp.get_json()["code"] == "PLAYER_NOT_FOUND"

    @pytest.mark.parametrize(
        "path",
        [
            "/api/v1/regions/vn2/players/%20%20%20/VN2",
            "/api/v1/regions/vn2/players/Player1/%20%20",
            "/api/v1/regions/vn2/players/Player1%0A/VN2",
            "/api/v1/regions/vn2/players/Player1/VN2%00",
        ],
    )
    def test_whitespace_or_control_chars_in_riot_id_returns_400(self, client, auth_headers, path):
        resp = client.get(path, headers=auth_headers(["players:read"]))
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_RIOT_ID"

    def test_oversized_region_returns_400(self, client, auth_headers):
        long_region = "v" * 50
        resp = client.get(
            f"/api/v1/regions/{long_region}/players/Player1/VN2",
            headers=auth_headers(["players:read"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_REGION"


class TestMatchIdEdgeCases:
    @pytest.mark.parametrize(
        "bad_match_id",
        [
            f"VN2_{'9' * 21}",  # exceeds 20 digits
            f"VN2_{'9' * 120}",  # massively oversized match ID
            "TOOLONG_123456",  # prefix > 5 chars
            "V_123456",  # prefix < 2 chars
            "VN2_123456%0A",  # trailing newline bypass attempt
            "VN2_",  # missing numeric id
            "VN2_abc123",  # non-numeric suffix
        ],
    )
    def test_oversized_or_malformed_match_id_returns_400(self, client, auth_headers, bad_match_id):
        resp = client.get(
            f"/api/v1/matches/{bad_match_id}/review",
            headers=auth_headers(["matches:read"]),
        )
        assert resp.status_code == 400
        assert resp.headers["Content-Type"].startswith("application/problem+json")
        assert resp.get_json()["code"] == "INVALID_MATCH_ID"

    def test_match_id_exact_max_boundary_passes_format_check(self, client, auth_headers):
        max_match_id = f"EUW1_{'9' * 20}"
        resp = client.get(
            f"/api/v1/matches/{max_match_id}/review",
            headers=auth_headers(["matches:read"]),
        )
        assert resp.status_code == 404
        assert resp.get_json()["code"] == "MATCH_NOT_FOUND"

    @pytest.mark.parametrize(
        "bad_focus",
        [
            "x" * 79,  # > 78 chars
            "bad%20puuid",  # contains space
            "puuid%0A",  # trailing newline
        ],
    )
    def test_invalid_focus_puuid_returns_400(self, client, auth_headers, bad_focus):
        resp = client.get(
            f"/api/v1/matches/VN2_492817269/review?focusPuuid={bad_focus}",
            headers=auth_headers(["matches:read"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_QUERY_PARAMETER"


class TestPuuidJobAndNumericBoundsEdgeCases:
    @pytest.mark.parametrize("bad_puuid", ["p" * 79, "p" * 200, "bad%20puuid", "puuid!@$"])
    def test_invalid_or_oversized_puuid_rejected_on_matches_and_sync(self, client, auth_headers, bad_puuid):
        r_matches = client.get(
            f"/api/v1/players/{bad_puuid}/matches",
            headers=auth_headers(["matches:read"]),
        )
        assert r_matches.status_code == 400
        assert r_matches.get_json()["code"] == "INVALID_PUUID"

        r_sync = client.post(
            f"/api/v1/players/{bad_puuid}/sync-jobs",
            json={"count": 5},
            headers=auth_headers(["players:sync"]),
        )
        assert r_sync.status_code == 400
        assert r_sync.get_json()["code"] == "INVALID_PUUID"

    @pytest.mark.parametrize("bad_job_id", ["j" * 65, "bad%20job", "job$123"])
    def test_invalid_or_oversized_job_id_returns_400(self, client, auth_headers, bad_job_id):
        resp = client.get(
            f"/api/v1/sync-jobs/{bad_job_id}",
            headers=auth_headers(["players:sync"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_JOB_ID"

    @pytest.mark.parametrize(
        "query",
        [
            "limit=0",
            "limit=51",
            "limit=-1",
            "limit=abc",
            "queueId=-1",
            "queueId=999999999999",  # exceeds int32 max
            "championId=0",
            "championId=999999999999",  # exceeds int32 max
            f"cursor={'c' * 513}",  # exceeds max_length=512
        ],
    )
    def test_match_list_query_bounds_return_400(self, client, seeded_db, auth_headers, query):
        resp = client.get(
            f"/api/v1/players/{seeded_db}/matches?{query}",
            headers=auth_headers(["matches:read"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_QUERY_PARAMETER"

    @pytest.mark.parametrize(
        "payload",
        [
            {"count": 0},
            {"count": 101},
            {"count": "20"},  # strict int rejects string
            {"queueId": -1},
            {"queueId": 999999999999},  # exceeds int32 max
        ],
    )
    def test_sync_job_payload_bounds_return_422(self, client, seeded_db, auth_headers, payload):
        resp = client.post(
            f"/api/v1/players/{seeded_db}/sync-jobs",
            json=payload,
            headers=auth_headers(["players:sync"]),
        )
        assert resp.status_code == 422
        assert resp.get_json()["code"] == "VALIDATION_FAILED"

    @pytest.mark.parametrize(
        "bad_patch",
        [
            "99999999999999999.1.1",  # oversized patch version
            "16.23.1.4",  # too many segments
            "16.23.1%0A",  # trailing newline
            "latest-invalid",
        ],
    )
    def test_oversized_or_malformed_patch_returns_400(self, client, auth_headers, bad_patch):
        resp = client.get(
            f"/api/v1/static-catalogs/{bad_patch}",
            headers=auth_headers(["static:read"]),
        )
        assert resp.status_code == 400
        assert resp.get_json()["code"] == "INVALID_PATCH"
