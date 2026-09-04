"""Uniform aftermarket.pl response envelope (Response_Envelope).

Every aftermarket.pl API function returns the same uniform JSON structure::

    {"ok": 1, "status": 0, "error": "", "data": ..., "errtype": ""}

A nonzero ``ok`` indicates success and ``data`` holds the result; on error
``data`` is ``null`` and ``status``, ``errtype``, and ``error`` are populated
(see the "Return values" / "Handling errors" sections of the aftermarket API
docs, and the design's "Data Models > Envelope").

This module intentionally provides ONLY the minimal :class:`Envelope` value
type plus a tolerant :meth:`Envelope.from_raw` parser. The full success/error
mapper (``map_result``) is Task 5, and the complete errtype/status mapping
table is Task 15; neither is built here. Keeping the envelope in its own module
lets Tasks 5 and 15 extend the mapping without touching the client or
duplicating a parser.

Requirements: supports 7.1, 7.2 (the value type consumed by the mappers).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Envelope:
    """The uniform aftermarket.pl response structure.

    Attributes:
        ok: Nonzero indicates a successful function execution.
        status: Numeric error/status code (``0`` on success).
        error: Human-readable error description (empty on success).
        data: The function return value (any JSON-shaped value); ``None`` on
            error.
        errtype: The error type identifier (empty on success), e.g.
            ``"Error_API_Authorization"``.
    """

    ok: int
    status: int
    error: str
    data: Any
    errtype: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "Envelope":
        """Parse a raw response dict into an :class:`Envelope`.

        Uses ``dict.get`` with sensible defaults so a partial or unexpected
        payload never raises here: ``ok=0``, ``status=0``, ``error=""``,
        ``data=None``, ``errtype=""``. This mirrors the design's
        ``Envelope.from_raw`` exactly and keeps parsing tolerant of the
        ~7-year-old library's return shapes and of raw-HTTP responses.
        """
        return cls(
            ok=raw.get("ok", 0),
            status=raw.get("status", 0),
            error=raw.get("error", ""),
            data=raw.get("data"),
            errtype=raw.get("errtype", ""),
        )
