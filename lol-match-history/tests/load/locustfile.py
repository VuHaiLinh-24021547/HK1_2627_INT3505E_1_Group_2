"""Locust load test for RiftReview API (/api/v1) measuring p50/p95 latency, RPS, and error rate.

Usage:
    # 1. Start Flask server (e.g. devlite with seeded demo data)
    # 2. Run Locust headless:
    #    locust -f tests/load/locustfile.py --host http://127.0.0.1:5000 --headless -u 30 -r 5 -t 30s
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from locust import HttpUser, between, task

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DEFAULT_PUUID = "demo-puuid-player1-vn2-00000000000000000000000000000000000000000001"


def _resolve_client_credentials() -> tuple[str, str]:
    cid = os.getenv("LOAD_CLIENT_ID", "demo-client")
    secret = os.getenv("LOAD_CLIENT_SECRET", "")
    if not secret:
        raw_clients = os.getenv("OAUTH_CLIENTS", "")
        if raw_clients.strip():
            try:
                clients = json.loads(raw_clients)
                secret = str((clients.get(cid) or {}).get("secret", ""))
            except (json.JSONDecodeError, TypeError):
                pass
    return cid, (secret or "demo-secret")


class RiftReviewApiUser(HttpUser):
    wait_time = between(0.1, 0.4)

    def on_start(self) -> None:
        self.puuid = os.getenv("LOAD_PUUID", DEFAULT_PUUID)
        self.region = os.getenv("LOAD_REGION", "vn2")
        self.game_name = os.getenv("LOAD_GAME_NAME", "Player1")
        self.tag_line = os.getenv("LOAD_TAG_LINE", "VN2")
        self.match_id = ""
        self.etag = ""

        bearer = os.getenv("LOAD_BEARER_TOKEN", "").strip()
        if bearer:
            self.headers = {"Authorization": f"Bearer {bearer}"}
        else:
            client_id, client_secret = _resolve_client_credentials()
            resp = self.client.post(
                "/api/v1/oauth/tokens",
                json={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                name="POST /api/v1/oauth/tokens",
            )
            if resp.status_code == 200:
                token = resp.json()["access_token"]
                self.headers = {"Authorization": f"Bearer {token}"}
            else:
                self.headers = {}

        # Discover a valid matchId from seeded data
        m_resp = self.client.get(
            f"/api/v1/players/{self.puuid}/matches?limit=5",
            headers=self.headers,
            name="GET /api/v1/players/:puuid/matches",
        )
        if m_resp.status_code == 200:
            items = m_resp.json().get("data") or []
            if items:
                self.match_id = items[0]["matchId"]

        # Prime static catalog ETag
        s_resp = self.client.get(
            "/api/v1/static-catalogs/latest?lang=vi_VN",
            headers=self.headers,
            name="GET /api/v1/static-catalogs/latest",
        )
        if s_resp.status_code == 200:
            self.etag = s_resp.headers.get("ETag", "")

    @task(4)
    def list_player_matches(self) -> None:
        self.client.get(
            f"/api/v1/players/{self.puuid}/matches?limit=10",
            headers=self.headers,
            name="GET /api/v1/players/:puuid/matches",
        )

    @task(3)
    def lookup_player_profile(self) -> None:
        self.client.get(
            f"/api/v1/regions/{self.region}/players/{self.game_name}/{self.tag_line}",
            headers=self.headers,
            name="GET /api/v1/regions/:region/players/:riotId",
        )

    @task(2)
    def get_match_review(self) -> None:
        if not self.match_id:
            return
        self.client.get(
            f"/api/v1/matches/{self.match_id}/review?focusPuuid={self.puuid}",
            headers=self.headers,
            name="GET /api/v1/matches/:matchId/review",
        )

    @task(2)
    def get_static_catalog_conditional(self) -> None:
        req_headers = dict(self.headers)
        if self.etag:
            req_headers["If-None-Match"] = self.etag
        with self.client.get(
            "/api/v1/static-catalogs/latest?lang=vi_VN",
            headers=req_headers,
            name="GET /api/v1/static-catalogs/latest (304 ETag)",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 304):
                resp.success()
            else:
                resp.failure(f"Unexpected status {resp.status_code}")

    @task(1)
    def health_check(self) -> None:
        self.client.get("/api/v1/health", name="GET /api/v1/health")
