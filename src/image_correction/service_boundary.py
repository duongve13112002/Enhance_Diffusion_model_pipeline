"""Inbound service boundary: API-key authentication, TLS and trusted-proxy handling.

R2 WP12-A1 contract shared by every project service listener:

* A configured inbound key is loaded through ``SecretLoader`` from ``.secrets/`` and
  compared in constant time (``hmac.compare_digest``) with the single ``Authorization``
  header. A failure is a fixed 401 body with no detail; the key is never logged.
  ``GET``/``HEAD /health`` stays public so liveness probes need no credential.
* ``tls.mode: service`` hands the validated certificate and key paths to uvicorn
  (``ssl_certfile``/``ssl_keyfile``), which builds a ``PROTOCOL_TLS_SERVER`` context.
  A local ``load_cert_chain`` preflight fails with a redacted error before binding.
* uvicorn's own proxy-header support is always disabled, because with
  ``forwarded_allow_ips=None`` it trusts the ``FORWARDED_ALLOW_IPS`` environment
  variable (hidden configuration). ``tls.mode: proxy`` instead wraps the app in
  uvicorn's ``ProxyHeadersMiddleware`` with the explicit configured proxy list.
"""

from __future__ import annotations

import hmac
import json
import re
import ssl
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

from .config import ResolvedRuntimeSettings, project_service_secret_loader
from .paths import ProjectPaths
from .secrets import LoadedSecret, SecretLoader, SecretLoadError

# Safety-bound: the minimum inbound key length. A shorter shared key is guessable.
MIN_INBOUND_KEY_CHARACTERS = 32
# Parser-bound: certificate chains and private keys are small PEM files.
MAX_TLS_FILE_BYTES = 1_048_576
# Protocol-bound: RFC 6750 ``b64token`` characters for a Bearer credential.
_BEARER_TOKEN = re.compile(r"[A-Za-z0-9\-._~+/]+=*")
# Protocol-bound: probes reach only this path without a credential.
PUBLIC_HEALTH_PATHS = frozenset({"/health"})
_UNAUTHORIZED_BODY = json.dumps({"error": {"code": "unauthorized"}}).encode("ascii")


class ServiceBoundaryError(RuntimeError):
    """A listener credential or certificate is unusable; never names the file."""


class _EncryptedPrivateKeyError(Exception):
    """The service private key is passphrase-protected, which is unsupported."""


def _refuse_key_password() -> bytes:
    # uvicorn is never given a key password, so an encrypted key cannot serve either.
    raise _EncryptedPrivateKeyError


@dataclass(frozen=True, slots=True)
class InboundSecurity:
    """Validated inbound credential and transport settings for one listener."""

    tls_mode: str
    certificate_file: Path | None = None
    private_key_file: Path | None = None
    trusted_proxy_addresses: tuple[str, ...] = ()
    api_key: LoadedSecret | None = field(default=None, repr=False)

    def bearer_authorization(self) -> bytes | None:
        """Return the exact ``Authorization`` header value a Bearer client sends."""

        if self.api_key is None:
            return None
        if _BEARER_TOKEN.fullmatch(self.api_key.value) is None:
            raise ServiceBoundaryError("inbound API key is not a valid Bearer token")
        return b"Bearer " + self.api_key.value.encode("ascii")

    def raw_authorization(self) -> str | None:
        """Return the key as the whole header value (SAM 3 and editor wire contract)."""

        return None if self.api_key is None else self.api_key.value

    def uvicorn_kwargs(self) -> dict[str, Any]:
        """Return the transport keyword arguments every project runner passes."""

        return {
            "ssl_certfile": None if self.certificate_file is None else str(self.certificate_file),
            "ssl_keyfile": None if self.private_key_file is None else str(self.private_key_file),
            "proxy_headers": False,
        }


