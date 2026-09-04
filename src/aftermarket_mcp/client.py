"""Aftermarket API Client with HTTP Basic-auth injection (Task 4.1).

This module implements the "Aftermarket API Client with Basic-Auth Injection"
component from the design. It exposes a single internal interface --
:meth:`AftermarketClient.call` -- that returns a normalized
:class:`~aftermarket_mcp.envelope.Envelope` regardless of whether the request
was dispatched through the official ``aftermarketpl`` library or through the
built-in raw-HTTP fallback. The rest of the server is therefore unaffected by
which path executes.

Basic-auth injection (Requirement 10.1): on every call the client fetches the
current credentials from the injected secrets provider and uses the public
value as the HTTP Basic login (username) and the secret value as the password
-- both on the library path (``aftermarketpl.Client(public, secret)``) and on
the raw-HTTP fallback (an ``Authorization: Basic base64(public:secret)`` header
built here). Requests always target the base URL
``https://json.aftermarket.pl/`` with the mapped function name appended
(Requirement 10.2). Supports the tool-execution data path (Requirement 1.2).

Scope (Task 4.1): this module provides only a minimal ``Envelope`` (in
:mod:`aftermarket_mcp.envelope`) and the client. It does NOT implement the
SecretsProvider (Task 3.1), the success/error mapper (Task 5), the full
errtype/status mapping table (Task 15), or wiring into the server /
tool-execution path (Task 6). It also does NOT implement retry-on-auth-failure
or secrets-cache invalidation (a Task 15 / Secrets-integration concern) -- but
the fallback decision and credential handling are structured so those can be
layered on later without reshaping this class.

Assumption about the library's return shape
-------------------------------------------
The official ``aftermarketpl`` library's ``Client.send(path, params)`` returns
ONLY the envelope's ``data`` field (not the full envelope), and it raises on
any transport/HTTP error and whenever the envelope ``status >= 400`` (its
default ``reject`` re-raises). It therefore cannot surface a full error
envelope. Given that, the library path here treats a successful ``send`` return
as the ``data`` of a success envelope and normalizes it to
``Envelope(ok=1, status=0, error="", data=<returned>, errtype="")``. Any
exception from the library is treated as a fallback trigger, so error envelopes
(``ok == 0``) are recovered by the raw-HTTP fallback, which parses the complete
uniform JSON envelope directly.

Credential safety (Requirement 9.3 spirit): credential values are never placed
into exception messages or logs by this module.
"""

from __future__ import annotations

import base64
import json
import urllib.request
from typing import Any, Optional, Protocol, runtime_checkable


# --- Minimal structural interfaces (duck typing via Protocol) --------------
#
# Task 3.1 (SecretsProvider) is implemented in parallel. To avoid a hard import
# / cycle and to keep this module composable, we depend only on the minimal
# structural shape we need: a provider with ``get()`` returning a credentials
# object exposing ``.public`` and ``.secret`` string attributes. The concrete
# ``SecretsProvider`` / ``Credentials`` from Task 3.1 satisfy these structurally
# without importing them here; they compose at Task 6.


@runtime_checkable
class CredentialsLike(Protocol):
    """Structural type for a credentials value (public + secret)."""

    @property
    def public(self) -> str: ...

    @property
    def secret(self) -> str: ...


@runtime_checkable
class SecretsProviderLike(Protocol):
    """Structural type for a secrets provider: ``get()`` -> credentials."""

    def get(self) -> CredentialsLike: ...


