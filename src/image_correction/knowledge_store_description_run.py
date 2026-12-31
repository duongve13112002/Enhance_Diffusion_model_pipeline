"""Durable, fail-closed execution of one approved description schedule."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError

from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, validate_json_bounded
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.knowledge_curator_import import AssetSource, CuratorImportError
from image_correction.knowledge_declared_names_settings import (
    DescriptionDigest,
    StoreDescriptionSettings,
)
from image_correction.knowledge_store_description import (
    DescriptionCall,
    DescriptionSchedule,
    validate_description_reply,
)
from image_correction.safe_artifact_io import (
    publish_no_clobber,
    read_bounded_project_file,
    require_safe_project_artifact_path,
)


class DescriptionCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    provider: StrictStr
    model: StrictStr
    request_sha256: DescriptionDigest | None
    reply_sha256: DescriptionDigest
    content: StrictStr


class _StoredReply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schedule_sha256: DescriptionDigest
    planned_request_sha256: DescriptionDigest
    completion: DescriptionCompletion


class DescriptionSender(Protocol):
    def preflight(
        self, calls: Sequence[DescriptionCall], sources: Mapping[str, AssetSource]
    ) -> None: ...

    def send(
        self, call: DescriptionCall, call_id: str, sources: Mapping[str, AssetSource]
    ) -> DescriptionCompletion: ...


def run_descriptions(
    root: Path,
    settings: StoreDescriptionSettings,
    schedule: DescriptionSchedule,
    approved_sha256: str | None,
    sources: Mapping[str, AssetSource],
    *,
    verify_input: Callable[[], None],
    open_sender: Callable[[], AbstractContextManager[DescriptionSender]] | None = None,
) -> tuple[dict[tuple[str, str], str], list[dict[str, Any]]]:
    """Read completed replies or consume a schedule once. An uncertain dispatch stays held."""
    schedule_sha256 = schedule.sha256
    if open_sender is not None and approved_sha256 != schedule_sha256:
        raise CuratorImportError("approved description schedule digest does not match")
    verify_input()
    if not schedule.calls:
        return {}, []
    if any(part.casefold() == ".secrets" for part in Path(settings.journal_directory).parts):
        raise CuratorImportError("description journal cannot use the project secrets directory")
    journal = require_safe_project_artifact_path(
        root / settings.journal_directory, project_root=root, must_exist=True, require_file=False
    )
    if journal == root or not journal.is_dir():
        raise CuratorImportError("description journal must be a dedicated project subdirectory")
    calls = []
    committed: dict[str, _StoredReply] = {}
    missing: list[DescriptionCall] = []
    for index, call in enumerate(schedule.calls):
        call_id = f"description-{schedule_sha256}-{index}"
        claim = journal / f"{call_id}.claim"
        target = journal / f"{call_id}.json"
        try:
            stored = _read_reply(root, target, settings, schedule, call)
        except FileNotFoundError:
            if claim.exists() or claim.is_symlink():
                raise CuratorImportError("description call has an unresolved dispatch") from None
            missing.append(call)
        else:
            if read_bounded_project_file(
                claim,
                project_root=root,
                max_bytes=len(call.sha256),
                expected_bytes=len(call.sha256),
                require_single_link=True,
            ) != call.sha256.encode("ascii"):
                raise CuratorImportError("description call claim does not match its reply")
            committed[call_id] = stored
        calls.append((call_id, call, claim, target))
    if missing:
        if open_sender is None:
            raise CuratorImportError(
                "descriptions are incomplete; run the approved schedule before review"
            )
        with open_sender() as sender:
            by_sha = {source.sha256: source for source in sources.values()}
            sender.preflight(missing, by_sha)
            for call_id, call, claim, target in calls:
                if call_id in committed:
                    continue
                if not _publish(root, claim, call.sha256.encode("ascii")):
                    raise CuratorImportError("description call is already claimed")
                completion = sender.send(call, call_id, by_sha)
                stored = _StoredReply(
                    schedule_sha256=schedule_sha256,
                    planned_request_sha256=call.sha256,
                    completion=completion,
                )
                _validate_completion(stored, schedule, call, settings)
                if not _publish(root, target, canonical_json_bytes(stored.model_dump())):
                    raise CuratorImportError("description reply already exists")
                committed[call_id] = stored
    descriptions: dict[tuple[str, str], str] = {}
    evidence = []
    for call_id, call, _, _ in calls:
        stored = committed[call_id]
        values = _validate_completion(stored, schedule, call, settings)
        descriptions.update(
            {(call.folder, concept_id): value for concept_id, value in values.items()}
        )
        evidence.append(
            {
                **call.report(),
                "provider": schedule.provider,
                "model": schedule.model,
                "wire_request_sha256": stored.completion.request_sha256,
                "reply_sha256": stored.completion.reply_sha256,
            }
        )
    return descriptions, evidence


def _validate_completion(
    stored: _StoredReply,
    schedule: DescriptionSchedule,
    call: DescriptionCall,
    settings: StoreDescriptionSettings,
) -> dict[str, str]:
    completion = stored.completion
    if (
        stored.schedule_sha256 != schedule.sha256
        or stored.planned_request_sha256 != call.sha256
        or completion.provider != schedule.provider
        or completion.model != schedule.model
    ):
        raise CuratorImportError("description reply binding mismatch")
    descriptions = validate_description_reply(completion.content, call, settings.max_reply_bytes)
    if sha256(completion.content.encode("utf-8")).hexdigest() != completion.reply_sha256:
        raise CuratorImportError("description reply digest mismatch")
    return descriptions


def _read_reply(
    root: Path,
    target: Path,
    settings: StoreDescriptionSettings,
    schedule: DescriptionSchedule,
    call: DescriptionCall,
) -> _StoredReply:
    # JSON escaping can expand control characters by six bytes. Add the exact fixed envelope.
    sample = _StoredReply(
        schedule_sha256=schedule.sha256,
        planned_request_sha256=call.sha256,
        completion=DescriptionCompletion(
            provider=schedule.provider,
            model=schedule.model,
            request_sha256=call.sha256,
            reply_sha256=call.sha256,
            content="",
        ),
    )
    envelope_size = len(canonical_json_bytes(sample.model_dump()))
    data = read_bounded_project_file(
        target,
        project_root=root,
        max_bytes=envelope_size + 6 * settings.max_reply_bytes,
        require_single_link=True,
    )
    try:
        stored = validate_json_bounded(_StoredReply, data, max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, ValidationError):
        raise CuratorImportError("stored description reply refused") from None
    if canonical_json_bytes(stored.model_dump()) != data:
        raise CuratorImportError("stored description reply is not canonical")
    _validate_completion(stored, schedule, call, settings)
    return stored


def _publish(root: Path, target: Path, data: bytes) -> bool:
    require_safe_project_artifact_path(target, project_root=root, must_exist=False)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            return publish_no_clobber(staging, target)
        finally:
            stream.close()
            staging.unlink(missing_ok=True)
