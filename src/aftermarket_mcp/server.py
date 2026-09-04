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

Scope note: this module owns the transport entrypoint, the tool registration
extension point, and (Task 6.1) the real non-paid ``tools/call`` execution
path that wires the registry -> aftermarket client -> envelope mapper for
``domain_list``. Input-validation breadth (Task 14), the full errtype mapping
table (Task 15), the paid-operation confirmation flow (Tasks 21-22), and
structured logging with credential redaction (Task 6.2) are implemented in
later tasks. Structured logging with credential/token redaction (Task 6.2) is
now wired around the non-paid ``client.call`` boundary via
:mod:`aftermarket_mcp.observability` (side-effect only; execution unchanged).
``register_tools`` remains the seam those later tasks plug into. Host,
port, and the MCP path default to the AgentCore contract and are overridable
via env vars for local development only.

Dependency wiring (Task 6.1): a single shared :class:`SecretsProvider` and
:class:`AftermarketClient` are constructed once per server (at
:func:`create_server`), NOT at import time and NOT at construction do they fetch
credentials -- credentials are fetched lazily inside ``AftermarketClient.call``
only when a tool is actually invoked, so importing this module and constructing
the server stay AWS-free / network-free. The secret id is sourced from the
``AFTERMARKET_SECRET_ID`` environment variable (no credential value is ever
hardcoded).
"""

from __future__ import annotations

import inspect
import os
import time
from typing import Any, Callable, Coroutine, Optional

import anyio.to_thread
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools.base import Tool

from aftermarket_mcp.client import AftermarketClient
from aftermarket_mcp.envelope import AftermarketError, map_result
from aftermarket_mcp.observability import (
    configure_logging,
    get_logger,
    log_call_error,
    log_call_start,
    log_call_success,
)
from aftermarket_mcp.registry import ToolSpec, catalog, json_schema_for
from aftermarket_mcp.secrets import SecretsProvider
from aftermarket_mcp.timestamps import enrich_timestamps

# Environment variable that supplies the AWS Secrets Manager secret id (name or
# ARN) holding the aftermarket.pl API key pair. No credential VALUE is ever read
# from the environment or hardcoded -- only the pointer to the secret. The
# SecretsProvider reads the secret lazily (first tool call), so this being unset
# does not break import or server construction; it only surfaces (as a
# credential-retrieval error) if a tool is invoked without it configured.
SECRET_ID_ENV_VAR = "AFTERMARKET_SECRET_ID"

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


# Type alias for a built tools/call handler: an async, no-arg-or-kwargs
# coroutine function whose return value FastMCP converts into the MCP tool
# result. (domain_list declares no params, so the handler currently takes
# none; later read tools add typed kwargs -- see _make_nonpaid_handler.)
ToolHandler = Callable[..., Coroutine[Any, Any, Any]]


def _make_nonpaid_handler(spec: ToolSpec, client: AftermarketClient) -> ToolHandler:
    """Build the real non-paid ``tools/call`` handler for one :class:`ToolSpec`.

    This is the Task-6.1 replacement for the previous placeholder. It implements
    the design's "Request Flow (non-paid tool)": dispatch the mapped aftermarket
    function via the shared :class:`AftermarketClient` (which fetches
    credentials from the :class:`SecretsProvider` and injects HTTP Basic auth),
    then map the returned :class:`~aftermarket_mcp.envelope.Envelope` with
    :func:`~aftermarket_mcp.envelope.map_result`.

    Envelope handling (Requirements 7.1, 1.2):

    * ``AftermarketClient.call`` already returns a normalized ``Envelope`` (not
      a raw dict), so we call :func:`map_result` on it directly -- NOT
      :func:`~aftermarket_mcp.envelope.map_raw`, which expects a raw dict. On a
      success envelope (``ok != 0``) ``map_result`` returns ``env.data``, which
      the handler returns and FastMCP surfaces as the tool result.
    * On an ``ok == 0`` envelope ``map_result`` raises
      :class:`~aftermarket_mcp.envelope.AftermarketError` (carrying
      ``status``/``errtype``/``error``). We let it propagate; FastMCP wraps it
      into an MCP tool-error result (Requirement 7.2). A
      :class:`~aftermarket_mcp.secrets.CredentialRetrievalError` raised while
      fetching credentials likewise propagates -- its message already discloses
      no credential values (Requirement 9.4) -- so it too surfaces as a tool
      error.

    Generality: the handler is built from a ``ToolSpec`` + the shared client, so
    later read tools (Tasks 16-18) reuse this exact non-paid execution path.
    Paid tools (Task 22) branch to the confirmation orchestrator instead (see
    the ``is_paid`` guard in :func:`_register_tool_spec`); this handler is only
    ever used for non-paid tools.

    Parameter passthrough is intentionally minimal here (Task 6.1): the handler
    forwards its received keyword arguments to the aftermarket function as-is.
    ``domain_list`` declares no params, so it is invoked with ``{}``. Full
    type-coercion / required-field validation is Task 14; it will slot in
    between argument receipt and the ``client.call`` below without reshaping
    this factory.

    Logging seam (Task 6.2): the ``client.call`` boundary is wrapped with
    structured, credential-redacted logging (see
    :mod:`aftermarket_mcp.observability`). The logging is strictly
    SIDE-EFFECT-ONLY: it records the tool name, sorted parameter KEYS (never
    values), the success/error outcome, the aftermarket ``status``/``errtype``
    on error (never the free-text ``error`` message, which could echo input),
    and latency in milliseconds. The execution result is IDENTICAL to Task 6.1
    -- the handler still returns ``map_result(envelope)`` on success and
    re-raises the same exceptions (:class:`AftermarketError` on an ``ok == 0``
    envelope; any other error such as
    :class:`~aftermarket_mcp.secrets.CredentialRetrievalError`) unchanged so
    FastMCP surfaces them exactly as before. Credential values, bearer tokens,
    ``Authorization`` headers, and confirmation tokens never reach any log line.
    """

    logger = get_logger()

    async def _handler(**params: Any) -> Any:
        # Structured logging around the client.call boundary. This is
        # side-effect only: it never alters the returned value or which
        # exception propagates (behavior parity with Task 6.1).
        log_call_start(logger, spec.name, params)
        started = time.perf_counter()
        try:
            # Offload the synchronous client call (network + Secrets Manager) to
            # a worker thread so the FastMCP event loop is never blocked. The
            # client fetches credentials lazily inside call(), so nothing above
            # touches AWS/network until this point. ``params`` collects only the
            # tool's declared parameters (see the synthesized signature below),
            # so it is ``{}`` for a no-param tool like ``domain_list``.
            # --- Task 6.2 logging seam: wrap this boundary (start) ---
            envelope = await anyio.to_thread.run_sync(
                lambda: client.call(spec.api_function, params)
            )
            # client.call returns an Envelope -> use map_result (NOT map_raw).
            # Success -> data is returned; ok == 0 -> AftermarketError raised
            # here and surfaced by FastMCP as an MCP tool error.
            result = map_result(envelope)
            # --- Task 6A.1 timestamp enrichment: success path ONLY ---
            # Deterministically convert known Epoch_Timestamp fields to
            # ISO-8601 UTC (``*_iso``) + human-readable (``*_formatted``)
            # Converted_Date fields ALONGSIDE the raw value, before returning
            # to Quick (Requirement 16). This applies only on a success
            # envelope (``ok != 0``); error envelopes (``ok == 0``) never reach
            # here -- map_result raised AftermarketError above -- so the error
            # path is unaffected and never enriched. domain_list returns a list
            # of dicts with embedded epoch fields, so the recursive
            # enrich_timestamps path is used (no scalar-epoch field on the
            # ToolSpec today; scalar tools are added in Task 16). Enrichment is
            # a pure transform on the successful result value; logging/behavior
            # is otherwise identical to Task 6.1/6.2.
            if envelope.ok != 0:
                result = enrich_timestamps(result)
            # --- Task 6.2 logging seam: wrap this boundary (end) ---
        except AftermarketError as exc:
            # Aftermarket envelope error: status + errtype are safe to log; the
            # free-text ``error`` message is NOT logged (it could echo input).
            # Re-raise unchanged so FastMCP surfaces the same tool error.
            latency_ms = (time.perf_counter() - started) * 1000.0
            log_call_error(
                logger,
                spec.name,
                latency_ms,
                status=exc.status,
                errtype=exc.errtype,
            )
            raise
        except Exception as exc:  # noqa: BLE001 - log class only, then re-raise
            # Any other failure (e.g. CredentialRetrievalError from the secrets
            # provider). Log the exception CLASS name only -- never its message,
            # to avoid leaking -- then re-raise unchanged so behavior matches
            # Task 6.1.
            latency_ms = (time.perf_counter() - started) * 1000.0
            log_call_error(
                logger,
                spec.name,
                latency_ms,
                error_class=type(exc).__name__,
            )
            raise

        latency_ms = (time.perf_counter() - started) * 1000.0
        # Success: log outcome + latency only; the returned data is NOT logged
        # (it may be large or sensitive).
        log_call_success(logger, spec.name, latency_ms)
        return result

    _handler.__name__ = spec.name
    _handler.__doc__ = spec.description
    # FastMCP derives its argument-validation model from the handler's SIGNATURE
    # (via inspect.signature), not from the ToolSpec-generated JSON schema we set
    # on the Tool for discovery. A bare ``**params`` handler would make FastMCP
    # model a single required ``params`` field, so we synthesize a signature
    # declaring exactly the tool's parameters as keyword-only, and collect them
    # back into ``params`` via ``**params`` at call time. Each declared param is
    # optional at this layer (default ``None``) because breadth/required-field
    # validation is Task 14; ``domain_list`` declares none, yielding an empty
    # signature identical in effect to the previous no-arg placeholder.
    _handler.__signature__ = _handler_signature(spec)  # type: ignore[attr-defined]
    return _handler


def _handler_signature(spec: ToolSpec) -> inspect.Signature:
    """Synthesize the ``inspect.Signature`` FastMCP reads for a tool's handler.

    Declares one keyword-only parameter per :class:`ParamSpec`, annotated
    ``Any`` and defaulting to ``None`` (so all are optional at the transport/
    metadata layer -- Task 14 owns required-field and type validation). The
    parameters are collected by the handler's ``**params`` at call time, so the
    aftermarket function receives exactly the declared params. A tool with no
    params (``domain_list``) yields an empty signature.
    """
    parameters = [
        inspect.Parameter(
            p.name,
            kind=inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Any,
        )
        for p in spec.params
    ]
    return inspect.Signature(parameters)


def _register_tool_spec(
    mcp: FastMCP, spec: ToolSpec, client: AftermarketClient
) -> None:
    """Register one :class:`ToolSpec` on the FastMCP server.

    Discovery (``tools/list``) is preserved exactly as before: the tool's name,
    description, and the JSON input schema generated from the ToolSpec's params
    (:func:`json_schema_for`) are exposed. Only the ``tools/call`` path changed
    from a placeholder to the real non-paid execution handler
    (:func:`_make_nonpaid_handler`).

    Paid-operation seam (Tasks 21-22): paid tools must NOT use the direct
    non-paid handler -- they route through the cost-check/confirmation
    orchestrator. That orchestrator is not implemented yet and no paid tool is
    in the catalog (``domain_list`` is not paid), so an ``is_paid`` spec here
    raises to make the missing branch explicit rather than silently executing a
    paid commit through the non-paid path.
    """
    if spec.is_paid:
        # TODO(Task 22): route paid operations through the cost-check /
        # confirmation orchestrator (two-step preview -> confirm) instead of
        # the direct non-paid handler. No paid tool exists in the catalog yet.
        raise NotImplementedError(
            f"Paid tool '{spec.name}' cannot be registered yet: the "
            "confirmation orchestrator (Task 22) is not implemented."
        )

    handler = _make_nonpaid_handler(spec, client)
    # Build the internal Tool via from_function (giving us valid fn_metadata),
    # then override the generated parameters with the ToolSpec-derived JSON
    # schema so tools/list reflects the design's schema, not the handler's
    # signature.
    tool = Tool.from_function(handler, name=spec.name, description=spec.description)
    tool = tool.model_copy(update={"parameters": json_schema_for(spec)})
    mcp._tool_manager._tools[spec.name] = tool


def register_tools(mcp: FastMCP, client: AftermarketClient) -> None:
    """Register the curated MCP tool catalog on the server.

    Registers every :class:`ToolSpec` in the registry
    :func:`~aftermarket_mcp.registry.catalog` (currently just ``domain_list``)
    so ``tools/list`` exposes each tool's name, description, and generated JSON
    input schema (Requirements 1.1, 1.3, 14.3, 15.1). The set is fixed for the
    duration of a Quick registration; extending it means adding ToolSpec
    entries to the registry's ``CATALOG`` and redeploying (Requirement 15.1).

    Task 6.1: each non-paid tool's ``tools/call`` handler now performs the real
    registry -> aftermarket client -> envelope mapper path
    (:func:`_make_nonpaid_handler`) using the shared ``client``, replacing the
    previous placeholder. Discovery wiring is unchanged.

    Args:
        mcp: The FastMCP server to register tools on.
        client: The shared :class:`AftermarketClient` every non-paid handler
            dispatches through (constructed once in :func:`create_server`).
    """
    for spec in catalog():
        _register_tool_spec(mcp, spec, client)


def _secret_id() -> str:
    """Resolve the Secrets Manager secret id from ``AFTERMARKET_SECRET_ID``.

    Returns the raw env value (name or ARN). Defaults to an empty string when
    unset so that constructing the server never fails at import/creation time
    for AWS-free environments (local dev, discovery-only use, tests). An empty
    or wrong id only manifests -- as a credential-retrieval error surfaced to
    Quick -- when a tool is actually invoked and the ``SecretsProvider`` tries
    to fetch. No credential value is ever sourced here, only the pointer.
    """
    return os.environ.get(SECRET_ID_ENV_VAR, "")


def _region_name() -> Optional[str]:
    """Resolve the AWS region for the Secrets Manager client.

    Reads ``AWS_REGION`` first, then ``AWS_DEFAULT_REGION`` as a fallback, so the
    region works regardless of which of the two environment variables is set
    (botocore only reads ``AWS_DEFAULT_REGION`` from the environment, while the
    AWS CLI and many setups export ``AWS_REGION``). Returns ``None`` when neither
    is set, in which case the SecretsProvider falls back to boto3's default
    resolution chain (shared config/profile). Passing the region explicitly to
    the provider also matches how the CloudFormation deployment injects config
    via environment variables.
    """
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    return region or None


def build_client() -> AftermarketClient:
    """Construct the shared secrets provider + aftermarket client (no fetch).

    Builds a single :class:`SecretsProvider` (pointed at the
    ``AFTERMARKET_SECRET_ID`` secret, in the region resolved by
    :func:`_region_name`) and wraps it in a single :class:`AftermarketClient`.
    Neither construction touches AWS or the network: the ``SecretsProvider``
    builds its boto3 client lazily and fetches credentials only on the first
    ``get()`` (i.e. the first tool call). This keeps import and
    :func:`create_server` AWS-free / network-free.
    """
    secrets = SecretsProvider(secret_id=_secret_id(), region_name=_region_name())
    return AftermarketClient(secrets)


def create_server(client: Optional[AftermarketClient] = None) -> FastMCP:
    """Construct the stateless streamable-HTTP FastMCP server.

    Configures the AgentCore Runtime contract: stateless streamable HTTP bound
    to ``0.0.0.0:8000`` serving ``POST /mcp``. Constructs a single shared
    :class:`AftermarketClient` (via :func:`build_client`) and registers the
    curated tool catalog against it via :func:`register_tools`, so each
    non-paid tool executes the real registry -> client -> envelope-mapper path
    on invocation.

    Credentials are NOT fetched here: the shared client's ``SecretsProvider``
    reads the secret lazily on the first tool call, so ``create_server`` stays
    AWS-free / network-free and safe to call at import-adjacent time.

    Args:
        client: Optional pre-built client to inject (chiefly for tests, e.g. a
            fake or a client with a stubbed ``call``). When omitted, a real
            shared client is built from the environment-configured secret id.
    """
    # Configure structured, credential-redacted logging on the PACKAGE logger
    # only (never the root logger), so tool-call logs are emitted as JSON lines
    # to stdout for AgentCore/CloudWatch. This touches no AWS/network and is
    # idempotent, so create_server stays import-safe / AWS-free. Logging is not
    # configured at import time -- only here (an explicit entry point).
    configure_logging()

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

    if client is None:
        client = build_client()
    register_tools(mcp, client)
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
