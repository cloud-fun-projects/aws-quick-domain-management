"""Deterministic timestamp enrichment (Task 6A.1).

The Aftermarket_API returns time-valued fields as Unix epoch integers
(Epoch_Timestamp) -- e.g. the scalar epoch from ``/domain/expires``,
``/domain/created``, ``/future/expires``, ``/future/created``, and
``/time/get``, plus epoch fields embedded inside ``/domain/get`` and
``/domain/list`` style responses. During live agent testing a smaller model
hallucinated wrong human dates from raw epochs while a larger model was
correct; to make date handling reliable for Quick automation, the server
converts epochs **deterministically server-side** rather than relying on the
agent to compute them (Requirement 16).

What this module does (design's "Timestamp Enrichment" section):

* :func:`enrich_timestamps` recursively walks a successful result's ``data``
  and, for each recognized epoch field, adds Converted_Date fields **alongside**
  the raw value (it never replaces the raw epoch). For a field ``expires`` it
  adds ``expires_iso`` (ISO-8601 UTC ending in ``Z`` -- Requirement 16.1) and
  ``expires_formatted`` (a human-readable UTC string -- Requirement 16.2). The
  raw ``expires`` epoch is preserved unchanged (Requirement 16.3).
* :func:`enrich_scalar_epoch` handles tools whose ``data`` is a bare epoch
  scalar (e.g. ``/domain/expires``): it wraps the scalar into an object carrying
  the raw value plus the two converted fields. Provided for Milestone 2 scalar
  tools; ``domain_list`` does not use it.

Determinism (Requirement 16.7): conversion uses
``datetime.fromtimestamp(epoch, tz=timezone.utc)``, so output is locale- and
timezone-independent and reproducible on any host. The ISO value is emitted via
``.isoformat()`` normalized to end in ``Z``; the formatted string is a fixed
``strftime`` pattern in UTC.

Robustness (Requirement 16.6): if a value is missing, ``None``, an empty
string, a bool, or not integer-parseable as an epoch, enrichment leaves the raw
value unchanged and emits **no** converted field for it (no fabricated dates).

Known-field set (Requirement 16.4): :data:`EPOCH_FIELDS` is the single,
configurable, case-insensitive source of truth for recognized epoch field
names. It is the one place to extend as more timestamp-returning tools are
added; nothing else needs to change.

This module has no credential or logging concerns: it is a pure, deterministic
data transform applied only to successful tool results.

Requirements: 16.1, 16.2, 16.3, 16.4, 16.6, 16.7.
"""

from __future__ import annotations

import datetime
from datetime import timezone
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Single source of truth: recognized epoch field names (case-insensitive).
#
# Matched case-insensitively against dict keys (and used by the scalar helper).
# This set is intentionally the ONLY place to extend when new
# timestamp-returning tools are added (Requirement 16.4). It includes at least
# the epochs returned by /domain/expires, /domain/created, /future/expires,
# /future/created, and /time/get, plus embedded epoch fields in /domain/get and
# /domain/list style responses (field names such as ``expires``, ``created``,
# ``expire``, ``expiration``). ``time`` covers the scalar epoch from
# ``/time/get``; ``date`` and the ``expiration_*``/``expiry`` variants cover
# common embedded field spellings.
# ---------------------------------------------------------------------------
EPOCH_FIELDS: frozenset[str] = frozenset(
    {
        # Confirmed present in live /domain/list domain objects (real API
        # names): added = registration time, expires = expiry, deletion =
        # purge date if not renewed, time = record timestamp.
        "added",
        "expires",
        "deletion",
        "time",
        # Retained for other timestamp-returning tools (/domain/created,
        # /future/expires, /future/created) and common embedded field spellings.
        # Note: the API uses "added", not "created", for the /domain/list
        # registration field; "created" here is for the scalar /domain/created
        # and /future/* tools. Non-epoch numerics (autorenewDays, contactId,
        # length, counts, money) are deliberately excluded so they are never
        # mis-converted.
        "created",
        "expire",
        "expiration",
        "date",
        "expiration_date",
        "expiry",
    }
)

# Fixed, locale-independent UTC format for the human-readable Converted_Date.
_FORMATTED_PATTERN = "%Y-%m-%d %H:%M:%S UTC"


