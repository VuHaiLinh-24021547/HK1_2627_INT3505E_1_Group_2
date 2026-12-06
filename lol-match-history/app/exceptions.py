"""Core domain/application exceptions shared across service and API layers."""
from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """Structured application error rendered as RFC 9457 Problem Details by the API layer."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str,
        headers: dict[str, str] | None = None,
        errors: list[dict[str, Any]] | None = None,
        **extensions: Any,
    ):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers or {}
        self.errors = errors
        self.extensions = extensions
