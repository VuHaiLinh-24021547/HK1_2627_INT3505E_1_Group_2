"""Sync job endpoints backed by PostgreSQL/SQLite + Redis (Idempotency-Key, Cooldown 120s, Object-Level Auth)."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone

from flask import current_app, g, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..constants import INT32_MAX, SYNC_COOLDOWN_PREFIX, SYNC_JOB_PREFIX
from ..extensions import db, get_redis
from ..models import Player
from ..services.riot_client import normalize_region
from ..services.sync_service import enqueue_sync_job
from . import api_v1, api_v2
from .auth import require_scopes
from .common import validate_puuid
from .errors import ApiError
from .idempotency import abort_idempotency, begin_idempotency, complete_idempotency, compute_request_hash, parse_idempotency_key
from .versioning import get_request_api_prefix, is_v2_request, record_ignored_fields

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")


class SyncJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: str | None = Field(default=None, max_length=10)
    count: int = Field(default=20, ge=1, le=100, strict=True)
    queueId: int | None = Field(default=None, ge=0, le=INT32_MAX, strict=True)

    @field_validator("region")
    @classmethod
    def _region(cls, v):
        if v is None:
            return v
        return normalize_region(v)


def _public_job(job: dict) -> dict:
    return {k: v for k, v in job.items() if k != "createdBy"}


@api_v1.post("/players/<puuid>/sync-jobs")
@api_v2.post("/players/<puuid>/sync-jobs")
@require_scopes("players:sync")
def create_sync_job(puuid: str):
    validate_puuid(puuid)
    raw = request.get_data(cache=True)
    if raw.strip() and not request.is_json:
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Request body must be sent as Content-Type: application/json.")

    idem_key = parse_idempotency_key(request.headers.get("Idempotency-Key"))
    idem_scope = f"{g.auth['sub']}:sync-jobs:{puuid}"
    idem_ttl = int(current_app.config["IDEMPOTENCY_TTL_SEC"])
    req_hash = compute_request_hash(request.method, request.path, raw)

    if idem_key:
        replayed = begin_idempotency(idem_scope, idem_key, req_hash, idem_ttl)
        if replayed is not None:
            return replayed

    try:
        if not raw.strip():
            data = {}
        else:
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ApiError(400, "MALFORMED_JSON", "Request body is not valid JSON.") from None
        if not isinstance(data, dict):
            raise ApiError(400, "MALFORMED_JSON", "Request body must be a JSON object.")

        if is_v2_request():
            known_fields = set(SyncJobRequest.model_fields.keys())
            unknown_fields = [k for k in data if k not in known_fields]
            if unknown_fields:
                record_ignored_fields(unknown_fields)
            payload_to_validate = {k: v for k, v in data.items() if k in known_fields}
            req = SyncJobRequest.model_validate(payload_to_validate)
        else:
            req = SyncJobRequest.model_validate(data)

        player = db.session.get(Player, puuid)
        if player is None:
            raise ApiError(404, "PLAYER_NOT_FOUND", f"Player '{puuid}' does not exist.")
        if req.region and req.region != player.region:
            raise ApiError(
                422,
                "REGION_MISMATCH",
                f"Player belongs to region '{player.region}', not '{req.region}'.",
                errors=[{"field": "region", "code": "mismatch", "message": f"Expected '{player.region}'."}],
            )

        r = get_redis()
        cooldown_sec = int(current_app.config["SYNC_COOLDOWN_SEC"])
        cooldown_key = f"{SYNC_COOLDOWN_PREFIX}{puuid}"
        acquired_cooldown = r.set(cooldown_key, "1", nx=True, ex=cooldown_sec)
        if not acquired_cooldown:
            remaining = int(r.ttl(cooldown_key))
            if remaining < 1:
                remaining = 1
            raise ApiError(
                429,
                "SYNC_COOLDOWN_ACTIVE",
                f"Vui lòng đợi thêm {remaining} giây trước khi đồng bộ lại.",
                headers={"Retry-After": str(remaining)},
                retryAfterSeconds=remaining,
            )

        job_id = uuid.uuid4().hex
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        job_record = {
            "jobId": job_id,
            "status": "queued",
            "puuid": puuid,
            "region": player.region,
            "count": req.count,
            "queueId": req.queueId,
            "createdAt": now_iso,
            "startedAt": None,
            "finishedAt": None,
            "result": None,
            "error": None,
            "createdBy": g.auth["sub"],
        }
        job_ttl = int(current_app.config["SYNC_JOB_TTL_SEC"])
        r.set(f"{SYNC_JOB_PREFIX}{job_id}", json.dumps(job_record), ex=job_ttl)
        enqueue_sync_job(job_id)
        latest_raw = r.get(f"{SYNC_JOB_PREFIX}{job_id}")
        if latest_raw:
            job_record = json.loads(latest_raw)
        location = f"{get_request_api_prefix()}/sync-jobs/{job_id}"

        resp = jsonify(_public_job(job_record))
        resp.status_code = 202
        resp.headers["Location"] = location
        if idem_key:
            complete_idempotency(
                idem_scope,
                idem_key,
                req_hash,
                202,
                resp.get_data(as_text=True),
                {"Location": location},
                idem_ttl,
            )
        return resp
    except Exception:
        if idem_key:
            abort_idempotency(idem_scope, idem_key)
        raise


@api_v1.get("/sync-jobs/<job_id>")
@api_v2.get("/sync-jobs/<job_id>")
@require_scopes("players:sync")
def get_sync_job(job_id: str):
    if not job_id or not _JOB_ID_RE.match(job_id):
        raise ApiError(400, "INVALID_JOB_ID", "Job ID must be 1-64 URL-safe characters.")
    raw = get_redis().get(f"{SYNC_JOB_PREFIX}{job_id}")
    if not raw:
        raise ApiError(404, "SYNC_JOB_NOT_FOUND", f"Sync job '{job_id}' was not found.")
    job = json.loads(raw)
    if job.get("createdBy") != g.auth["sub"]:
        raise ApiError(404, "SYNC_JOB_NOT_FOUND", f"Sync job '{job_id}' was not found.")
    return jsonify(_public_job(job)), 200
