"""Tool Registry and JSON-Schema generation (Task 2.1).

This module is the single source of truth for the curated, static set of MCP
tools the server exposes to Amazon Quick. Each tool is declared as an immutable
descriptor (:class:`ToolSpec`) built from parameter descriptors
(:class:`ParamSpec`); JSON input schemas for MCP ``tools/list`` (discovery) are
generated from those descriptors by :func:`json_schema_for`.

Design mapping ("Tool Registry and JSON-Schema Generation" and "Curated Tool
Catalog (MVP)"): the dataclass shapes here match the design exactly so later
tasks (Milestones 2-3, tasks 16-18 and 23-24) add tools by appending entries to
:data:`CATALOG` without refactoring. Keeping the descriptors static keeps the
tool list constant for the duration of a Quick registration (Requirement 15.1):
changing the catalog requires a redeploy and an administrator reconnect / MCP
synchronization in Quick.

Scope note (Task 2.1): only ``domain_list`` (mapped to ``/domain/list``) is
registered. The aftermarket client, Secrets Manager integration, the envelope
mapper, input-validation breadth, and the paid-operation confirmation flow are
implemented in later tasks. The ``ParamType`` values here mirror the five
documented aftermarket data types (boolean, integer, float, string, array of
strings).

Requirements: 1.1, 1.3, 14.3, 15.1.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class ParamType(Enum):
    """Documented aftermarket.pl parameter data types.

    These mirror the five data types described in the aftermarket API docs
    ("Parameters and return values"): boolean, integer, float, string, and an
    array of strings (a delimited string). Each maps to a JSON Schema fragment
    in :func:`json_schema_for` (Requirement 1.3 / 14.3).
    """

    BOOLEAN = "boolean"
    INTEGER = "integer"
    FLOAT = "float"
    STRING = "string"
    ARRAY_OF_STRINGS = "array_of_strings"


@dataclass(frozen=True)
class ParamSpec:
    """Descriptor for a single MCP tool parameter.

    Attributes:
        name: Parameter name as exposed in the tool's JSON schema and passed to
            the mapped aftermarket function.
        type: The documented aftermarket data type (see :class:`ParamType`).
        required: Whether the parameter must be present on invocation.
        description: Human-readable description surfaced in the JSON schema.
    """

    name: str
    type: ParamType
    required: bool
    description: str


@dataclass(frozen=True)
class ToolSpec:
    """Static descriptor for one curated MCP tool.

    A ``ToolSpec`` maps a single MCP tool (as seen by Quick) to exactly one
    aftermarket API function, and is the single source of truth for both
    discovery (``tools/list``) and, in later tasks, parameter validation and
    dispatch.

    Attributes:
        name: MCP tool name, e.g. ``"domain_list"``.
        api_function: Mapped aftermarket function, e.g. ``"/domain/list"``.
        description: Human-readable description surfaced in ``tools/list``.
        params: Ordered tuple of parameter descriptors.
        is_paid: ``True`` for Paid_Operations (money-spending writes). Drives
            the cost-check-before-commit flow implemented in a later task.
        check_function: Optional ``/check/*`` cost-preview function used to
            surface the projected cost of the paid operation.
    """

    name: str
    api_function: str
    description: str
    params: tuple[ParamSpec, ...]
    is_paid: bool = False
    check_function: Optional[str] = None


# ParamType -> JSON Schema fragment. The aftermarket "array of strings" type is
# a delimited string on the wire, but for discovery/validation we model it as a
# JSON array of strings (the transport-level delimiter handling belongs to the
# input validator in a later task, per Requirement 13.4).
def _json_type(param: ParamSpec) -> dict[str, Any]:
    """Map a :class:`ParamSpec` to its JSON Schema fragment (incl. description)."""
    if param.type is ParamType.BOOLEAN:
        fragment: dict[str, Any] = {"type": "boolean"}
    elif param.type is ParamType.INTEGER:
        fragment = {"type": "integer"}
    elif param.type is ParamType.FLOAT:
        # aftermarket "float" -> JSON Schema "number" (accepts integers too).
        fragment = {"type": "number"}
    elif param.type is ParamType.STRING:
        fragment = {"type": "string"}
    elif param.type is ParamType.ARRAY_OF_STRINGS:
        fragment = {"type": "array", "items": {"type": "string"}}
    else:  # pragma: no cover - exhaustive over the enum
        raise ValueError(f"Unsupported ParamType: {param.type!r}")
    fragment["description"] = param.description
    return fragment


def json_schema_for(tool: ToolSpec) -> dict[str, Any]:
    """Generate the JSON Schema (input schema) for an MCP tool from its params.

    Produces a JSON Schema object of the form::

        {"type": "object", "properties": {...}, "required": [...]}

    Each parameter contributes a property keyed by its name, with the JSON
    Schema fragment for its data type plus its description. ``"required"`` is
    only included when at least one parameter is required, so tools with no
    required params emit a schema with no ``"required"`` key (Requirement 1.3 /
    14.3).
    """
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in tool.params:
        properties[param.name] = _json_type(param)
        if param.required:
            required.append(param.name)
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


# ---------------------------------------------------------------------------
# Curated Tool Catalog (MVP)
#
# Task 2.1 registers only ``domain_list``. Later tasks append the rest of the
# catalog from the design's "Curated Tool Catalog (MVP)" table to CATALOG below.
# ---------------------------------------------------------------------------

# /domain/list — "returns the list of domains on user account" (aftermarket API
# docs). The docs describe the function but do not enumerate required input
# parameters for it, and per Task 2.1 we do NOT invent required params. The
# aftermarket list functions are safe to call with no arguments (returning the
# account's domains), so ``domain_list`` is registered with no parameters. When
# the concrete list filters/pagination are confirmed from the aftermarket docs
# in a later task, they can be added here as OPTIONAL ParamSpec entries without
# changing the tool's identity.
DOMAIN_LIST = ToolSpec(
    name="domain_list",
    api_function="/domain/list",
    description=(
        "List the domains on the authenticated aftermarket.pl account. "
        "Read-only; incurs no cost. Returns the account's domain list. "
        "For any expiry or created dates, use the server-provided converted "
        "date fields (the ISO-8601 UTC '*_iso' and human-readable "
        "'*_formatted' fields); do not compute or infer dates from the raw "
        "epoch/timestamp integers."
    ),
    params=(),
    is_paid=False,
    check_function=None,
)


# The fixed catalog exposed to Quick. Kept as a tuple so it is immutable at the
# module level; later tasks extend it by adding ToolSpec entries here.
CATALOG: tuple[ToolSpec, ...] = (DOMAIN_LIST,)


def catalog() -> tuple[ToolSpec, ...]:
    """Return the fixed, ordered tuple of curated tool descriptors."""
    return CATALOG
