"""Structured logging with credential/token redaction (Task 6.2).

This module implements the design's "Observability / Logging with credential
redaction" cross-cutting component. It emits a structured (JSON-line) log
record for each ``tools/call`` invocation carrying operationally useful,
NON-sensitive fields -- and it guarantees that API_Credentials, OAuth bearer
tokens, confirmation tokens, and HTTP ``Authorization`` header values never
appear in a log line.

Design mapping ("Observability / Logging with credential redaction",
Requirement 9.3):

* :data:`REDACT_KEYS` is the design's redaction key set (``authorization``,
  ``password``, ``secret``, ``public``, ``token``, ``confirmation_token``,
  ``api_key``); matching is case-insensitive.
* :func:`redact` masks the value of any dict key whose (lower-cased) name is in
  :data:`REDACT_KEYS`, replacing it with ``"***"`` and leaving all other keys
  untouched. This is the design's ``redact()`` helper.
* :class:`RedactionFilter` is a :class:`logging.Filter` that applies
  :func:`redact` to any structured ``fields`` mapping attached to a log record,
  so even if a dict containing sensitive keys is logged it is masked before it
  reaches the formatter/handler -- defense in depth on top of the call sites
  (which log only parameter KEYS, never values).
* :class:`JsonLineFormatter` renders each record as a single JSON line so the
  logs are machine-parseable in CloudWatch (AgentCore/CloudWatch captures
  stdout/stderr).
* :func:`configure_logging` wires the filter + formatter onto the PACKAGE
  logger only (``aftermarket_mcp``), emitting to stdout. It is explicit and
  idempotent, and is NOT called at import time -- importing this module has no
  side effects and does not reconfigure the root logger, so the host is never
  surprised. :func:`create_server` (or ``main``) calls it explicitly.

What is logged (and what is deliberately NOT)
---------------------------------------------
Per Requirement 9.3 and the design, each tool call emits:

* at call start: the tool ``name`` and the SORTED list of parameter KEYS only
  (never values -- a value could carry sensitive material);
* on success: ``outcome="success"`` and ``latency_ms``; the returned ``data``
  is NOT logged (it may be large or sensitive; an optional coarse type/count
  is allowed but no values);
* on an aftermarket error: ``outcome="error"``, the envelope ``status`` and
  ``errtype`` (both safe -- they never echo input), and ``latency_ms``. The
  free-text ``error`` message is deliberately NOT logged, because it could
  echo submitted input.
* on any other failure (e.g. a credential-retrieval error): ``outcome="error"``
  with the exception CLASS name only (never its message, to avoid leaking) and
  ``latency_ms``.

Credential values, bearer tokens, ``Authorization`` headers, and the
``confirmation_token`` are never passed to these helpers; the
:class:`RedactionFilter` masks them as a second line of defense if a structured
dict ever carries such a key.

Requirements: 9.3.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any, Iterable, Mapping

#: The package logger name. Scoping configuration to this logger (never the root
#: logger) keeps the host application's logging untouched (design note: "Do not
#: configure global root logging in a way that surprises the host").
LOGGER_NAME = "aftermarket_mcp"

#: Redaction key set from the design's "Observability / Logging" section. Any
#: structured field whose key (case-insensitively) is in this set has its value
#: masked to ``"***"``. Covers the API credential pair (``public``/``secret``,
#: and the library alias ``api_key``), HTTP Basic ``authorization`` headers,
#: OAuth/other ``token`` values, the ``confirmation_token``, and ``password``.
REDACT_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "password",
        "secret",
        "public",
        "token",
        "confirmation_token",
        "api_key",
    }
)

#: The value substituted for any redacted field.
REDACTED = "***"


def redact(record: Mapping[str, Any]) -> dict[str, Any]:
    """Mask values of sensitive keys in a structured record.

    Returns a new dict in which every key whose lower-cased name is in
    :data:`REDACT_KEYS` has its value replaced with :data:`REDACTED` (``"***"``)
    and every other key/value is passed through unchanged. Matching is
    case-insensitive (``"Authorization"``, ``"AUTHORIZATION"`` and
    ``"authorization"`` are all masked). This is the design's ``redact()``
    helper (Requirement 9.3).

    The input mapping is not mutated; a fresh ``dict`` is returned.

    Args:
        record: A mapping of field name -> value to sanitize.

    Returns:
        A new ``dict`` with sensitive values masked to ``"***"``.
    """
    return {
        key: (REDACTED if str(key).lower() in REDACT_KEYS else value)
        for key, value in record.items()
    }


class RedactionFilter(logging.Filter):
    """Logging filter that redacts sensitive keys in a record's ``fields``.

    The structured-logging helpers in this module attach the per-call
    structured payload to the :class:`logging.LogRecord` as a ``fields`` dict
    (see :func:`_emit`). This filter applies :func:`redact` to that ``fields``
    mapping before the record is formatted, so even if a caller ever placed a
    sensitive key (e.g. ``authorization`` or ``token``) into the structured
    payload, its value is masked to ``"***"`` before it can reach a handler.

    This is defense-in-depth: the call sites already log only parameter KEYS
    (never values). The filter never drops records (always returns ``True``).
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D102 - see class doc
        fields = getattr(record, "fields", None)
        if isinstance(fields, Mapping):
            record.fields = redact(fields)  # type: ignore[attr-defined]
        return True


