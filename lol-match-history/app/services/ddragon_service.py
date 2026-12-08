"""Data Dragon static catalog fetch, normalization, DB persistence, Redis caching, and ETag service."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

import httpx
from flask import current_app
from sqlalchemy import select

from ..exceptions import ApiError
from ..extensions import db, get_redis
from ..models import StaticAsset

_PATCH_RE = re.compile(r"^\d{1,4}\.\d{1,4}(?:\.\d{1,4})?\Z")
_LANG_RE = re.compile(r"^[a-z]{2}_[A-Z]{2}\Z")

DDRAGON_LATEST_KEY = "ddragon:latest_patch"
DDRAGON_VERSIONS_KEY = "ddragon:versions"
DDRAGON_CATALOG_PREFIX = "ddragon:catalog:"


def _base_url() -> str:
    return str(current_app.config.get("DDRAGON_BASE_URL", "https://ddragon.leagueoflegends.com")).rstrip("/")


def normalize_champions(raw_data: dict[str, Any], patch: str, base_url: str | None = None) -> dict[str, dict[str, Any]]:
    base = (base_url or _base_url()).rstrip("/")
    data = raw_data.get("data") or {}
    out: dict[str, dict[str, Any]] = {}
    for alias, entry in data.items():
        if not isinstance(entry, dict) or entry.get("key") is None:
            continue
        cid = int(entry["key"])
        img_full = ((entry.get("image") or {}).get("full")) or f"{alias}.png"
        out[str(cid)] = {
            "id": cid,
            "alias": str(entry.get("id") or alias),
            "name": str(entry.get("name") or alias),
            "title": entry.get("title"),
            "imageUrl": f"{base}/cdn/{patch}/img/champion/{img_full}",
        }
    return out


def normalize_items(raw_data: dict[str, Any], patch: str, base_url: str | None = None) -> dict[str, dict[str, Any]]:
    base = (base_url or _base_url()).rstrip("/")
    data = raw_data.get("data") or {}
    out: dict[str, dict[str, Any]] = {}
    for item_id_str, entry in data.items():
        if not isinstance(entry, dict):
            continue
        try:
            iid = int(item_id_str)
        except ValueError:
            continue
        img_full = ((entry.get("image") or {}).get("full")) or f"{iid}.png"
        gold_info = entry.get("gold") or {}
        total_gold = gold_info.get("total")
        out[str(iid)] = {
            "id": iid,
            "name": entry.get("name"),
            "gold": int(total_gold) if total_gold is not None else None,
            "imageUrl": f"{base}/cdn/{patch}/img/item/{img_full}",
        }
    return out


def normalize_runes(raw_list: list[dict[str, Any]], base_url: str | None = None) -> dict[str, dict[str, Any]]:
    base = (base_url or _base_url()).rstrip("/")
    out: dict[str, dict[str, Any]] = {}
    for style in raw_list or []:
        if not isinstance(style, dict) or style.get("id") is None:
            continue
        style_id = int(style["id"])
        style_icon = style.get("icon") or ""
        out[str(style_id)] = {
            "id": style_id,
            "name": str(style.get("name") or ""),
            "type": "style",
            "styleId": style_id,
            "imageUrl": f"{base}/cdn/img/{style_icon.lstrip('/')}",
        }
        for slot_idx, slot in enumerate(style.get("slots") or []):
            rune_type = "keystone" if slot_idx == 0 else "rune"
            for rune in (slot or {}).get("runes") or []:
                if not isinstance(rune, dict) or rune.get("id") is None:
                    continue
                rid = int(rune["id"])
                rune_icon = rune.get("icon") or ""
                out[str(rid)] = {
                    "id": rid,
                    "name": str(rune.get("name") or ""),
                    "type": rune_type,
                    "styleId": style_id,
                    "imageUrl": f"{base}/cdn/img/{rune_icon.lstrip('/')}",
                }
    return out


def normalize_spells(raw_data: dict[str, Any], patch: str, base_url: str | None = None) -> dict[str, dict[str, Any]]:
    base = (base_url or _base_url()).rstrip("/")
    data = raw_data.get("data") or {}
    out: dict[str, dict[str, Any]] = {}
    for alias, entry in data.items():
        if not isinstance(entry, dict) or entry.get("key") is None:
            continue
        sid = int(entry["key"])
        img_full = ((entry.get("image") or {}).get("full")) or f"{alias}.png"
        out[str(sid)] = {
            "id": sid,
            "alias": str(entry.get("id") or alias),
            "name": str(entry.get("name") or alias),
            "imageUrl": f"{base}/cdn/{patch}/img/spell/{img_full}",
        }
    return out


def _fetch_versions(http_client: httpx.Client | None = None) -> list[str]:
    r = get_redis()
    cached = r.get(DDRAGON_VERSIONS_KEY)
    if cached:
        try:
            versions = json.loads(cached)
            if isinstance(versions, list) and versions:
                return [str(v) for v in versions]
        except (json.JSONDecodeError, TypeError):
            pass

    url = f"{_base_url()}/api/versions.json"
    timeout = float(current_app.config.get("RIOT_HTTP_TIMEOUT_SEC", 10.0))
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=timeout)
    try:
        resp = client.get(url)
        resp.raise_for_status()
        versions = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ApiError(502, "DDRAGON_UPSTREAM_ERROR", f"Failed to fetch Data Dragon versions ({type(exc).__name__}).") from None
    finally:
        if owns_client:
            client.close()

    if not isinstance(versions, list) or not versions:
        raise ApiError(502, "DDRAGON_UPSTREAM_ERROR", "Data Dragon returned an empty versions list.")

    ttl = min(3600, int(current_app.config.get("DDRAGON_CACHE_TTL_SEC", 86400)))
    r.set(DDRAGON_VERSIONS_KEY, json.dumps(versions), ex=ttl)
    r.set(DDRAGON_LATEST_KEY, str(versions[0]), ex=ttl)
    return [str(v) for v in versions]


def _find_db_asset_for_patch(patch: str, lang: str) -> StaticAsset | None:
    exact = db.session.get(StaticAsset, (patch, lang))
    if exact is not None:
        return exact
    if patch.count(".") == 1:
        stmt = (
            select(StaticAsset)
            .where(StaticAsset.lang == lang, StaticAsset.patch_version.like(f"{patch}.%"))
            .order_by(StaticAsset.synced_at.desc())
        )
        return db.session.execute(stmt).scalars().first()
    return None


def resolve_patch(patch: str, lang: str = "vi_VN", http_client: httpx.Client | None = None) -> str:
    """Validate and resolve `latest` or `X.Y` patch string to a concrete Data Dragon patch version."""
    raw_patch = patch or ""
    clean_patch = raw_patch.strip()
    if raw_patch != clean_patch or (clean_patch != "latest" and not _PATCH_RE.match(clean_patch)):
        raise ApiError(400, "INVALID_PATCH", f"Patch '{patch}' must be 'latest' or 'X.Y(.Z)'.")

    r = get_redis()
    if clean_patch == "latest":
        cached_latest = r.get(DDRAGON_LATEST_KEY)
        if cached_latest:
            return str(cached_latest)
        try:
            versions = _fetch_versions(http_client=http_client)
            return versions[0]
        except ApiError:
            db_asset = (
                db.session.execute(
                    select(StaticAsset).where(StaticAsset.lang == lang).order_by(StaticAsset.synced_at.desc())
                )
                .scalars()
                .first()
            )
            if db_asset is None:
                db_asset = (
                    db.session.execute(select(StaticAsset).order_by(StaticAsset.synced_at.desc()))
                    .scalars()
                    .first()
                )
            if db_asset is not None:
                return db_asset.patch_version
            raise

    # Concrete X.Y.Z or X.Y
    db_match = _find_db_asset_for_patch(clean_patch, lang)
    if db_match is not None:
        return db_match.patch_version

    if clean_patch.count(".") == 2:
        return clean_patch

    # Resolve 2-part patch X.Y against Data Dragon versions list
    versions = _fetch_versions(http_client=http_client)
    prefix = f"{clean_patch}."
    matched = next((v for v in versions if v.startswith(prefix)), None)
    if matched is None:
        raise ApiError(404, "PATCH_NOT_FOUND", f"Patch '{clean_patch}' was not found in Data Dragon.")
    return matched


def get_static_catalog(
    patch: str,
    lang: str = "vi_VN",
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Retrieve Data Dragon catalog (Redis -> DB -> Data Dragon CDN)."""
    clean_lang = (lang or "vi_VN").strip()
    if not _LANG_RE.match(clean_lang):
        raise ApiError(400, "INVALID_QUERY_PARAMETER", f"Language '{lang}' must match xx_YY.")

    resolved_patch = resolve_patch(patch, lang=clean_lang, http_client=http_client)
    r = get_redis()
    ttl = int(current_app.config.get("DDRAGON_CACHE_TTL_SEC", 86400))
    cache_key = f"{DDRAGON_CATALOG_PREFIX}{resolved_patch}:{clean_lang}"

    cached_raw = r.get(cache_key)
    if cached_raw:
        try:
            return json.loads(cached_raw)
        except (json.JSONDecodeError, TypeError):
            r.delete(cache_key)

    asset = db.session.get(StaticAsset, (resolved_patch, clean_lang))
    if asset is not None:
        catalog = {
            "patch": asset.patch_version,
            "lang": asset.lang,
            "champions": asset.champions_jsonb,
            "items": asset.items_jsonb,
            "runes": asset.runes_jsonb,
            "spells": asset.spells_jsonb,
        }
        r.set(cache_key, json.dumps(catalog), ex=ttl)
        return catalog

    base = _base_url()
    timeout = float(current_app.config.get("RIOT_HTTP_TIMEOUT_SEC", 10.0))
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=timeout)
    try:
        champ_resp = client.get(f"{base}/cdn/{resolved_patch}/data/{clean_lang}/champion.json")
        if champ_resp.status_code in {403, 404}:
            raise ApiError(404, "PATCH_NOT_FOUND", f"Static catalog for patch '{resolved_patch}' ({clean_lang}) was not found.")
        champ_resp.raise_for_status()

        item_resp = client.get(f"{base}/cdn/{resolved_patch}/data/{clean_lang}/item.json")
        item_resp.raise_for_status()

        rune_resp = client.get(f"{base}/cdn/{resolved_patch}/data/{clean_lang}/runesReforged.json")
        rune_resp.raise_for_status()

        spell_resp = client.get(f"{base}/cdn/{resolved_patch}/data/{clean_lang}/summoner.json")
        spell_resp.raise_for_status()

        champions = normalize_champions(champ_resp.json(), resolved_patch, base_url=base)
        items = normalize_items(item_resp.json(), resolved_patch, base_url=base)
        runes = normalize_runes(rune_resp.json(), base_url=base)
        spells = normalize_spells(spell_resp.json(), resolved_patch, base_url=base)
    except ApiError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise ApiError(502, "DDRAGON_UPSTREAM_ERROR", f"Failed to fetch Data Dragon assets ({type(exc).__name__}).") from None
    finally:
        if owns_client:
            client.close()

    now = datetime.now(timezone.utc)
    db.session.merge(
        StaticAsset(
            patch_version=resolved_patch,
            lang=clean_lang,
            champions_jsonb=champions,
            items_jsonb=items,
            runes_jsonb=runes,
            spells_jsonb=spells,
            synced_at=now,
        )
    )
    db.session.commit()

    catalog = {
        "patch": resolved_patch,
        "lang": clean_lang,
        "champions": champions,
        "items": items,
        "runes": runes,
        "spells": spells,
    }
    r.set(cache_key, json.dumps(catalog), ex=ttl)
    return catalog


def compute_etag(payload: dict[str, Any]) -> str:
    """Compute a deterministic strong quoted ETag for a JSON-serializable payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()[:32]
    return f'"{digest}"'