class AftermarketClient:
    """Client for the aftermarket.pl REST API with Basic-auth injection.

    On each :meth:`call` the client fetches credentials from the injected
    secrets provider (never at construction time), then attempts the official
    ``aftermarketpl`` library first and falls back to a direct raw-HTTPS
    request for any function the library cannot handle. Both paths return a
    normalized :class:`~aftermarket_mcp.envelope.Envelope`.

    Args:
        secrets: A secrets provider satisfying :class:`SecretsProviderLike`
            (has ``get()`` returning a credentials value with ``.public`` and
            ``.secret``). Stored only; no credentials are fetched at init.
    """

    #: Base URL for all aftermarket.pl function calls (Requirement 10.2). The
    #: mapped function name is appended to this (its leading slash stripped).
    BASE_URL = "https://json.aftermarket.pl/"

    def __init__(self, secrets: SecretsProviderLike) -> None:
        # Store the provider; do NOT call .get() here -- credentials are
        # fetched lazily on each call so construction (and module import) never
        # touches the network or requires credentials.
        self._secrets = secrets

    # -- public interface ---------------------------------------------------

    def call(self, api_function: str, params: Optional[dict] = None) -> "Envelope":
        """Call an aftermarket function and return a normalized envelope.

        Args:
            api_function: The mapped aftermarket function path, e.g.
                ``"/domain/list"``. A leading slash is optional.
            params: Optional function parameters. ``None`` is treated as ``{}``.

        Returns:
            A normalized :class:`~aftermarket_mcp.envelope.Envelope`. Callers
            cannot tell whether the library path or the raw-HTTP fallback ran.

        The credentials are fetched from the secrets provider on entry
        (Requirement 10.1) and are never included in any exception this method
        raises (Requirement 9.3 spirit).
        """
        # Import lazily so importing this module never imports the envelope
        # value type's consumers early, and to keep the import graph flat.
        from aftermarket_mcp.envelope import Envelope

        request_params = params or {}
        creds = self._secrets.get()  # public + secret; fetched per call

        try:
            raw_data = self._library_send(creds, api_function, request_params)
        except Exception as exc:  # noqa: BLE001 - see _should_fallback rationale
            # The library raises on transport errors, on APIException, and on
            # any envelope status >= 400 (it re-raises via its default reject).
            # Because a raised library error discards the envelope, we recover
            # by taking the raw-HTTP fallback, which reconstructs the FULL
            # envelope (including ok == 0 error envelopes) directly.
            if not self._should_fallback(exc):
                # Re-raise without embedding credential values (Requirement
                # 9.3 spirit). ``exc`` text comes from the library/urllib and
                # does not contain credentials.
                raise
            raw = self._raw_send(creds, api_function, request_params)
            return Envelope.from_raw(raw)

        # Library success path: ``send`` returned only the ``data`` field.
        # Normalize to a success envelope (see module docstring assumption).
        return Envelope(ok=1, status=0, error="", data=raw_data, errtype="")

    # -- library path -------------------------------------------------------

    def _library_send(
        self, creds: CredentialsLike, api_function: str, params: dict
    ) -> Any:
        """Dispatch via the official ``aftermarketpl`` library.

        Constructs ``aftermarketpl.Client(public, secret)`` (Basic-auth: public
        = login, secret = password) and calls ``.send(api_function, params)``.
        Returns whatever the library returns (its ``data`` field). Raises on
        any library/transport error, which the caller treats as a fallback
        trigger.
        """
        import aftermarketpl

        client = aftermarketpl.Client(creds.public, creds.secret)
        return client.send(api_function, params)

    def _should_fallback(self, exc: Exception) -> bool:
        """Decide whether a library exception should trigger the raw fallback.

        The library is ~7 years old and may not cover every function; it also
        raises (discarding the envelope) on transport errors, on its
        ``APIException`` (envelope ``status >= 400``), and on shape problems
        such as ``AttributeError`` / ``NotImplementedError`` / ``KeyError``.
        In all of these cases the raw-HTTP fallback can either handle the
        function directly or reconstruct the full error envelope, so we fall
        back broadly. Kept as a single, documented decision point so a future
        task can narrow it (e.g. to avoid falling back on genuine auth
        failures once retry-on-auth is added) without touching :meth:`call`.
        """
        # Broad by design: every library failure is recoverable via raw HTTP.
        # Documented explicitly rather than silently catching in ``call``.
        return True

    # -- raw-HTTP fallback --------------------------------------------------

    def _raw_send(
        self, creds: CredentialsLike, api_function: str, params: dict
    ) -> dict:
        """Issue a direct raw-HTTPS request and return the parsed JSON dict.

        Used when the library cannot handle a function. Per the aftermarket API
        docs, sends an HTTP POST to ``BASE_URL + <function>`` with:

        * HTTP Basic auth built here (``Authorization: Basic base64(public:secret)``;
          public = login/username, secret = password) -- Requirement 10.1;
        * ``params`` serialized as a JSON body with
          ``Content-Type: application/json`` (the docs explicitly support JSON
          bodies when this header is set);

        and parses the uniform JSON envelope from the response. Uses only the
        Python standard library (``urllib``) to avoid adding a third-party HTTP
        dependency; no new dependencies are introduced by this fallback.
        """
        url = self.BASE_URL + api_function.lstrip("/")
        body = json.dumps(params).encode("utf-8")

        # Build the Basic-auth header ourselves so the fallback does not depend
        # on any third-party auth helper. Never logged (Requirement 9.3).
        token = base64.b64encode(
            f"{creds.public}:{creds.secret}".encode("utf-8")
        ).decode("ascii")

        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Basic {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )

        # ``urlopen`` reads the response body; the uniform envelope is returned
        # for both success and error responses by the API, so we parse it and
        # let Envelope.from_raw normalize. We deliberately do NOT include any
        # credential material in errors raised from here.
        with urllib.request.urlopen(request) as response:  # noqa: S310 - fixed https base URL
            payload = response.read()

        parsed = json.loads(payload.decode("utf-8"))
        if not isinstance(parsed, dict):
            # Tolerate a non-dict body by wrapping it as the envelope's data.
            return {"ok": 1, "status": 0, "error": "", "data": parsed, "errtype": ""}
        return parsed


# Re-export for type checkers / readers; the actual class lives in
# aftermarket_mcp.envelope to keep it extensible by Tasks 5 and 15.
from aftermarket_mcp.envelope import Envelope  # noqa: E402  (bottom import avoids cycle)

__all__ = [
    "AftermarketClient",
    "Envelope",
    "CredentialsLike",
    "SecretsProviderLike",
]