class JsonLineFormatter(logging.Formatter):
    """Format a log record as a single JSON line (JSON Lines).

    Emits an object with the log ``level``, logger ``name``, the ``message``,
    and -- when present -- the structured ``fields`` payload flattened into the
    object. Rendering as one JSON object per line keeps the logs
    machine-parseable in CloudWatch (AgentCore/CloudWatch captures
    stdout/stderr). Values that are not natively JSON-serializable fall back to
    their ``str`` form so logging never raises.
    """

    def format(self, record: logging.LogRecord) -> str:  # noqa: D102 - see class doc
        payload: dict[str, Any] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, Mapping):
            # Merge structured fields at the top level for easy querying. The
            # RedactionFilter has already masked sensitive keys by now.
            for key, value in fields.items():
                if key not in payload:
                    payload[key] = value
        return json.dumps(payload, default=str, sort_keys=True)


def get_logger() -> logging.Logger:
    """Return the package logger (``aftermarket_mcp``).

    Does not configure handlers; use :func:`configure_logging` for that. Safe to
    call at any time -- merely importing/using the logger has no side effects on
    the root logger.
    """
    return logging.getLogger(LOGGER_NAME)


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure the package logger for structured, redacted stdout logging.

    Attaches a single stdout :class:`logging.StreamHandler` using
    :class:`JsonLineFormatter` and the :class:`RedactionFilter` to the
    ``aftermarket_mcp`` package logger, sets its level, and disables propagation
    so records are not duplicated onto (or reformatted by) the root logger. This
    keeps the host application's logging configuration untouched -- the design
    requires scoping to the package logger and NOT reconfiguring global/root
    logging.

    Idempotent: calling it more than once does not stack duplicate handlers (a
    prior handler installed by this function is replaced). NOT called at import
    time; :func:`create_server`/``main`` call it explicitly so importing the
    module has no side effects.

    Args:
        level: The logging level for the package logger (default ``INFO``).

    Returns:
        The configured package logger.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    # Do not bubble up to the root logger: avoids duplicate lines and prevents a
    # host-configured root handler from emitting an unredacted/reformatted copy.
    logger.propagate = False

    # Remove any handler this function previously installed so repeated calls
    # stay idempotent (do not touch handlers the host may have added).
    for existing in list(logger.handlers):
        if getattr(existing, "_aftermarket_managed", False):
            logger.removeHandler(existing)

    handler: logging.Handler = logging.StreamHandler(stream=sys.stdout)
    handler.setLevel(level)
    handler.setFormatter(JsonLineFormatter())
    handler.addFilter(RedactionFilter())
    # Mark so we can identify and replace it on a subsequent configure call.
    handler._aftermarket_managed = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    return logger


