from __future__ import annotations

import httpx
import respx

from app.cli import seed_demo_data
from app.extensions import db, get_redis
from app.models import StaticAsset
from app.services.ddragon_service import DDRAGON_CATALOG_PREFIX


def _mock_ddragon_routes(patch: str = "16.23.1", lang: str = "vi_VN") -> None:
    respx.get("https://ddragon.leagueoflegends.com/api/versions.json").mock(
        return_value=httpx.Response(200, json=[patch, "16.22.1"])
    )
    respx.get(f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/{lang}/champion.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "Yasuo": {
                        "id": "Yasuo",
                        "key": "157",
                        "name": "Yasuo",
                        "title": "Kẻ Bất Dung Thứ",
                        "image": {"full": "Yasuo.png"},
                    },
                    "Ahri": {
                        "id": "Ahri",
                        "key": "103",
                        "name": "Ahri",
                        "title": "Hồ Ly Chín Đuôi",
                        "image": {"full": "Ahri.png"},
                    },
                }
            },
        )
    )
    respx.get(f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/{lang}/item.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "3153": {
                        "name": "Gươm Của Vua Vô Danh",
                        "gold": {"total": 3200},
                        "image": {"full": "3153.png"},
                    }
                }
            },
        )
    )
    respx.get(f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/{lang}/runesReforged.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 8000,
                    "name": "Chuẩn Xác",
                    "icon": "perk-images/Styles/7201_Precision.png",
                    "slots": [
                        {
                            "runes": [
                                {
                                    "id": 8008,
                                    "name": "Nhịp Độ Chết Người",
                                    "icon": "perk-images/Styles/Precision/LethalTempo/LethalTempoTemp.png",
                                }
                            ]
                        },
                        {
                            "runes": [
                                {
                                    "id": 9111,
                                    "name": "Đắc Thắng",
                                    "icon": "perk-images/Styles/Precision/Triumph.png",
                                }
                            ]
                        },
                    ],
                }
            ],
        )
    )
    respx.get(f"https://ddragon.leagueoflegends.com/cdn/{patch}/data/{lang}/summoner.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "SummonerFlash": {
                        "id": "SummonerFlash",
                        "key": "4",
                        "name": "Tốc Biến",
                        "image": {"full": "SummonerFlash.png"},
                    }
                }
            },
        )
    )


@respx.mock
def test_ddragon_fetch_cache_etag_304_and_pagination(app, client, auth_headers):
    _mock_ddragon_routes("16.23.1", "vi_VN")
    headers = auth_headers(["static:read"])

    # 1. Fetch latest -> resolves 16.23.1, persists StaticAsset, returns ETag & Cache-Control
    r1 = client.get("/api/v1/static-catalogs/latest?lang=vi_VN", headers=headers)
    assert r1.status_code == 200
    assert "max-age=86400" in r1.headers["Cache-Control"]
    assert "Authorization" in r1.headers["Vary"]
    etag = r1.headers["ETag"]
    assert etag
    body = r1.get_json()
    assert body["patch"] == "16.23.1"
    assert body["champions"]["157"]["alias"] == "Yasuo"
    assert body["runes"]["8008"]["type"] == "keystone"
    assert body["runes"]["9111"]["type"] == "rune"
    assert body["spells"]["4"]["alias"] == "SummonerFlash"
    assert body["pagination"] == {"limit": None, "nextCursor": None, "hasMore": False}

    with app.app_context():
        assert db.session.get(StaticAsset, ("16.23.1", "vi_VN")) is not None
        assert get_redis().get(f"{DDRAGON_CATALOG_PREFIX}16.23.1:vi_VN") is not None

    # 2. If-None-Match -> 304 Not Modified
    r_304 = client.get(
        "/api/v1/static-catalogs/16.23?lang=vi_VN",
        headers={**headers, "If-None-Match": etag},
    )
    assert r_304.status_code == 304
    assert r_304.headers["ETag"] == etag

    # 3. Category filter + cursor pagination
    r_p1 = client.get("/api/v1/static-catalogs/16.23.1?category=champions&limit=1", headers=headers)
    assert r_p1.status_code == 200
    p1 = r_p1.get_json()
    assert len(p1["champions"]) == 1
    assert p1["items"] == {}
    assert p1["pagination"]["hasMore"] is True
    cursor = p1["pagination"]["nextCursor"]

    r_p2 = client.get(f"/api/v1/static-catalogs/16.23.1?category=champions&limit=1&cursor={cursor}", headers=headers)
    assert r_p2.status_code == 200
    p2 = r_p2.get_json()
    assert len(p2["champions"]) == 1
    assert p2["pagination"]["hasMore"] is False
    assert set(p1["champions"]).isdisjoint(set(p2["champions"]))

    # 4. List /api/v1/static-catalogs with pagination
    r_list = client.get("/api/v1/static-catalogs?limit=10&sort=-syncedAt", headers=headers)
    assert r_list.status_code == 200
    list_body = r_list.get_json()
    assert len(list_body["data"]) == 1
    assert list_body["data"][0]["counts"]["champions"] == 2

    # 5. Validation & scope checks
    assert client.get("/api/v1/static-catalogs/bad_patch", headers=headers).status_code == 400
    assert client.get("/api/v1/static-catalogs/latest?unknown=1", headers=headers).status_code == 400
    assert client.get("/api/v1/static-catalogs/latest", headers=auth_headers(["matches:read"])).status_code == 403


