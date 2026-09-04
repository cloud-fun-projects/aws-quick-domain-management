"""Uniform aftermarket.pl response envelope (Response_Envelope).

Every aftermarket.pl API function returns the same uniform JSON structure::

    {"ok": 1, "status": 0, "error": "", "data": ..., "errtype": ""}

A nonzero ``ok`` indicates success and ``data`` holds the result; on error
``data`` is ``null`` and ``status``, ``errtype``, and ``error`` are populated
(see the "Return values" / "Handling errors" sections of the aftermarket API
docs, and the design's "Data Models > Envelope").

This module provides the minimal :class:`Envelope` value type plus a tolerant
:meth:`Envelope.from_raw` parser, and (Task 5.1) the BASELINE success/error
mapper: :func:`map_result` returns ``data`` on success and raises
:class:`AftermarketError` (carrying ``status``, ``errtype``, ``error``) on an
``ok == 0`` envelope, plus a :func:`map_raw` convenience that composes
``from_raw`` with ``map_result``. The mapper here is deliberately BASELINE (no
per-``errtype`` categorization); the complete errtype/status mapping table
(``Error_Balance``, ``Error_Twofactor``, etc.) is Task 15, which extends this
module without breaking the baseline contract. Keeping the envelope and mapper
in one module lets Task 15 extend the mapping without touching the client or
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


class AftermarketError(Exception):
    """An aftermarket.pl envelope error surfaced as an MCP tool error.

    Raised by :func:`map_result` when the aftermarket API returns a
    Response_Envelope with ``ok == 0``. It carries the envelope's ``status``,
    ``errtype``, and ``error`` so the caller (the ``tools/call`` handler wired
    in Task 6) can surface a clear MCP tool error to Quick that includes all
    three values (Requirement 7.2).

    Surfacing choice: FastMCP wraps an exception raised inside a tool handler
    into an MCP tool-error result (``isError`` content), so Task 6 does not need
    to build an error result by hand — it simply lets this exception propagate
    (or re-raises it). This mirrors the existing Task-1.2 placeholder handler in
    ``server.py``, which raises ``NotImplementedError`` and relies on FastMCP to
    surface it. The exception message embeds ``status``, ``errtype``, and
    ``error`` so those values reach Quick even when only the message is shown.

    BASELINE scope: this exception performs NO per-``errtype`` categorization.
    The full errtype/status mapping table (``Error_Balance``/402,
    ``Error_Twofactor``/401, etc.) is Task 15, which can extend this class
    (e.g. add a ``category`` field or subclasses) or wrap :func:`map_result`
    without breaking the baseline contract established here.

    SECURITY: this type carries only envelope fields (``status``, ``errtype``,
    ``error``). It never holds or logs API_Credentials values (Requirement 9.3).

    Attributes:
        status: The envelope's numeric status/error code.
        errtype: The envelope's error type identifier (e.g.
            ``"Error_API_Authorization"``).
        error: The envelope's human-readable error description.
    """

    def __init__(self, status: int, errtype: str, error: str) -> None:
        self.status = status
        self.errtype = errtype
        self.error = error
        # Message includes all three envelope fields so Quick sees status,
        # errtype, and error even when only the exception message is surfaced
        # (Requirement 7.2). No credential values are ever included here.
        super().__init__(
            f"aftermarket error (status={status}, errtype={errtype!r}): {error}"
        )


def map_result(env: Envelope) -> Any:
    """Map a parsed :class:`Envelope` to an MCP tool result (baseline mapper).

    This is the BASELINE success/error mapper, sufficient for ``domain_list``
    (Milestone 1). It implements exactly the two envelope rules from the design's
    "Envelope + Error Mapper" section:

    - ``env.ok != 0`` (success): return ``env.data`` as the MCP tool result
      (Requirement 7.1).
    - ``env.ok == 0`` (failure): raise :class:`AftermarketError` carrying the
      envelope's ``status``, ``errtype``, and ``error`` (Requirement 7.2).

    Raising (rather than returning a structured error object) is the chosen
    surfacing strategy because FastMCP converts an exception raised inside a
    tool handler into an MCP tool-error result automatically; the Task-6
    handler therefore just calls ``map_result`` and lets the exception
    propagate. All three envelope fields are preserved on the exception so the
    surfaced error includes ``status``, ``errtype``, and ``error``.

    BASELINE scope: no per-``errtype`` categorization is performed here — every
    ``ok == 0`` envelope maps to the same generic :class:`AftermarketError`.
    The full errtype/status mapping table (``Error_Balance``, ``Error_Twofactor``,
    ``Error_API_Limit``, ``Error_Notfound``, ``Error_API_Authorization``, the
    405 family, etc.) is Task 15, which extends this without changing the
    baseline contract (success still returns ``data``; failure still raises with
    ``status``/``errtype``/``error`` present).

    SECURITY: no API_Credentials values are read, embedded, or logged
    (Requirement 9.3).

    Args:
        env: The parsed aftermarket Response_Envelope.

    Returns:
        The envelope's ``data`` value on success.

    Raises:
        AftermarketError: When ``env.ok == 0`` (an aftermarket error envelope).
    """
    if env.ok != 0:
        return env.data
    raise AftermarketError(status=env.status, errtype=env.errtype, error=env.error)


def map_raw(raw: dict[str, Any]) -> Any:
    """Parse a raw aftermarket response dict and map it to an MCP tool result.

    Convenience composition of :meth:`Envelope.from_raw` and :func:`map_result`
    for the Task-6 ``tools/call`` handler: given the raw dict returned by the
    aftermarket client, return ``data`` on success or raise
    :class:`AftermarketError` on an ``ok == 0`` envelope. BASELINE scope — see
    :func:`map_result` (full errtype mapping is Task 15). Requirements: 7.1, 7.2.

    Args:
        raw: The raw response dict from the aftermarket client.

    Returns:
        The envelope's ``data`` value on success.

    Raises:
        AftermarketError: When the parsed envelope has ``ok == 0``.
    """
    return map_result(Envelope.from_raw(raw))