def _sorted_param_keys(params: Mapping[str, Any] | None) -> list[str]:
    """Return the sorted parameter KEYS of a params mapping (never values).

    Logging only the keys (never the values) is the core Requirement 9.3
    guarantee at the call site: a parameter value could carry sensitive data,
    so only its presence -- the key -- is recorded.
    """
    if not params:
        return []
    return sorted(str(k) for k in params.keys())


def _emit(
    logger: logging.Logger,
    level: int,
    message: str,
    fields: Mapping[str, Any],
) -> None:
    """Emit one structured record, attaching ``fields`` for the formatter/filter.

    The ``fields`` mapping is attached to the record via the ``extra`` mechanism
    so :class:`RedactionFilter` can mask sensitive keys and
    :class:`JsonLineFormatter` can render them. Passing structured data this way
    (rather than string-formatting it into the message) keeps values out of the
    human message and lets redaction operate on the structured payload.
    """
    logger.log(level, message, extra={"fields": dict(fields)})


def log_call_start(
    logger: logging.Logger,
    tool_name: str,
    params: Mapping[str, Any] | None,
    *,
    level: int = logging.INFO,
) -> None:
    """Log the start of a tool call: tool name + sorted parameter KEYS only.

    Records ``tool``, ``event="call_start"``, and ``param_keys`` (the sorted
    parameter names -- NEVER their values, per Requirement 9.3). No credential,
    token, or parameter value is logged.
    """
    _emit(
        logger,
        level,
        "tool call start",
        {
            "event": "call_start",
            "tool": tool_name,
            "param_keys": _sorted_param_keys(params),
        },
    )


def log_call_success(
    logger: logging.Logger,
    tool_name: str,
    latency_ms: float,
    *,
    level: int = logging.INFO,
) -> None:
    """Log a successful tool call: ``outcome="success"`` + latency.

    Deliberately does NOT log the returned ``data`` (it may be large or carry
    sensitive values). Only the tool name, success outcome, and latency in
    milliseconds are recorded.
    """
    _emit(
        logger,
        level,
        "tool call success",
        {
            "event": "call_end",
            "tool": tool_name,
            "outcome": "success",
            "latency_ms": round(latency_ms, 3),
        },
    )


def log_call_error(
    logger: logging.Logger,
    tool_name: str,
    latency_ms: float,
    *,
    status: int | None = None,
    errtype: str | None = None,
    error_class: str | None = None,
    level: int = logging.ERROR,
) -> None:
    """Log a failed tool call: ``outcome="error"`` + safe error metadata + latency.

    Two shapes of failure are supported, both SAFE to log:

    * An aftermarket envelope error: pass ``status`` and ``errtype`` (both are
      safe -- they never echo submitted input). The envelope's free-text
      ``error`` message is deliberately NOT accepted here, because it could echo
      input values (Requirement 9.3).
    * Any other exception (e.g. a credential-retrieval failure): pass
      ``error_class`` (the exception's class name only -- never its message,
      which could leak).

    Fields that are ``None`` are omitted from the record. No credential value,
    token, ``Authorization`` header, or parameter value is ever logged.
    """
    fields: dict[str, Any] = {
        "event": "call_end",
        "tool": tool_name,
        "outcome": "error",
        "latency_ms": round(latency_ms, 3),
    }
    if status is not None:
        fields["status"] = status
    if errtype is not None:
        fields["errtype"] = errtype
    if error_class is not None:
        fields["error_class"] = error_class
    _emit(logger, level, "tool call error", fields)


__all__ = [
    "LOGGER_NAME",
    "REDACT_KEYS",
    "REDACTED",
    "redact",
    "RedactionFilter",
    "JsonLineFormatter",
    "get_logger",
    "configure_logging",
    "log_call_start",
    "log_call_success",
    "log_call_error",
]
