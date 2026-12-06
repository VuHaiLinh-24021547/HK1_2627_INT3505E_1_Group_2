"""Shared request validation and response formatting helpers for API route modules."""
from __future__ import annotations

import re
from typing import TypeVar

from flask import request
from pydantic import BaseModel, ValidationError

from .errors import ApiError, pydantic_errors

_PUUID_RE = re.compile(r"^[A-Za-z0-9_-]{1,78}\Z")
_TModel = TypeVar("_TModel", bound=BaseModel)


def validate_puuid(puuid: str) -> str:
    """Validate Riot PUUID path segment (1-78 URL-safe characters)."""
    if not puuid or not _PUUID_RE.match(puuid):
        raise ApiError(
            400,
            "INVALID_PUUID",
            "PUUID must be 1-78 URL-safe characters (letters, digits, '_' or '-').",
        )
    return puuid


def validate_query_params(model_cls: type[_TModel]) -> _TModel:
    """Validate Flask query string against a strict Pydantic model, rejecting duplicates & unknown params."""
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


def format_riot_id(name: str | None, tag: str | None) -> str | None:
    if name and tag:
        return f"{name}#{tag}"
    return name


def extract_keystone(runes: dict | list | None) -> int | None:
    """Extract primary keystone rune ID from either compact or Riot Match-V5 perks structure."""
    if not isinstance(runes, dict):
        return None
    if "keystoneId" in runes and runes["keystoneId"] is not None:
        return int(runes["keystoneId"])
    styles = runes.get("styles")
    if isinstance(styles, list) and styles:
        selections = styles[0].get("selections") if isinstance(styles[0], dict) else None
        if isinstance(selections, list) and selections and isinstance(selections[0], dict):
            perk = selections[0].get("perk")
            if perk is not None:
                return int(perk)
    return None
