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


def register_tools(mcp: FastMCP) -> None:
    """Extension point for registering the curated MCP tool catalog.

    Intentionally a no-op for Task 1.2: the transport entrypoint is proven with
    an empty tool set. Later tasks (2.1 registers ``domain_list``; 6.1 wires the
    end-to-end call path; Milestones 2-3 add the rest of the catalog) implement
    this function by registering ToolSpec-driven tools on ``mcp`` so that
    ``tools/list`` and ``tools/call`` expose the fixed catalog. Keeping this seam
    here means later tasks plug in the registry without restructuring the
    server entrypoint.
    """
    # No tools registered yet. FastMCP still serves tools/list (empty) and
    # tools/call over the streamable-HTTP transport.
    return None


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
