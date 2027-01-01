"""Shared rig of the provider-neutral audit tests (decision 555): labelled doubles, no network.

One audit invocation (a real 64x64 PNG below the test's project directory, cloud allowed), and
three ways to build ``QwenAuditService`` over the same scripted replies: the local ``QwenClient``
with a scripted transport, a Claude stage client over a scripted SDK double and a real
``GeminiVlmProvider`` over a scripted SDK double. The Claude and Gemini ledgers are real files, so
a test counts the rows each audit call spent.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from image_correction.audit_provider_clients import (
    GEMINI_AUDIT_CALL_PREFIX,
    ClaudeAuditClient,
    GeminiAuditClient,
    claude_audit_client_context,
    gemini_audit_client_context,
)
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    audit_artifact_name,
    audit_picture_record,
    audit_picture_record_name,
    parse_audit_receipt,
)
from image_correction.audit_reply_failure import AuditReplyCapture
from image_correction.audit_service import AuditInvocation, QwenAuditService
from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_settings import ClaudeSettings
from image_correction.paths import ProjectPaths
from image_correction.route_a_reply_capture import capturing_client_factory
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.support.audit_kinds import audit_kinds_for
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    image,
    message,
    paths,
    profile,
    settings,
)
from tests.unit.gemini_edit_rig import EditRig, Responder, make_edit_rig
from tests.unit.test_gemini_vlm_provider import response as gemini_response
from tests.unit.test_observation_audit import _invocation
from tests.unit.test_observation_audit import ledger as trusted_ledger

PROVIDERS = ("claude", "gemini")
PROTOCOLS = ("observation_first_v1", "full_audit_plan_v06")


def _with_audit_kinds(protocol: str, service_kwargs: dict[str, Any]) -> dict[str, Any]:
    # Decision 930: the observation-first service needs the profile's N/A kinds.
    return {"not_applicable_kinds": audit_kinds_for(protocol), **service_kwargs}


def cloud_invocation(
    root: Path, *, allow_cloud: bool = True, orientation: int | None = None, name: str = "audit-1"
) -> AuditInvocation:
    """The observation-audit invocation with a real image (the cloud adapters decode it)."""

    invoked = _invocation(root, trusted_ledger(), name)
    supplied = image(size=(64, 64), orientation=orientation)
    Path(invoked.source_image.path).write_bytes(supplied.data)
    return replace(
        invoked,
        source_image=replace(
            invoked.source_image,
            manifest=replace(invoked.source_image.manifest, sha256=supplied.sha256),
        ),
        request=invoked.request.model_copy(
            update={
                "source_sha256": supplied.sha256,
                "policy": invoked.request.policy.model_copy(update={"allow_cloud": allow_cloud}),
            }
        ),
    )


def prompt_digest(invoked: AuditInvocation) -> str:
    return hashlib.sha256(invoked.request.original_prompt.encode("utf-8")).hexdigest()


class ScriptedClaude(FakeClient):
    """A Claude SDK double that answers its replies in order (the last one repeats)."""

    def __init__(self, replies: list[str], *, model: str = "claude-haiku-5-5") -> None:
        super().__init__()
        self.replies = deque(replies)
        self.model = model

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        text = self.replies.popleft() if len(self.replies) > 1 else self.replies[0]
        return message(text, model=self.model)


@dataclass
class CloudAudit:
    """A composed cloud audit and what its tests read back."""

    service: QwenAuditService
    provider_id: str
    model_id: str
    root: Path
    sdk_calls: Callable[[], list[dict[str, Any]]]
    ledger_rows: Callable[[], list[tuple[str, str]]]
    client_context: Callable[[], Any]
    rig: EditRig | None = None
    fake: Any = None
    extra: dict[str, Any] = field(default_factory=dict)


def reader_settings(limit: int = 5) -> ClaudeSettings:
    """The test Claude profile with the reader role on and a reader window of ``limit`` calls."""

    raw = profile()
    raw["ledger"]["role_limits"]["reader"] = limit
    raw["roles"]["reader"]["enabled"] = True
    return ClaudeSettings.model_validate(raw)


def claude_audit(
    root: Path,
    replies: list[str],
    protocol: str = "observation_first_v1",
    *,
    configured: ClaudeSettings | None = None,
    capture: AuditReplyCapture | None = None,
    model: str = "claude-haiku-5-5",
    role: Literal["audit", "reader"] = "audit",
    **service_kwargs: Any,
) -> CloudAudit:
    from image_correction.claude_call_ledger import ClaudeCallLedger

    configured = configured or settings()
    project_paths = paths(root)
    ledger = ClaudeCallLedger(project_paths, configured.ledger)
    fake = ScriptedClaude(replies, model=model)
    factory = FakeFactory(fake)
    stage = ClaudeStageClient(
        project_paths,
        configured,
        ledger,
        DummySecretLoader(),
        allow_cloud=True,
        client_factory=capturing_client_factory(factory, configured.model_id),
    )  # type: ignore[arg-type]

    def context() -> Any:
        return claude_audit_client_context(project_paths, stage, role)

    service = QwenAuditService(
        paths=project_paths,
        renderer=VlmPromptRenderer(ROOT),
        client_context=context,
        protocol=protocol,  # type: ignore[arg-type]
        provider_id="claude",
        configured_model_id=configured.model_id,
        failure_capture=capture,
        **_with_audit_kinds(protocol, service_kwargs),
    )

    def rows() -> list[tuple[str, str]]:
        with closing(sqlite3.connect(ledger._path)) as connection:
            found = connection.execute(
                "SELECT role, state FROM claude_call_reservations ORDER BY rowid"
            ).fetchall()
        return [(str(role), str(state)) for role, state in found]

    return CloudAudit(
        service,
        "claude",
        configured.model_id,
        root,
        lambda: fake.calls,
        rows,
        context,
        fake=fake,
        extra={"ledger": ledger, "factory": factory, "stage": stage},
    )


def gemini_audit(
    root: Path,
    replies: list[str],
    protocol: str = "observation_first_v1",
    *,
    invoked: AuditInvocation,
    stage_limit: int = 20,
    capture: AuditReplyCapture | None = None,
    model_version: str | None = None,
    **service_kwargs: Any,
) -> CloudAudit:
    pending = deque(replies)

    def answer(_kwargs: dict[str, Any]) -> Any:
        text = pending.popleft() if len(pending) > 1 else pending[0]
        if model_version is None:
            return gemini_response(text)
        return gemini_response(text, model_version=model_version)

    rig = make_edit_rig(
        root,
        Responder(answer),
        jobs=1,
        digests=(prompt_digest(invoked),),
        stages=["audit"],
        stage_limits={"audit": stage_limit},
    )
    provider = rig.provider("audit", GEMINI_AUDIT_CALL_PREFIX)
    project_paths = ProjectPaths(root)

    def context() -> Any:
        return gemini_audit_client_context(project_paths, provider)

    service = QwenAuditService(
        paths=project_paths,
        renderer=VlmPromptRenderer(ROOT),
        client_context=context,
        protocol=protocol,  # type: ignore[arg-type]
        provider_id="gemini",
        configured_model_id=rig.settings.model,
        failure_capture=capture,
        **_with_audit_kinds(protocol, service_kwargs),
    )
    return CloudAudit(
        service,
        "gemini",
        rig.settings.model,
        root,
        lambda: rig.calls,
        lambda: [(stage, state) for stage, state, _ in rig.rows()],
        context,
        rig=rig,
    )


def cloud_audit(
    provider: str,
    root: Path,
    replies: list[str],
    protocol: str,
    invoked: AuditInvocation,
    **kwargs: Any,
) -> CloudAudit:
    if provider == "claude":
        return claude_audit(root, replies, protocol, **kwargs)
    return gemini_audit(root, replies, protocol, invoked=invoked, **kwargs)


def audit_ledger_row_count(audit: CloudAudit) -> int:
    """Rows spent on the audit role (Claude) or stage (Gemini), in any state."""

    return sum(name == "audit" for name, _ in audit.ledger_rows())


def rename_replies(root: Path, receipt: dict[str, Any]) -> None:
    """Store each reply and picture record an edited raw receipt now asks for.

    A labelled writer that forges the stored picture records as well: what still refuses the
    receipt is then a binding other than the pictures.
    """

    for old, new, record in _name_replies(receipt):
        (root / new).write_bytes((root / old).read_bytes())
        name = audit_picture_record_name(hashlib.sha256(record).hexdigest())
        (root / new).with_name(name).write_bytes(record)


def show_source(receipt: dict[str, Any]) -> dict[str, Any]:
    """Make every call of a raw receipt show the 8x8 SOURCE and name the proof of that.

    Only the receipt changes: no file is written.
    """

    sides = ("original", "transfer")
    picture = {f"{side}_{size}": 8 for side in sides for size in ("bytes", "width", "height")}
    picture |= {f"{side}_sha256": receipt["source_sha256"] for side in sides}
    for call in receipt["calls"]:
        call["image_transfers"] = [{"label": "SOURCE", "image_id": "source", **picture}]
    _name_replies(receipt)
    return receipt


def picture_records(receipt: dict[str, Any]) -> list[bytes]:
    """The picture record every call of a raw cloud receipt asks for."""

    parsed = parse_audit_receipt(receipt)
    assert isinstance(parsed, AuditExecutionReceiptV2)
    return [
        audit_picture_record(
            provider_id=parsed.provider_id,
            stage=call.stage,
            index=index,
            call_id_sha256=call.call_id_sha256,
            request_sha256=call.request_sha256,
            response_sha256=call.response_sha256,
            image_transfers=call.image_transfers or (),
        )
        for index, call in enumerate(parsed.calls, start=1)
    ]


def _name_replies(receipt: dict[str, Any]) -> list[tuple[str, str, bytes]]:
    """Make ``receipt`` consistent; return each old and new reply path and the picture record."""

    records = picture_records(receipt)
    for call, record in zip(receipt["calls"], records, strict=True):
        call["picture_proof"] = hashlib.sha256(record).hexdigest()
    text, renamed = json.dumps(receipt), []
    for index, (call, record) in enumerate(zip(receipt["calls"], records, strict=True), start=1):
        old = call["response_artifact_relative_path"]
        name = audit_artifact_name(call["stage"], index, call["response_sha256"])
        new = PurePosixPath(old).with_name(name).as_posix()
        text = text.replace(json.dumps(old), json.dumps(new))
        renamed.append((old, new, record))
    receipt.update(json.loads(text))
    return renamed


def reply_text(payload: object) -> str:
    return json.dumps(payload)


@contextmanager
def opened(audit: CloudAudit) -> Iterator[ClaudeAuditClient | GeminiAuditClient]:
    with audit.client_context() as client:
        yield client
