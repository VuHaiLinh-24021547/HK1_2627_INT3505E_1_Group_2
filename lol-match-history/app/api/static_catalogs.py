"""Data Dragon static catalog endpoints with ETag / 304 caching and HMAC cursor pagination."""
from __future__ import annotations

from datetime import timezone
from typing import Literal

from flask import Response, current_app, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, or_, select, tuple_

from ..extensions import db
from ..models import StaticAsset
from ..services.ddragon_service import compute_etag, get_static_catalog
from . import api_v1
from .auth import require_scopes
from .errors import ApiError, pydantic_errors
from .pagination import decode_cursor, encode_cursor

_CATEGORIES = ("champions", "items", "runes", "spells")


class StaticCatalogListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cursor: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=20, ge=1, le=50)
    lang: str | None = Field(default=None, pattern=r"^[a-z]{2}_[A-Z]{2}$")
    sort: Literal["-syncedAt", "syncedAt"] = "-syncedAt"


class StaticCatalogDetailQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: str = Field(default="vi_VN", pattern=r"^[a-z]{2}_[A-Z]{2}$")
    category: Literal["all", "champions", "items", "runes", "spells"] = "all"
    cursor: str | None = Field(default=None, max_length=512)
    limit: int | None = Field(default=None, ge=1, le=500)


def _validate_query(model_cls: type[BaseModel]):
    args: dict[str, str] = {}
    for key in request.args:
        vals = request.args.getlist(key)
        if len(vals) > 1:
            raise ApiError(400, "DUPLICATE_QUERY_PARAMETER", f"Query parameter '{key}' was supplied more than once.")
        args[key] = vals[0]
    try:
        return model_cls.model_validate(args)
    except ValidationError as exc:
        errs = pydantic_errors(exc)
        unknown = [e["field"] for e in errs if e["code"] == "extra_forbidden"]
        if unknown:
            raise ApiError(
                400,
                "UNSUPPORTED_QUERY_PARAMETER",
                f"Unsupported query parameter(s): {', '.join(unknown)}.",
                errors=errs,
            ) from None
        raise ApiError(400, "INVALID_QUERY_PARAMETER", "One or more query parameters are invalid.", errors=errs) from None


def _iso_utc(dt) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    norm_target = etag.strip()
    if norm_target.startswith("W/"):
        norm_target = norm_target[2:].strip()
    for candidate in if_none_match.split(","):
        c = candidate.strip()
        if c == "*":
            return True
        if c.startswith("W/"):
            c = c[2:].strip()
        if c == norm_target:
            return True
    return False


@api_v1.get("/static-catalogs")
@require_scopes("static:read")
def list_static_catalogs():
    q = _validate_query(StaticCatalogListQuery)
    secret = current_app.config["SECRET_KEY"]

    meta_stmt = select(StaticAsset.patch_version, StaticAsset.lang, StaticAsset.synced_at)
    if q.lang:
        meta_stmt = meta_stmt.where(StaticAsset.lang == q.lang)
    meta_rows = list(db.session.execute(meta_stmt).all())

    def _row_sort_key(row_tuple) -> tuple[int, str]:
        patch_ver, lang_val, dt = row_tuple
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ms = int(dt.timestamp() * 1000)
        return (ms, f"{patch_ver}|{lang_val}")

    desc = q.sort == "-syncedAt"
    meta_rows.sort(key=_row_sort_key, reverse=desc)

    if q.cursor:
        try:
            c_ms, c_id = decode_cursor(q.cursor, secret)
        except ValueError as exc:
            raise ApiError(400, "INVALID_CURSOR", f"The cursor is invalid or has been tampered with ({exc}).") from None
        if desc:
            meta_rows = [r for r in meta_rows if _row_sort_key(r) < (c_ms, c_id)]
        else:
            meta_rows = [r for r in meta_rows if _row_sort_key(r) > (c_ms, c_id)]

    has_more = len(meta_rows) > q.limit
    page_meta = meta_rows[: q.limit]

    asset_map: dict[tuple[str, str], StaticAsset] = {}
    if page_meta:
        page_keys = [(r[0], r[1]) for r in page_meta]
        loaded = (
            db.session.execute(
                select(StaticAsset).where(tuple_(StaticAsset.patch_version, StaticAsset.lang).in_(page_keys))
            )
            .scalars()
            .all()
        )
        asset_map = {(a.patch_version, a.lang): a for a in loaded}

    page_items = [asset_map[(r[0], r[1])] for r in page_meta if (r[0], r[1]) in asset_map]

    data = [
        {
            "patch": a.patch_version,
            "lang": a.lang,
            "syncedAt": _iso_utc(a.synced_at),
            "counts": {
                "champions": len(a.champions_jsonb or {}),
                "items": len(a.items_jsonb or {}),
                "runes": len(a.runes_jsonb or {}),
                "spells": len(a.spells_jsonb or {}),
            },
        }
        for a in page_items
    ]

    next_cursor = None
    if has_more and page_meta:
        last_ms, last_id = _row_sort_key(page_meta[-1])
        next_cursor = encode_cursor(last_ms, last_id, secret)

    return (
        jsonify(
            {
                "data": data,
                "pagination": {"limit": q.limit, "nextCursor": next_cursor, "hasMore": has_more},
            }
        ),
        200,
    )


