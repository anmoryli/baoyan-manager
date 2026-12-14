"""JSON error type used by every ``/api/v1`` endpoint."""

from __future__ import annotations


class ApiError(Exception):
    """An error that is rendered as ``{"error": ..., ...}`` with a status code."""

    def __init__(self, error: str, status: int = 400, **extra: object) -> None:
        super().__init__(error)
        self.error = error
        self.status = status
        self.extra = extra

    def to_dict(self) -> dict:
        return {"error": self.error, **self.extra}