def load_inbound_security(
    project_paths: ProjectPaths,
    *,
    inbound_api_key_file: str | None,
    tls: Any,
    credential_context: ResolvedRuntimeSettings | None = None,
) -> InboundSecurity:
    """Load the key and prove the TLS files usable before the listener binds.

    ``tls`` is a validated ``ServiceTlsSettings`` (duck-typed so every service section
    shares one loader); every field is re-checked here before use.
    """

    mode = getattr(tls, "mode", None)
    if mode not in {"none", "service", "proxy"}:
        raise ServiceBoundaryError("listener TLS mode is invalid")
    try:
        loader = (
            SecretLoader(project_paths)
            if credential_context is None
            else project_service_secret_loader(credential_context)
        )
    except ValueError:
        raise ServiceBoundaryError("listener credential context is invalid") from None
    if (
        credential_context is not None
        and credential_context.project_paths.root != project_paths.root
    ):
        raise ServiceBoundaryError("listener credential context does not match the project")
    if (
        credential_context is not None
        and credential_context.settings.loopback_test_security is not None
        and (mode != "service" or inbound_api_key_file is None)
    ):
        raise ServiceBoundaryError("loopback test listener requires service TLS and key")
    api_key: LoadedSecret | None = None
    if inbound_api_key_file is not None:
        try:
            api_key = loader.load(inbound_api_key_file)
        except SecretLoadError:
            raise ServiceBoundaryError("inbound API key is unavailable") from None
        value = api_key.value
        # QA P3-4: one grammar for every service (Bearer and raw-header): an RFC 6750
        # ``b64token`` of at least the minimum length. A bad key is a setup error here,
        # never a traceback when a Bearer wrapper or a raw-header client first uses it.
        if len(value) < MIN_INBOUND_KEY_CHARACTERS or _BEARER_TOKEN.fullmatch(value) is None:
            raise ServiceBoundaryError(
                "inbound API key does not meet the length policy and token grammar"
            )
    certificate: Path | None = None
    private_key: Path | None = None
    if mode == "service":
        loader = SecretLoader(loader.paths, max_bytes=MAX_TLS_FILE_BYTES)
        try:
            certificate = loader.validate_file(tls.certificate_file)
            private_key = loader.validate_file(tls.private_key_file)
        except (SecretLoadError, TypeError):
            raise ServiceBoundaryError("service TLS files are unavailable") from None
        try:
            # QA P3-3: an encrypted key would make OpenSSL prompt on the terminal and hang
            # the preflight; the refusing callback turns it into the redacted error.
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(
                certificate, private_key, password=_refuse_key_password
            )
        except (OSError, ssl.SSLError, ValueError, _EncryptedPrivateKeyError):
            raise ServiceBoundaryError("service TLS certificate or key is invalid") from None
    proxies = tuple(getattr(tls, "trusted_proxy_addresses", ()) or ())
    if (mode == "proxy") != bool(proxies):
        raise ServiceBoundaryError("trusted proxies are configured only in proxy TLS mode")
    return InboundSecurity(
        tls_mode=mode,
        certificate_file=certificate,
        private_key_file=private_key,
        trusted_proxy_addresses=proxies,
        api_key=api_key,
    )


class InboundKeyMiddleware:
    """Reject every non-public HTTP request whose one Authorization header differs."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        expected_authorization: bytes,
        public_paths: Iterable[str] = PUBLIC_HEALTH_PATHS,
        actor_id: str | None = None,
    ) -> None:
        if not expected_authorization:
            raise ValueError("inbound authorization value is empty")
        self._app = app
        self._expected = expected_authorization
        self._public = frozenset(public_paths)
        self._actor_id = actor_id

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        public = scope.get("method") in {"GET", "HEAD"} and scope.get("path") in self._public
        if not public:
            values = [value for name, value in scope.get("headers", ()) if name == b"authorization"]
            if len(values) != 1 or not hmac.compare_digest(values[0], self._expected):
                await _send_unauthorized(send)
                return
            if self._actor_id is not None:
                # The configured key maps to exactly one gateway actor (WP12-A1).
                scope.setdefault("state", {})["gateway_actor_id"] = self._actor_id
        await self._app(scope, receive, send)


async def _send_unauthorized(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(_UNAUTHORIZED_BODY)).encode("ascii")),
                (b"www-authenticate", b"Bearer"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": _UNAUTHORIZED_BODY})


def wrap_inbound_app(
    app: ASGIApp,
    security: InboundSecurity,
    *,
    bearer: bool,
    actor_id: str | None = None,
    public_paths: Iterable[str] = PUBLIC_HEALTH_PATHS,
) -> ASGIApp:
    """Apply the key check (Bearer services) and the explicit proxy trust list."""

    wrapped = app
    if bearer:
        expected = security.bearer_authorization()
        if expected is not None:
            wrapped = InboundKeyMiddleware(
                wrapped,
                expected_authorization=expected,
                public_paths=public_paths,
                actor_id=actor_id,
            )
        elif actor_id is not None:
            raise ServiceBoundaryError("a gateway actor requires an inbound API key")
    if security.tls_mode == "proxy":
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

        # uvicorn types its middleware with its own narrower ASGI aliases.
        proxied: ASGIApp = ProxyHeadersMiddleware(  # type: ignore[assignment]
            wrapped,  # type: ignore[arg-type]
            trusted_hosts=list(security.trusted_proxy_addresses),
        )
        return proxied
    return wrapped


class GatewayKeyActorAuthorizer:
    """Knowledge authorizer: trust only the actor set by ``InboundKeyMiddleware``."""

    def __init__(self, actor_id: str) -> None:
        from .knowledge_api import GatewayPrincipal

        self._actor_id = actor_id
        self._principal = GatewayPrincipal(actor_id)

    async def authorize(self, context: Any) -> Any:
        state = getattr(context, "state", {})
        if state.get("gateway_actor_id") != self._actor_id:
            return None
        return self._principal


def gateway_key_request_authorizer(actor_id: str) -> Any:
    """Correction authorizer: return the actor set by ``InboundKeyMiddleware``."""

    def authorize(request: Any) -> str:
        state = request.scope.get("state", {})
        if state.get("gateway_actor_id") != actor_id:
            raise PermissionError("gateway key actor is missing")
        return actor_id

    return authorize


__all__ = [
    "MIN_INBOUND_KEY_CHARACTERS",
    "PUBLIC_HEALTH_PATHS",
    "GatewayKeyActorAuthorizer",
    "InboundKeyMiddleware",
    "InboundSecurity",
    "ServiceBoundaryError",
    "gateway_key_request_authorizer",
    "load_inbound_security",
    "wrap_inbound_app",
]
