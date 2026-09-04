"""Module entrypoint so ``python -m aftermarket_mcp`` starts the MCP server.

Delegates to :func:`aftermarket_mcp.server.main`, which runs the stateless
streamable-HTTP FastMCP server on the AgentCore Runtime contract
(``0.0.0.0:8000``, ``POST /mcp``).
"""

from __future__ import annotations

from aftermarket_mcp.server import main

if __name__ == "__main__":
    main()
