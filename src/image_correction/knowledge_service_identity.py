"""Scoped service principals of the knowledge listener (R3-A2, GEN-RETRIEVAL).

The knowledge listener serves the curator and up to two scoped principals:

* the curator, through the existing trusted-gateway key or the development loopback
  identity (unchanged);
* the service principals ``correction_retrieval`` and ``generation_retrieval``, each
  authenticated by its own inbound key (one middleware layer per principal) and
  authorized only for the automatic reference-bundle routes.

This middleware runs before the curator key check. A request whose single
``Authorization`` header equals the service key reaches the application only when its
method and path match the fixed route allowlist and the route's scope is configured;
the request state then carries the principal marker, and the curator dependency
refuses any request that carries it. Every other request with the service key is 403,
and requests without it take the unchanged curator path. The service branch never
receives a curator actor.
"""

from __future__ import annotations

import hmac
import json
import re
from collections.abc import Iterable
from typing import cast

from starlette.types import ASGIApp, Receive, Scope, Send

from image_correction.config import KNOWLEDGE_AUTO_BUNDLE_SCOPES
from image_correction.service_boundary import PUBLIC_HEALTH_PATHS

# Protocol-bound: request-state keys set only by this middleware.
SERVICE_PRINCIPAL_STATE_KEY = "knowledge_service_principal"
SERVICE_SCOPES_STATE_KEY = "knowledge_service_scopes"
# Protocol-bound: the curator actor key that the service branch must never carry.
_CURATOR_ACTOR_STATE_KEY = "gateway_actor_id"
# Protocol-bound scope names; config validates profiles against the same set.
SCOPE_CREATE = "auto_bundles:create"
SCOPE_READ = "auto_bundles:read"
SCOPE_BLOBS_READ = "auto_bundles:blobs:read"
SCOPE_CONCEPTS_RETRIEVE = "concepts:retrieve"
SCOPE_CONCEPTS_POOL = "concepts:pool"
AUTO_BUNDLE_ROUTE_PREFIX = "/knowledge-v1/auto-bundles"
CONCEPT_RETRIEVAL_ROUTE = "/knowledge-v1/concept-retrieval"
CONCEPT_POOL_ROUTE = "/knowledge-v1/concept-pool"
# Safety-bound allowlist: exact method, full-match path pattern and required scope.
# Identifiers are hex-only, so no encoded separator or traversal can match.
_SERVICE_ROUTES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("POST", re.compile(re.escape(AUTO_BUNDLE_ROUTE_PREFIX)), SCOPE_CREATE),
    (
        "GET",
        re.compile(re.escape(AUTO_BUNDLE_ROUTE_PREFIX) + r"/autobundle-[0-9a-f]{24}"),
        SCOPE_READ,
    ),
    (
        "GET",
        re.compile(
            re.escape(AUTO_BUNDLE_ROUTE_PREFIX) + r"/autobundle-[0-9a-f]{24}/blobs/[0-9a-f]{64}"
        ),
        SCOPE_BLOBS_READ,
    ),
    ("POST", re.compile(re.escape(CONCEPT_RETRIEVAL_ROUTE)), SCOPE_CONCEPTS_RETRIEVE),
    ("POST", re.compile(re.escape(CONCEPT_POOL_ROUTE)), SCOPE_CONCEPTS_POOL),
)
_FORBIDDEN_BODY = json.dumps(
    {
        "error": {
            "code": "service_identity_forbidden",
            "message": "The service principal is not authorized for this route.",
        }
    },
    separators=(",", ":"),
).encode("ascii")

if {scope for _, _, scope in _SERVICE_ROUTES} != KNOWLEDGE_AUTO_BUNDLE_SCOPES:
    raise RuntimeError("service route scopes must equal the configured protocol scopes")


def required_service_scope(method: object, path: object) -> str | None:
    """Return the scope a service request needs, or None when the route is not allowed."""

    if not isinstance(method, str) or not isinstance(path, str):
        return None
    for allowed_method, pattern, scope in _SERVICE_ROUTES:
        if method == allowed_method and pattern.fullmatch(path) is not None:
            return scope
    return None


class KnowledgeServiceIdentityMiddleware:
    """Route the service key to the allowlisted service routes and nowhere else."""

    def __init__(
        self,
        *,
        service_app: ASGIApp,
        curator_app: ASGIApp,
        expected_authorization: bytes,
        principal_id: str,
        scopes: Iterable[str],
    ) -> None:
        granted = frozenset(scopes)
        if not expected_authorization:
            raise ValueError("service authorization value is empty")
        if not principal_id:
            raise ValueError("service principal id is empty")
        if not granted or not granted.issubset(KNOWLEDGE_AUTO_BUNDLE_SCOPES):
            raise ValueError("service scopes must be a non-empty protocol scope subset")
        self._service = service_app
        self._curator = curator_app
        self._expected = expected_authorization
        self._principal_id = principal_id
        self._scopes = granted

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            # Lifespan reaches the one shared application through the curator branch.
            await self._curator(scope, receive, send)
            return
        state = scope.get("state")
        if isinstance(state, dict):
            # Markers are trusted only when this middleware set them for this request.
            state.pop(SERVICE_PRINCIPAL_STATE_KEY, None)
            state.pop(SERVICE_SCOPES_STATE_KEY, None)
        values = [value for name, value in scope.get("headers", ()) if name == b"authorization"]
        if len(values) != 1 or not hmac.compare_digest(values[0], self._expected):
            await self._curator(scope, receive, send)
            return
        method = scope.get("method")
        path = scope.get("path")
        if method in {"GET", "HEAD"} and path in PUBLIC_HEALTH_PATHS:
            await self._curator(scope, receive, send)
            return
        required = required_service_scope(method, path)
        if required is None or required not in self._scopes:
            await _send_forbidden(send)
            return
        request_state = cast(dict[str, object], scope.setdefault("state", {}))
        request_state.pop(_CURATOR_ACTOR_STATE_KEY, None)
        request_state[SERVICE_PRINCIPAL_STATE_KEY] = self._principal_id
        request_state[SERVICE_SCOPES_STATE_KEY] = self._scopes
        await self._service(scope, receive, send)


async def _send_forbidden(send: Send) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": 403,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(_FORBIDDEN_BODY)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": _FORBIDDEN_BODY})


__all__ = [
    "AUTO_BUNDLE_ROUTE_PREFIX",
    "CONCEPT_POOL_ROUTE",
    "CONCEPT_RETRIEVAL_ROUTE",
    "SCOPE_BLOBS_READ",
    "SCOPE_CONCEPTS_POOL",
    "SCOPE_CONCEPTS_RETRIEVE",
    "SCOPE_CREATE",
    "SCOPE_READ",
    "SERVICE_PRINCIPAL_STATE_KEY",
    "SERVICE_SCOPES_STATE_KEY",
    "KnowledgeServiceIdentityMiddleware",
    "required_service_scope",
]