@respx.mock
def test_ddragon_offline_fallback_and_list_cursor(app, client, auth_headers):
    with app.app_context():
        seed_demo_data()

    # Simulate CDN unreachable: `latest` falls back cleanly to seeded DB StaticAsset
    respx.get("https://ddragon.leagueoflegends.com/api/versions.json").mock(
        side_effect=httpx.ConnectError("offline")
    )
    headers = auth_headers(["static:read"])
    r_off = client.get("/api/v1/static-catalogs/latest?lang=vi_VN", headers=headers)
    assert r_off.status_code == 200
    assert r_off.get_json()["patch"] == "16.23.1"

    # List pagination across the 2 seeded languages (vi_VN & en_US)
    r1 = client.get("/api/v1/static-catalogs?limit=1&sort=syncedAt", headers=headers)
    assert r1.status_code == 200
    b1 = r1.get_json()
    assert b1["pagination"]["hasMore"] is True
    r2 = client.get(
        f"/api/v1/static-catalogs?limit=1&sort=syncedAt&cursor={b1['pagination']['nextCursor']}",
        headers=headers,
    )
    assert r2.status_code == 200
    b2 = r2.get_json()
    assert len(b2["data"]) == 1
    assert b1["data"][0]["lang"] != b2["data"][0]["lang"]


@respx.mock
def test_ddragon_patch_resolution_404_and_502_errors(app, client, auth_headers):
    headers = auth_headers(["static:read"])

    # 2-part patch not in Data Dragon versions -> 404 PATCH_NOT_FOUND
    respx.get("https://ddragon.leagueoflegends.com/api/versions.json").mock(
        return_value=httpx.Response(200, json=["16.23.1", "16.22.1"])
    )
    r_404 = client.get("/api/v1/static-catalogs/99.99?lang=vi_VN", headers=headers)
    assert r_404.status_code == 404
    assert r_404.get_json()["code"] == "PATCH_NOT_FOUND"

    # Concrete 3-part patch missing on CDN -> 404 PATCH_NOT_FOUND
    respx.get("https://ddragon.leagueoflegends.com/cdn/99.99.1/data/vi_VN/champion.json").mock(
        return_value=httpx.Response(404)
    )
    r_404_cdn = client.get("/api/v1/static-catalogs/99.99.1?lang=vi_VN", headers=headers)
    assert r_404_cdn.status_code == 404
    assert r_404_cdn.get_json()["code"] == "PATCH_NOT_FOUND"

    # CDN 503 failure -> 502 DDRAGON_UPSTREAM_ERROR
    respx.get("https://ddragon.leagueoflegends.com/cdn/16.22.1/data/vi_VN/champion.json").mock(
        return_value=httpx.Response(503)
    )
    r_502 = client.get("/api/v1/static-catalogs/16.22?lang=vi_VN", headers=headers)
    assert r_502.status_code == 502
    assert r_502.get_json()["code"] == "DDRAGON_UPSTREAM_ERROR"
