"""FastMCP stateless streamable-HTTP server entrypoint (Task 1.2).

This module builds and runs the Aftermarket Quick MCP server transport layer,
following the AWS Bedrock AgentCore Runtime container contract:

    - listens on host ``0.0.0.0`` and port ``8000``,
    - serves the MCP endpoint at ``POST /mcp``,
    - runs in **stateless** streamable-HTTP mode (``stateless_http=True``).

AgentCore Runtime requires stateless streamable-HTTP MCP servers; the platform
provides session isolation and automatically adds the ``Mcp-Session-Id`` header
for connection continuity, so no server-side session state is kept here. This
matches the design's "Technology Stack", "Hosting Decision", and "MCP Transport
Layer" sections (Requirements 12.1, 12.2, 14.3, 15.1).

Scope note: this module owns only the transport entrypoint plus the tool
registration extension point. The curated tool catalog, the aftermarket client,
Secrets Manager integration, input validation, and the confirmation flow are
implemented in later tasks. ``register_tools`` is the seam those tasks
(2.1 / 6.1) plug into without restructuring this entrypoint. Host, port, and
the MCP path default to the AgentCore contract and are overridable via env vars
for local development only.
"""

from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools.base import Tool

from aftermarket_mcp.registry import ToolSpec, catalog, json_schema_for

# AgentCore Runtime container contract defaults. These are the values AgentCore
# Runtime expects (0.0.0.0:8000, POST /mcp); they are overridable via env vars
# purely to ease local development and testing.
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000
DEFAULT_MCP_PATH = "/mcp"

# streamable-HTTP is the remote transport mandated by the design (not SSE, not
# stdio). AgentCore Runtime hosts the server as a container speaking this
# transport.
TRANSPORT = "streamable-http"


def _host() -> str:
    """Resolve the bind host, defaulting to the AgentCore contract (0.0.0.0)."""
    return os.environ.get("MCP_HOST", DEFAULT_HOST)


def _port() -> int:
    """Resolve the bind port, defaulting to the AgentCore contract (8000)."""
    raw = os.environ.get("MCP_PORT")
    if raw is None or raw.strip() == "":
        return DEFAULT_PORT
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(
            f"MCP_PORT must be an integer, got {raw!r}"
        ) from exc


def _mcp_path() -> str:
    """Resolve the MCP endpoint path, defaulting to the AgentCore contract (/mcp)."""
    path = os.environ.get("MCP_PATH", DEFAULT_MCP_PATH)
    # FastMCP expects a leading slash on the streamable-HTTP path.
    if not path.startswith("/"):
        path = "/" + path
    return path


# Placeholder sentinel message returned by tools/call until Task 6 wires the
# real registry -> client -> mapper path. Kept distinctive so it is obvious the
# outbound call is intentionally not yet implemented.
_NOT_WIRED_MESSAGE = (
    "Tool '{name}' (aftermarket function '{api_function}') is registered for "
    "discovery but its execution is not yet implemented. The registry -> "
    "aftermarket client -> envelope mapper path is wired in a later task "
    "(Task 6). No outbound call to aftermarket.pl was made."
)


def _make_placeholder_handler(spec: ToolSpec):
    """Build a Task-6 placeholder ``tools/call`` handler for one tool.

    The handler takes no declared parameters and raises immediately, so no
    outbound aftermarket call is attempted. FastMCP surfaces the raised error
    as a clear MCP tool error. Task 6 replaces this with the real
    validate -> client -> envelope-map path; the tool's discovery metadata
    (name, description, generated input schema) is unaffected because that is
    set independently from the ToolSpec below.
    """

    # No return annotation on purpose: it keeps FastMCP from deriving an
    # output schema from this placeholder (the real output shape is defined by
    # the envelope mapper in Task 6, not by this stub).
    async def _handler():
        # NotImplementedError message is wrapped by FastMCP into an MCP tool
        # error result, clearly signalling "not yet wired (Task 6)".
        raise NotImplementedError(
            _NOT_WIRED_MESSAGE.format(name=spec.name, api_function=spec.api_function)
        )

    _handler.__name__ = spec.name
    _handler.__doc__ = spec.description
    return _handler


def _register_tool_spec(mcp: FastMCP, spec: ToolSpec) -> None:
    """Register one :class:`ToolSpec` on the FastMCP server.

    Discovery (``tools/list``) is made fully correct here: the tool's name,
    description, and the JSON input schema generated from the ToolSpec's params
    (:func:`json_schema_for`) are exposed. ``tools/call`` is a deliberate
    Task-6 placeholder that raises a clear "not yet implemented" error rather
    than making a real API call, keeping the seam clean for Task 6 to swap in
    the registry -> client -> mapper path.
    """
    handler = _make_placeholder_handler(spec)
    # Build the internal Tool via from_function (giving us valid fn_metadata),
    # then override the generated parameters with the ToolSpec-derived JSON
    # schema so tools/list reflects the design's schema, not the placeholder's
    # (empty) signature.
    tool = Tool.from_function(handler, name=spec.name, description=spec.description)
    tool = tool.model_copy(update={"parameters": json_schema_for(spec)})
    mcp._tool_manager._tools[spec.name] = tool


def register_tools(mcp: FastMCP) -> None:
    """Register the curated MCP tool catalog on the server.

    Task 2.1: registers every :class:`ToolSpec` in the registry
    :func:`~aftermarket_mcp.registry.catalog` (currently just ``domain_list``)
    so ``tools/list`` exposes each tool's name, description, and generated JSON
    input schema (Requirements 1.1, 1.3, 14.3, 15.1). The set is fixed for the
    duration of a Quick registration; extending it means adding ToolSpec
    entries to the registry's ``CATALOG`` and redeploying (Requirement 15.1).

    ``tools/call`` handlers are Task-6 placeholders (see
    :func:`_make_placeholder_handler`): they raise a clear "not yet
    implemented" error instead of performing a real outbound call. Task 6
    replaces the placeholder with the registry -> aftermarket client ->
    envelope mapper path without touching this discovery wiring.
    """
    for spec in catalog():
        _register_tool_spec(mcp, spec)


def create_server() -> FastMCP:
    """Construct the stateless streamable-HTTP FastMCP server.

    Configures the AgentCore Runtime contract: stateless streamable HTTP bound
    to ``0.0.0.0:8000`` serving ``POST /mcp``. Registers the (currently empty)
    tool catalog via :func:`register_tools`.
    """
    mcp = FastMCP(
        name="aftermarket-mcp",
        host=_host(),
        port=_port(),
        # AgentCore Runtime requires stateless streamable-HTTP servers; the
        # platform supplies session continuity via the Mcp-Session-Id header.
        stateless_http=True,
        # Return plain JSON responses rather than holding an SSE stream open;
        # appropriate for the stateless request/response tool calls here.
        json_response=True,
    )
    # Serve the MCP endpoint at POST /mcp (AgentCore contract / FastMCP default).
    mcp.settings.streamable_http_path = _mcp_path()

    register_tools(mcp)
    return mcp


def main() -> None:
    """Run the MCP server over stateless streamable HTTP.

    Entry point for ``python -m aftermarket_mcp``. Serves ``POST /mcp`` on
    ``0.0.0.0:8000`` (overridable via ``MCP_HOST`` / ``MCP_PORT`` / ``MCP_PATH``).
    """
    mcp = create_server()
    mcp.run(transport=TRANSPORT)


if __name__ == "__main__":
    main()