def _to_converted(value: Any) -> Optional[tuple[str, str]]:
    """Convert an integer-parseable epoch into ``(iso, formatted)``.

    Returns a 2-tuple ``(iso, formatted)`` on success, or ``None`` when the
    value is not a valid Epoch_Timestamp (Requirement 16.6). ``iso`` is an
    ISO-8601 UTC date-time ending in ``Z`` (Requirement 16.1); ``formatted`` is
    a fixed human-readable UTC string (Requirement 16.2).

    Rejection rules (no fabricated dates):

    * ``None`` and empty string -> ``None`` (missing / null).
    * ``bool`` -> ``None``. ``bool`` is an ``int`` subclass, but ``True``/
      ``False`` are flags, not epochs, so they are explicitly guarded out.
    * Non-integer-parseable values (e.g. ``"abc"``, ``1.25``-as-text, objects)
      -> ``None``.

    Conversion is deterministic UTC (Requirement 16.7):
    ``datetime.fromtimestamp(epoch, tz=timezone.utc)``.
    """
    # Explicitly reject booleans: bool is a subclass of int, but True/False are
    # not epochs and must never be treated as timestamps.
    if isinstance(value, bool):
        return None
    # Reject None and empty/blank strings up front (missing/null -> no date).
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    try:
        epoch = int(value)
    except (TypeError, ValueError):
        return None
    try:
        dt = datetime.datetime.fromtimestamp(epoch, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        # Out-of-range epoch values cannot be represented; treat as non-epoch
        # rather than fabricating a date.
        return None
    iso = dt.isoformat().replace("+00:00", "Z")
    formatted = dt.strftime(_FORMATTED_PATTERN)
    return iso, formatted


def enrich_timestamps(data: Any, fields: "frozenset[str] | set[str]" = EPOCH_FIELDS) -> Any:
    """Recursively add Converted_Date fields alongside known epoch fields.

    Walks ``data`` and, for every dict key whose lowercased name is in
    ``fields`` AND whose value converts to an epoch, adds ``<key>_iso`` and
    ``<key>_formatted`` **alongside** the raw key (the raw value is never
    replaced -- Requirement 16.3). Keys not in ``fields`` are recursed into so
    embedded epochs anywhere in the structure are converted (Requirement 16.4).

    Shapes handled:

    * ``dict`` -> a shallow copy is returned with converted fields added and
      non-matching values recursed into.
    * ``list`` -> each element is enriched.
    * scalars / other objects -> returned unchanged.

    Robustness (Requirement 16.6): missing / ``None`` / empty / bool /
    non-integer values yield no converted field. Idempotence: if a ``<key>_iso``
    already exists in the dict it is not re-added (avoids double-adding on
    re-enrichment).

    Determinism (Requirement 16.7): all conversion is UTC-based via
    :func:`_to_converted`.
    """
    lower = {f.lower() for f in fields}

    if isinstance(data, dict):
        out = dict(data)
        for key, val in data.items():
            key_lower = key.lower() if isinstance(key, str) else key
            if isinstance(key, str) and key_lower in lower:
                conv = _to_converted(val)
                if conv is not None:
                    iso_key = f"{key}_iso"
                    fmt_key = f"{key}_formatted"
                    # Do not double-add if a converted field already exists.
                    if iso_key not in out:
                        out[iso_key] = conv[0]
                    if fmt_key not in out:
                        out[fmt_key] = conv[1]
                # Missing/null/non-epoch -> leave raw value unchanged, add nothing.
            else:
                # Recurse into non-epoch keys so nested epochs are converted.
                out[key] = enrich_timestamps(val, fields)
        return out

    if isinstance(data, list):
        return [enrich_timestamps(item, fields) for item in data]

    # Bare scalar / non-container at this level: unchanged (scalar-epoch tools
    # use enrich_scalar_epoch, which names the field explicitly).
    return data


def enrich_scalar_epoch(
    data: Any,
    field_name: str,
    fields: "frozenset[str] | set[str]" = EPOCH_FIELDS,
) -> Any:
    """Wrap a bare epoch scalar with Converted_Date fields.

    For tools whose ``data`` is a bare Epoch_Timestamp scalar (e.g.
    ``/domain/expires`` returns just the epoch). When ``field_name`` is a known
    epoch field (case-insensitive) and ``data`` converts, returns::

        {field_name: data,
         field_name + "_iso": iso,
         field_name + "_formatted": formatted}

    preserving the raw value under ``field_name`` (Requirement 16.3). Otherwise
    -- unknown field or non-epoch value (missing/null/non-integer/bool) --
    returns ``data`` unchanged with no fabricated date (Requirement 16.6).

    Provided for Milestone 2 scalar tools (``domain_expires``,
    ``domain_created``, ``future/*``, ``time/get``). ``domain_list`` does not
    use it (its data is a list of dicts handled by :func:`enrich_timestamps`).
    """
    lower = {f.lower() for f in fields}
    if field_name.lower() in lower:
        conv = _to_converted(data)
        if conv is not None:
            iso, formatted = conv
            return {
                field_name: data,
                f"{field_name}_iso": iso,
                f"{field_name}_formatted": formatted,
            }
    return data
