"""Locust load test for RiftReview API (/api/v1) in `dev` mode (PostgreSQL + Redis).

Default target Riot ID: IsThisWinnable#727 (region: vn2).

Usage:
    # 1. Start PostgreSQL & Redis (docker start rift-pg rift-redis)
    # 2. Start Flask in dev mode (with rate limiting disabled for benchmarking):
    #    ENABLE_DEV_OAUTH=true RATE_LIMIT_ENABLED=false \
    #      .venv/bin/flask --app "app:create_app('dev')" run --host 0.0.0.0 --port 5000 --no-reload
    # 3. Run Locust headless:
    #    .venv/bin/locust -f tests/load/locustfile.py --host http://127.0.0.1:5000 --headless -u 30 -r 5 -t 30s
"""
from __future__ import annotations

import json
import os
import random
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from locust import HttpUser, between, task

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DEFAULT_REGION = "vn2"
DEFAULT_GAME_NAME = "IsThisWinnable"
DEFAULT_TAG_LINE = "727"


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
        self.region = os.getenv("LOAD_REGION", DEFAULT_REGION)
        self.game_name = os.getenv("LOAD_GAME_NAME", DEFAULT_GAME_NAME)
        self.tag_line = os.getenv("LOAD_TAG_LINE", DEFAULT_TAG_LINE)
        self.puuid = os.getenv("LOAD_PUUID", "").strip()
        self.match_ids: list[str] = []
        self.next_cursor: str | None = None
        self.etag = ""

        # 1. Obtain Bearer JWT (RS256) via OAuth 2.0 client_credentials or pre-supplied token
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

        # 2. Resolve real PUUID for IsThisWinnable#727 from PostgreSQL / Redis / Riot API
        if not self.puuid:
            enc_name = quote(self.game_name, safe="")
            enc_tag = quote(self.tag_line, safe="")
            p_resp = self.client.get(
                f"/api/v1/regions/{self.region}/players/{enc_name}/{enc_tag}",
                headers=self.headers,
                name="GET /api/v1/regions/:region/players/:riotId",
            )
            if p_resp.status_code == 200:
                self.puuid = str(p_resp.json().get("puuid") or "")

        # 3. Discover real matchIds & cursor from PostgreSQL match history
        if self.puuid:
            m_resp = self.client.get(
                f"/api/v1/players/{self.puuid}/matches?limit=5",
                headers=self.headers,
                name="GET /api/v1/players/:puuid/matches",
            )
            if m_resp.status_code == 200:
                body = m_resp.json()
                self.match_ids = [item["matchId"] for item in (body.get("data") or []) if item.get("matchId")]
                self.next_cursor = (body.get("pagination") or {}).get("nextCursor")

        # 4. Prime static catalog ETag
        s_resp = self.client.get(
            "/api/v1/static-catalogs/latest?lang=vi_VN",
            headers=self.headers,
            name="GET /api/v1/static-catalogs/latest",
        )
        if s_resp.status_code == 200:
            self.etag = s_resp.headers.get("ETag", "")

    @task(4)
    def list_player_matches(self) -> None:
        if not self.puuid:
            return
        if self.next_cursor and random.random() < 0.35:
            self.client.get(
                f"/api/v1/players/{self.puuid}/matches?limit=10&cursor={quote(self.next_cursor, safe='')}",
                headers=self.headers,
                name="GET /api/v1/players/:puuid/matches (cursor)",
            )
        else:
            self.client.get(
                f"/api/v1/players/{self.puuid}/matches?limit=10",
                headers=self.headers,
                name="GET /api/v1/players/:puuid/matches",
            )

    @task(3)
    def lookup_player_profile(self) -> None:
        enc_name = quote(self.game_name, safe="")
        enc_tag = quote(self.tag_line, safe="")
        self.client.get(
            f"/api/v1/regions/{self.region}/players/{enc_name}/{enc_tag}",
            headers=self.headers,
            name="GET /api/v1/regions/:region/players/:riotId",
        )

    @task(2)
    def get_match_review(self) -> None:
        if not self.puuid or not self.match_ids:
            return
        match_id = random.choice(self.match_ids)
        self.client.get(
            f"/api/v1/matches/{match_id}/review?focusPuuid={self.puuid}",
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
