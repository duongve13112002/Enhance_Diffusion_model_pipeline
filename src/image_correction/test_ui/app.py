"""The R3 test UI web app (R-267): a loopback-only Starlette app with strict request guards.

Guards (every request): the ``Host`` header must be an allowed loopback host (DNS rebinding); a
state-changing request must carry an allowed ``Origin``, the per-process CSRF token and a JSON
content type (cross-site posts); a declared or streamed body above ``max_request_bytes`` is
refused. There is no CORS, docs or OpenAPI route. Errors are ``{"error": <fixed code>}`` and
never carry a path, a prompt or a backend message. Ids are matched against fixed grammars; a
request never names a path (images are addressed by index inside a stage run).
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Final

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from image_correction.test_ui.ids import IdRefusedError, check_case_id, check_run_id
from image_correction.test_ui.labels import LabelRefusedError, LabelStore
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
from image_correction.test_ui.runs import ReferenceUpload, RunManager, RunRefusedError
from image_correction.test_ui.settings import UiSettings

_SAFE_METHODS: Final = frozenset({"GET", "HEAD"})
_MEDIA_TYPES: Final = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_PAGE: Final = Path(__file__).with_name("page.html")
# Protocol-bound: the CSRF header name and the fetch-metadata values a same-site page sends.
CSRF_HEADER: Final = "x-ui-token"
_SAME_SITE: Final = frozenset({"same-origin", "none"})
# Safety-bound: the CSRF token carries this many bytes of entropy and lives for the process.
_CSRF_BYTES: Final = 32
_JSON_KEYS: Final = {
    "run": frozenset(
        {
            "flow",
            "profile_id",
            "prompt",
            "edit_prompt",
            "image_base64",
            "references",
            "keep_unchanged",
            "confirm_token",
        }
    ),
    "reference": frozenset({"image_base64", "label"}),
    "gate": frozenset({"profile_id", "flow"}),
    "label": frozenset({"run_id", "case_id", "verdict", "criteria", "note", "display_digest"}),
}


class AsciiJSONResponse(JSONResponse):
    """JSON with every non-ASCII character escaped: a stored service text may hold a lone
    surrogate, which a UTF-8 encoder (Starlette's default) would refuse with a 500."""

    def render(self, content: Any) -> bytes:
        return json.dumps(
            content, ensure_ascii=True, allow_nan=False, separators=(",", ":")
        ).encode("ascii")


def _error(code: str, status: int) -> JSONResponse:
    return AsciiJSONResponse(
        {"error": code}, status_code=status, headers={"Cache-Control": "no-store"}
    )


class GuardMiddleware:
    """Host, Origin, CSRF, content-type and size guards as pure ASGI (no body is buffered)."""

    def __init__(self, app: ASGIApp, *, settings: UiSettings, token: str) -> None:
        self._app = app
        self._hosts = frozenset(host.lower() for host in settings.allowed_hosts)
        self._origins = frozenset(settings.allowed_origins)
        self._token = token.encode("ascii")
        self._limit = settings.max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await self._app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        refusal = self._refusal(scope["method"], headers)
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        counted = 0

        async def limited() -> Message:
            nonlocal counted
            message = await receive()
            if message["type"] == "http.request":
                counted += len(message.get("body", b""))
                if counted > self._limit:
                    # Surfaces in the route's guard as the fixed 413 refusal.
                    raise RunRefusedError("request_too_large", 413)
            return message

        await self._app(scope, limited, send)

    def _refusal(self, method: str, headers: dict[str, str]) -> Response | None:
        if headers.get("host", "").lower() not in self._hosts:
            return _error("host_refused", 421)
        site = headers.get("sec-fetch-site")
        if site is not None and site not in _SAME_SITE:
            return _error("origin_refused", 403)
        declared = headers.get("content-length")
        if declared is not None and (not declared.isascii() or not declared.isdigit()):
            return _error("request_invalid", 400)
        if declared is not None and int(declared) > self._limit:
            return _error("request_too_large", 413)
        if method in _SAFE_METHODS:
            return None
        if headers.get("origin") not in self._origins:
            return _error("origin_refused", 403)
        supplied = headers.get(CSRF_HEADER, "").encode("latin-1", "replace")
        if not hmac.compare_digest(supplied, self._token):
            return _error("csrf_refused", 403)
        media = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media != "application/json":
            return _error("content_type_refused", 415)
        return None


async def _json_body(request: Request, kind: str) -> dict[str, Any]:
    try:
        document = json.loads(await request.body())
    except ValueError:
        raise RunRefusedError("request_invalid", 400) from None
    if not isinstance(document, dict) or set(document) - _JSON_KEYS[kind]:
        raise RunRefusedError("request_invalid", 400)
    return document


def create_app(
    settings: UiSettings,
    manager: RunManager,
    gate: PaidGate,
    labels: LabelStore,
    *,
    token: str | None = None,
) -> Starlette:
    """The app. ``token`` is for tests; a served app takes a fresh one per process."""

    csrf = token if token is not None else secrets.token_urlsafe(_CSRF_BYTES)
    page = _PAGE.read_text(encoding="utf-8")

    def respond(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        async def wrapped(request: Request) -> Response:
            try:
                return await handler(request)
            except RunRefusedError as refusal:
                return _error(refusal.code, refusal.status)
            except IdRefusedError as refusal:
                return _error(refusal.code, 404)
            except LabelRefusedError as refusal:
                return _error(refusal.code, 409)
            except PaidGateRefusedError as refusal:
                return _error(refusal.code, 403)
            except Exception:
                return _error("internal_error", 500)

        return wrapped

    async def index(_request: Request) -> Response:
        nonce = secrets.token_urlsafe(16)
        body = page.replace("{{TOKEN}}", csrf).replace("{{NONCE}}", nonce)
        policy = (
            f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
            "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
            "frame-ancestors 'none'"
        )
        return HTMLResponse(
            body,
            headers={
                "Content-Security-Policy": policy,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    async def profiles(_request: Request) -> Response:
        return _json({"profiles": manager.profiles(), "limits": _limits(settings)})

    async def paid_gate(request: Request) -> Response:
        body = await _json_body(request, "gate")
        profile = manager.profile(body.get("profile_id"))
        flow = body.get("flow", profile.flows[0])
        if not isinstance(flow, str):
            raise RunRefusedError("request_invalid", 400)
        quote = gate.quote(profile, flow)
        return _json(
            {
                "confirm_token": quote.token,
                "calls": quote.calls,
                "remaining_calls": quote.remaining_calls,
                "valid_seconds": quote.valid_seconds,
                "unit": quote.unit,
                "window": None if quote.room is None else asdict(quote.room),
            }
        )

    async def start_run(request: Request) -> Response:
        body = await _json_body(request, "run")
        upload = _decode_image(body.get("image_base64"), settings.max_upload_bytes, "upload")
        references = _decode_references(body.get("references"), settings.max_reference_bytes)
        record = await manager.start(
            flow=body.get("flow"),
            profile_id=body.get("profile_id"),
            prompt=body.get("prompt"),
            edit_prompt=body.get("edit_prompt"),
            upload=upload,
            token=body.get("confirm_token"),
            references=references,
            keep_unchanged=body.get("keep_unchanged"),
        )
        return _json(record, status=202)

    async def list_runs(_request: Request) -> Response:
        return _json({"runs": manager.list_runs()})

    async def one_run(request: Request) -> Response:
        return _json(manager.view(request.path_params["run_id"]))

    async def cancel_run(request: Request) -> Response:
        return _json(await manager.cancel(request.path_params["run_id"]), status=202)

    async def image(request: Request) -> Response:
        index = _index(request.path_params["index"])
        path = manager.image_path(check_run_id(request.path_params["stage_run_id"]), index)
        return FileResponse(
            path,
            media_type=_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"),
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    async def input_image(request: Request) -> Response:
        data, media_type = manager.input_image(
            request.path_params["run_id"],
            request.path_params["role"],
            _index(request.path_params["index"]),
        )
        return Response(
            data,
            media_type=media_type,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    async def add_label(request: Request) -> Response:
        body = await _json_body(request, "label")
        display_digest = body.get("display_digest")
        if display_digest is not None and not isinstance(display_digest, str):
            raise LabelRefusedError("label_evidence_changed")
        ordinal = labels.add(
            check_run_id(body.get("run_id")),
            check_case_id(body.get("case_id")),
            verdict=body.get("verdict"),
            criteria=body.get("criteria", {}),
            note=body.get("note", ""),
            expected_display_digest=display_digest,
        )
        return _json({"ordinal": ordinal}, status=201)

    async def get_label(request: Request) -> Response:
        run_id = check_run_id(request.path_params["stage_run_id"])
        case_id = check_case_id(request.path_params["case_id"])
        label = labels.latest(run_id, case_id)
        try:
            display_digest = labels.display_digest(run_id, case_id)
        except LabelRefusedError:
            display_digest = None
        return _json({"label": label, "display_digest": display_digest})

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/api/profiles", respond(profiles), methods=["GET"]),
        Route("/api/paid-gate", respond(paid_gate), methods=["POST"]),
        Route("/api/runs", respond(list_runs), methods=["GET"]),
        Route("/api/runs", respond(start_run), methods=["POST"]),
        Route("/api/runs/{run_id}", respond(one_run), methods=["GET"]),
        Route("/api/runs/{run_id}/cancel", respond(cancel_run), methods=["POST"]),
        Route("/api/runs/{run_id}/inputs/{role}/{index}", respond(input_image), methods=["GET"]),
        Route("/api/stages/{stage_run_id}/images/{index}", respond(image), methods=["GET"]),
        Route("/api/labels", respond(add_label), methods=["POST"]),
        Route("/api/labels/{stage_run_id}/{case_id}", respond(get_label), methods=["GET"]),
    ]

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await manager.shutdown()

    async def not_found(_request: Request, _exc: Exception) -> Response:
        return _error("not_found", 404)

    async def not_allowed(_request: Request, _exc: Exception) -> Response:
        return _error("method_not_allowed", 405)

    app = Starlette(
        routes=routes,
        lifespan=lifespan,
        exception_handlers={404: not_found, 405: not_allowed},
    )
    app.add_middleware(GuardMiddleware, settings=settings, token=csrf)
    app.state.csrf_token = csrf
    return app


def _json(document: Any, status: int = 200) -> JSONResponse:
    return AsciiJSONResponse(document, status_code=status, headers={"Cache-Control": "no-store"})


def _limits(settings: UiSettings) -> dict[str, Any]:
    return {
        "max_prompt_characters": settings.max_prompt_characters,
        "max_upload_bytes": settings.max_upload_bytes,
        "max_note_characters": settings.max_note_characters,
        "max_reference_bytes": settings.max_reference_bytes,
        "max_reference_label_characters": settings.max_reference_label_characters,
        "accepted_image_media_types": list(settings.accepted_image_media_types),
    }


def _index(raw: str) -> int:
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 4 else -1


def _decode_image(value: object, max_bytes: int, kind: str) -> bytes | None:
    """``kind`` (``upload`` or ``reference``) names the refusal codes."""

    if value is None:
        return None
    if not isinstance(value, str) or len(value) > (max_bytes // 3 + 1) * 4 + 4:
        raise RunRefusedError(f"{kind}_too_large", 413)
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise RunRefusedError(f"{kind}_invalid", 422) from None


def _decode_references(value: object, max_bytes: int) -> list[ReferenceUpload]:
    """The request's ``references`` list; counts, labels and pictures are the manager's checks."""

    if value is None:
        return []
    if not isinstance(value, list):
        raise RunRefusedError("request_invalid", 400)
    references = []
    for item in value:
        if not isinstance(item, dict) or set(item) - _JSON_KEYS["reference"]:
            raise RunRefusedError("request_invalid", 400)
        encoded = item.get("image_base64")
        if not isinstance(encoded, str):
            raise RunRefusedError("request_invalid", 400)
        data = _decode_image(encoded, max_bytes, "reference") or b""
        references.append(ReferenceUpload(data, item.get("label")))
    return references
