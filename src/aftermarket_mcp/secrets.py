"""AWS Secrets Manager integration for the aftermarket.pl API credentials (Task 3.1).

This module owns the server-side handling of the single shared aftermarket.pl
API key pair (the :class:`Credentials` "public"/"secret" pair used as HTTP Basic
login/password on outbound calls). Credentials are retrieved from AWS Secrets
Manager via ``boto3`` and cached in-process with a TTL, matching the design's
"Secrets Manager Integration (caching and rotation)" section.

Design mapping:

- Credentials are fetched from the Secrets_Store and cached in-process with a
  TTL; :meth:`SecretsProvider.get` re-fetches on a cold cache or once the cache
  is older than ``ttl_seconds`` (Requirement 9.1).
- A single shared pair is used for all outbound calls; the provider caches one
  :class:`Credentials` value (Requirement 9.2).
- Rotation is handled by treating an aftermarket ``Error_API_Authorization`` as
  a cache-invalidation trigger: :meth:`SecretsProvider.invalidate` clears the
  cache so the next :meth:`SecretsProvider.get` re-fetches the current secret
  version and the caller can retry once (design "caching and rotation"). The
  ``AWSCURRENT`` staging label is always read.
- On retrieval failure the provider raises :class:`CredentialRetrievalError`,
  which the envelope mapper (Task 6) surfaces to Quick as a credential-retrieval
  MCP error, **without** disclosing any credential values (Requirements 9.4,
  9.3).
- Neither the cached value nor any error message includes secret material;
  :class:`Credentials` redacts its ``repr``/``str`` so credentials never leak
  into logs or error output (Requirement 9.3).

This module is credentials-source-of-truth = **AWS Secrets Manager only**. There
is intentionally no environment-variable credential fallback.

boto3 usage follows the aws-sdk-python-usage best practices: the client is
constructed lazily (importing this module does not require AWS or network), typed
service exceptions and ``ClientError`` are handled where actionable, and no
credential values are ever logged.

Requirements: 9.1, 9.2, 9.4 (supports 9.3).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

# The secret JSON is expected to be an object carrying the aftermarket.pl API
# key pair. The preferred field names are {"public", "secret"}; the aftermarket
# Python library names the pair api_key/api_secret, so those are accepted as
# aliases and mapped api_key -> public, api_secret -> secret.
_PUBLIC_KEYS = ("public", "api_key")
_SECRET_KEYS = ("secret", "api_secret")


class CredentialRetrievalError(Exception):
    """Raised when the aftermarket API credentials cannot be retrieved.

    Covers every failure of :meth:`SecretsProvider.get`: a ``boto3``
    ``ClientError``/``BotoCoreError`` (including a missing secret), an empty or
    binary-only secret, invalid JSON, or a JSON object that does not contain the
    expected public/secret pair.

    The message identifies a credential-retrieval failure and, by construction,
    never contains any credential value or the raw secret string (Requirements
    9.4, 9.3). The originating exception is preserved via ``__cause__`` for
    server-side diagnostics but is not surfaced to Quick.
    """


@dataclass(frozen=True)
class Credentials:
    """The single shared aftermarket.pl API key pair (Requirement 9.2).

    Attributes:
        public: The public value, used as the HTTP Basic *login* on outbound
            calls (maps to the aftermarket library's ``api_key``).
        secret: The secret value, used as the HTTP Basic *password* on outbound
            calls (maps to the aftermarket library's ``api_secret``).

    Both ``repr`` and ``str`` are redacted so credential values never leak into
    logs, tracebacks, or error output (Requirement 9.3). Access the fields
    directly (``creds.public`` / ``creds.secret``) only where the values are
    genuinely needed (Basic-auth injection); never log the instance's fields.
    """

    public: str
    secret: str

    def _redacted(self) -> str:
        # Reveal only a short, non-sensitive hint of the public value so logs
        # remain useful for debugging without disclosing credential material.
        # The secret value is fully masked.
        if len(self.public) <= 4:
            public_hint = "*" * len(self.public)
        else:
            public_hint = self.public[:2] + "*" * (len(self.public) - 2)
        return f"Credentials(public='{public_hint}', secret='***')"

    def __repr__(self) -> str:  # noqa: D105 - redaction, see class docstring
        return self._redacted()

    def __str__(self) -> str:  # noqa: D105 - redaction, see class docstring
        return self._redacted()


# Type of the injectable factory that builds a Secrets Manager client. It is
# called lazily (on first fetch), so importing this module never touches AWS.
SecretsClientFactory = Callable[[], Any]


class SecretsProvider:
    """Retrieves and caches the aftermarket.pl API credentials from Secrets Manager.

    Follows the design's ``SecretsProvider`` shape: an in-process TTL cache over
    a single ``boto3`` ``secretsmanager`` ``get_secret_value`` call reading the
    ``AWSCURRENT`` stage. :meth:`get` returns cached credentials, re-fetching on
    a cold cache or once the cache is older than ``ttl_seconds``.
    :meth:`invalidate` clears the cache so the next :meth:`get` re-fetches — used
    by the ``Error_API_Authorization`` retry path (Task/section in Milestone 2).

    The provider is credentials-source-of-truth = AWS Secrets Manager only;
    there is no environment-variable fallback.

    Args:
        secret_id: The Secrets Manager secret name or ARN holding the API key
            pair (Requirement 9.1).
        ttl_seconds: Cache lifetime in seconds; the cache is refetched once it
            is older than this. Defaults to 600 (10 minutes), per the design.
        client: An optional pre-built Secrets Manager client (chiefly for tests;
            a fake with a ``get_secret_value`` method can be injected). When
            provided it takes precedence over ``client_factory``.
        client_factory: An optional zero-arg callable that builds and returns a
            Secrets Manager client. Called lazily on the first fetch. Defaults to
            ``lambda: boto3.client("secretsmanager", region_name=region_name)``.
        region_name: Optional AWS region used only by the default client factory.
        time_func: Injectable clock returning seconds as a float; defaults to
            :func:`time.monotonic` so TTL comparisons are immune to wall-clock
            changes. Exposed for deterministic tests.
    """

    def __init__(
        self,
        secret_id: str,
        ttl_seconds: int = 600,
        *,
        client: Optional[Any] = None,
        client_factory: Optional[SecretsClientFactory] = None,
        region_name: Optional[str] = None,
        time_func: Callable[[], float] = time.monotonic,
    ) -> None:
        self._secret_id = secret_id
        self._ttl = ttl_seconds
        self._region_name = region_name
        self._time = time_func

        # Lazy client wiring: nothing here constructs a boto3 client, so
        # importing this module (or building the provider) never requires AWS.
        self._client: Optional[Any] = client
        if client_factory is not None:
            self._client_factory: SecretsClientFactory = client_factory
        else:
            self._client_factory = self._default_client_factory

        self._cache: Optional[Credentials] = None
        self._fetched_at: float = 0.0

    def _default_client_factory(self) -> Any:
        """Build the default Secrets Manager client (lazy, import-time-safe).

        boto3 is imported inside the factory so merely importing this module has
        no dependency on AWS being configured; the client is created only on the
        first cold fetch.
        """
        import boto3  # local import keeps module import AWS-free

        if self._region_name is not None:
            return boto3.client("secretsmanager", region_name=self._region_name)
        return boto3.client("secretsmanager")

    def _get_client(self) -> Any:
        """Return the cached client, building it lazily on first use."""
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def _expired(self) -> bool:
        """Return True when the cache is older than the configured TTL."""
        return (self._time() - self._fetched_at) >= self._ttl

    def get(self) -> Credentials:
        """Return the current API credentials, fetching/refreshing as needed.

        Returns cached credentials when the cache is warm and within TTL;
        otherwise fetches from Secrets Manager (``AWSCURRENT``) and caches the
        result (Requirement 9.1). The same cached pair is shared across all
        callers (Requirement 9.2).

        Raises:
            CredentialRetrievalError: If the secret cannot be retrieved or parsed
                into the expected public/secret pair. The message discloses no
                credential values (Requirements 9.4, 9.3).
        """
        if self._cache is None or self._expired():
            self._cache = self._fetch()
            self._fetched_at = self._time()
        return self._cache

    def invalidate(self) -> None:
        """Clear the cache so the next :meth:`get` re-fetches from Secrets Manager.

        Used by the aftermarket ``Error_API_Authorization`` retry path to pick up
        a rotated secret version (design "caching and rotation").
        """
        self._cache = None
        self._fetched_at = 0.0

    def _fetch(self) -> Credentials:
        """Fetch and parse the secret from Secrets Manager (``AWSCURRENT``).

        Raises:
            CredentialRetrievalError: On any boto3 failure or malformed secret.
                No credential value or raw secret string appears in the message.
        """
        client = self._get_client()
        try:
            response = client.get_secret_value(
                SecretId=self._secret_id,
                VersionStage="AWSCURRENT",
            )
        except (ClientError, BotoCoreError) as exc:
            # Log without any secret material; keep the cause for diagnostics.
            logger.error(
                "Failed to retrieve aftermarket credentials from Secrets Manager"
            )
            raise CredentialRetrievalError(
                "Failed to retrieve aftermarket API credentials from Secrets Manager"
            ) from exc

        return self._parse(response)

    def _parse(self, response: dict[str, Any]) -> Credentials:
        """Parse a ``get_secret_value`` response into :class:`Credentials`.

        Expects ``SecretString`` to be a JSON object carrying the API key pair
        under keys ``{"public", "secret"}`` (preferred) or the aftermarket-library
        aliases ``{"api_key", "api_secret"}`` (mapped public/secret respectively).

        Raises:
            CredentialRetrievalError: If the secret is absent, not a string,
                not valid JSON, not a JSON object, or is missing the pair. The
                raised message never contains the secret string or any field
                value (Requirements 9.4, 9.3).
        """
        secret_string = response.get("SecretString")
        if not isinstance(secret_string, str) or secret_string == "":
            # Binary-only secret or empty payload: not the expected shape. Do
            # not include SecretBinary or any payload in the message.
            raise CredentialRetrievalError(
                "aftermarket API credentials secret is missing or not a JSON string"
            )

        try:
            parsed = json.loads(secret_string)
        except json.JSONDecodeError as exc:
            # Never echo the raw secret string; only report that parsing failed.
            raise CredentialRetrievalError(
                "aftermarket API credentials secret is not valid JSON"
            ) from exc

        if not isinstance(parsed, dict):
            raise CredentialRetrievalError(
                "aftermarket API credentials secret is not a JSON object"
            )

        public = _first_present(parsed, _PUBLIC_KEYS)
        secret = _first_present(parsed, _SECRET_KEYS)
        if public is None or secret is None:
            # Report only which key names were expected, never any values.
            raise CredentialRetrievalError(
                "aftermarket API credentials secret is missing the expected "
                "public/secret fields (expected one of "
                f"{list(_PUBLIC_KEYS)} and one of {list(_SECRET_KEYS)})"
            )
        if not isinstance(public, str) or not isinstance(secret, str):
            raise CredentialRetrievalError(
                "aftermarket API credentials public/secret fields must be strings"
            )

        return Credentials(public=public, secret=secret)


def _first_present(mapping: dict[str, Any], keys: tuple[str, ...]) -> Optional[Any]:
    """Return the value for the first present key in ``keys``, else ``None``."""
    for key in keys:
        if key in mapping:
            return mapping[key]
    return None