@api_v1.get("/static-catalogs/<patch>")
@require_scopes("static:read")
def get_static_catalog_endpoint(patch: str):
    q = _validate_query(StaticCatalogDetailQuery)
    catalog = get_static_catalog(patch, lang=q.lang)

    active_cats = _CATEGORIES if q.category == "all" else (q.category,)
    secret = current_app.config["SECRET_KEY"]

    if q.limit is None and q.cursor is None:
        out_cats = {cat: (catalog.get(cat, {}) if cat in active_cats else {}) for cat in _CATEGORIES}
        pagination = {"limit": None, "nextCursor": None, "hasMore": False}
    else:
        eff_limit = q.limit if q.limit is not None else 100
        flat_entries: list[tuple[int, str, str, dict]] = []
        for cat_idx, cat in enumerate(active_cats):
            cat_dict = catalog.get(cat) or {}
            sorted_keys = sorted(cat_dict.keys(), key=lambda k: (int(k) if k.isdigit() else 0, k))
            for k in sorted_keys:
                entry_id = f"{cat}:{k}"
                flat_entries.append((cat_idx * 1_000_000 + (int(k) if k.isdigit() else 0), entry_id, cat, cat_dict[k]))

        start_pos = 0
        if q.cursor:
            try:
                c_num, c_key = decode_cursor(q.cursor, secret)
            except ValueError as exc:
                raise ApiError(400, "INVALID_CURSOR", f"The cursor is invalid or has been tampered with ({exc}).") from None
            start_pos = next(
                (idx for idx, item in enumerate(flat_entries) if (item[0], item[1]) > (c_num, c_key)),
                len(flat_entries),
            )

        slice_items = flat_entries[start_pos : start_pos + eff_limit]
        has_more = (start_pos + eff_limit) < len(flat_entries)
        out_cats = {cat: {} for cat in _CATEGORIES}
        for _, entry_id, cat, val in slice_items:
            raw_key = entry_id.split(":", 1)[1]
            out_cats[cat][raw_key] = val

        next_cursor = None
        if has_more and slice_items:
            last_num, last_id, _, _ = slice_items[-1]
            next_cursor = encode_cursor(last_num, last_id, secret)
        pagination = {"limit": eff_limit, "nextCursor": next_cursor, "hasMore": has_more}

    payload = {
        "patch": catalog["patch"],
        "lang": catalog["lang"],
        "champions": out_cats["champions"],
        "items": out_cats["items"],
        "runes": out_cats["runes"],
        "spells": out_cats["spells"],
        "pagination": pagination,
    }
    etag = compute_etag(payload)

    if _etag_matches(request.headers.get("If-None-Match"), etag):
        resp = Response(status=304)
        resp.headers["Cache-Control"] = "public, max-age=86400"
        resp.headers["ETag"] = etag
        resp.headers["Vary"] = "Authorization"
        return resp

    resp = jsonify(payload)
    resp.status_code = 200
    resp.headers["Cache-Control"] = "public, max-age=86400"
    resp.headers["ETag"] = etag
    resp.headers["Vary"] = "Authorization"
    return resp
