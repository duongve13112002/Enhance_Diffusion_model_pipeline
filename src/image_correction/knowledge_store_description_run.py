"""Durable, fail-closed execution of one approved description schedule."""

from __future__ import annotations

import os
import struct
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol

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
    digest,
    require_description_reply_capacity,
    validate_description_reply,
)
from image_correction.local_filesystem import require_local_directory
from image_correction.os_file_locks import lock_file, same_file
from image_correction.safe_artifact_io import (
    publish_no_clobber,
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.wait_limits import bounded_ssize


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


Resolution = Literal["release", "skip"]
# Protocol-bound claim frame: SHA-256 approval digest and original reply byte allowance.
_CLAIM = struct.Struct(">32sQ")


@dataclass(frozen=True, slots=True)
class Dispatch:
    call: DescriptionCall
    claim_id: str
    released: str | None = None
    held: bool = False
    skipped: bool = False
    stored: _StoredReply | None = None


def _journal(root: Path, settings: StoreDescriptionSettings) -> Path:
    if any(part.casefold() == ".secrets" for part in Path(settings.journal_directory).parts):
        raise CuratorImportError("description journal cannot use the project secrets directory")
    directory = require_safe_project_artifact_path(
        root / settings.journal_directory, project_root=root, must_exist=True, require_file=False
    )
    if directory == root or not directory.is_dir():
        raise CuratorImportError("description journal must be a dedicated project subdirectory")
    return directory


@contextmanager
def _locked(root: Path, journal: Path) -> Iterator[None]:
    require_local_directory(journal, purpose="description journal")
    path = journal / "description.lock"
    require_safe_project_artifact_path(path, project_root=root, must_exist=False)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not lock_file(fd):
            raise CuratorImportError("description journal is already in use")
        if os.fstat(fd).st_nlink != 1 or not same_file(fd, path):
            raise CuratorImportError("description journal lock identity changed")
        yield
    finally:
        os.close(fd)


def _read_dispatch(
    root: Path,
    directory: Path,
    schedule: DescriptionSchedule,
    call: DescriptionCall,
) -> Dispatch:
    key = digest((schedule.provider, schedule.model, call.sha256))
    released = None
    while True:
        claim_id = digest((key, released))
        claim = directory / f"description-{claim_id}.claim"
        target = claim.with_suffix(".json")
        resolution = claim.with_suffix(".resolution")
        try:
            approved, max_reply_bytes = _read_claim(root, claim)
        except FileNotFoundError:
            if (
                target.exists()
                or target.is_symlink()
                or resolution.exists()
                or resolution.is_symlink()
            ):
                raise CuratorImportError(
                    "description journal has a reply or resolution without its claim"
                ) from None
            return Dispatch(call, claim_id, released)
        try:
            stored = _read_reply(root, target, max_reply_bytes, schedule, call, approved)
        except FileNotFoundError:
            pass
        else:
            return Dispatch(call, claim_id, released, stored=stored)
        try:
            action = read_bounded_project_file(
                resolution, project_root=root, max_bytes=len(b"release"), require_single_link=True
            )
        except FileNotFoundError:
            return Dispatch(call, claim_id, released, held=True)
        if action == b"skip":
            return Dispatch(call, claim_id, released, skipped=True)
        if action != b"release":
            raise CuratorImportError("description call resolution is invalid")
        released = claim_id


def _dispatches(
    root: Path, directory: Path, settings: StoreDescriptionSettings, schedule: DescriptionSchedule
) -> tuple[DescriptionSchedule, list[Dispatch]]:
    rows = [_read_dispatch(root, directory, schedule, call) for call in schedule.calls]
    pending = {
        row.claim_id: row for row in rows if row.stored is None and not row.skipped and not row.held
    }
    if len(pending) > settings.max_calls:
        raise CuratorImportError(
            f"max_calls={settings.max_calls} is below {len(pending)} outstanding description calls"
        )
    calls = tuple(row.call for row in pending.values())
    require_description_reply_capacity(calls, settings.max_reply_bytes)
    return replace(
        schedule,
        calls=calls,
        released_claims=tuple(row.released for row in pending.values() if row.released is not None),
        full_schedule_sha256=schedule.sha256 if calls != schedule.calls else None,
    ), rows


def inspect_descriptions(
    root: Path,
    settings: StoreDescriptionSettings,
    schedule: DescriptionSchedule,
) -> tuple[DescriptionSchedule, list[dict[str, str]]]:
    if not schedule.calls:
        return schedule, []
    directory = _journal(root, settings)
    with _locked(root, directory):
        outstanding, rows = _dispatches(root, directory, settings, schedule)
    return outstanding, [
        {"request_sha256": row.call.sha256, "claim_id": row.claim_id} for row in rows if row.held
    ]


def resolve_description_call(
    root: Path, settings: StoreDescriptionSettings, claim_id: str, action: Resolution
) -> None:
    """Record an operator decision on one held attempt, without opening a sender."""
    if action not in ("release", "skip"):
        raise CuratorImportError("unknown description resolution")
    if len(claim_id) != 64 or any(char not in "0123456789abcdef" for char in claim_id):
        raise CuratorImportError("description claim ID must be a SHA-256 digest")
    directory = _journal(root, settings)
    with _locked(root, directory):
        claim = directory / f"description-{claim_id}.claim"
        try:
            _read_claim(root, claim)
        except FileNotFoundError:
            raise CuratorImportError("description claim does not exist") from None
        target = claim.with_suffix(".json")
        if target.exists() or target.is_symlink():
            raise CuratorImportError("description call already has a reply")
        if not _publish(root, claim.with_suffix(".resolution"), action.encode("ascii")):
            raise CuratorImportError("description call is already resolved")


def run_descriptions(
    root: Path,
    settings: StoreDescriptionSettings,
    schedule: DescriptionSchedule,
    approved_sha256: str | None,
    sources: Mapping[str, AssetSource],
    *,
    verify_input: Callable[[], None],
    open_sender: Callable[[], AbstractContextManager[DescriptionSender]] | None = None,
) -> tuple[dict[tuple[str, str], str | None], list[dict[str, Any]]]:
    """Read completed replies or consume a schedule once. An uncertain dispatch stays held."""
    verify_input()
    if not schedule.calls:
        if open_sender is not None and approved_sha256 != schedule.sha256:
            raise CuratorImportError("approved description schedule digest does not match")
        return {}, []
    directory = _journal(root, settings)
    descriptions: dict[tuple[str, str], str | None] = {}
    evidence: list[dict[str, Any]] = []
    with _locked(root, directory):
        outstanding, rows = _dispatches(root, directory, settings, schedule)
        if any(row.held for row in rows):
            raise CuratorImportError(
                "description call has an unresolved dispatch; plan to find its claim ID"
            )
        approval = outstanding.sha256
        if (
            open_sender is not None
            and approved_sha256 != approval
            and (outstanding.calls or approved_sha256 != schedule.sha256)
        ):
            raise CuratorImportError("approved description schedule digest does not match")
        if outstanding.calls:
            if open_sender is None:
                raise CuratorImportError(
                    "descriptions are incomplete; run the approved schedule before review"
                )
            with open_sender() as sender:
                by_sha = {source.sha256: source for source in sources.values()}
                sender.preflight(outstanding.calls, by_sha)
                verify_input()
                newly_stored: dict[str, _StoredReply] = {}
                for index, row in enumerate(rows):
                    if row.stored is not None or row.skipped:
                        continue
                    if row.claim_id in newly_stored:
                        rows[index] = replace(row, stored=newly_stored[row.claim_id])
                        continue
                    call_id = f"description-{row.claim_id}"
                    claim = directory / f"{call_id}.claim"
                    reservation = _CLAIM.pack(
                        bytes.fromhex(approval), bounded_ssize(settings.max_reply_bytes)
                    )
                    if not _publish(root, claim, reservation):
                        raise CuratorImportError("description call is already claimed")
                    completion = sender.send(row.call, call_id, by_sha)
                    receipt = _StoredReply(
                        schedule_sha256=approval,
                        planned_request_sha256=row.call.sha256,
                        completion=completion,
                    )
                    _validate_completion(
                        receipt, schedule, row.call, settings.max_reply_bytes, approval
                    )
                    if not _publish(
                        root, claim.with_suffix(".json"), canonical_json_bytes(receipt.model_dump())
                    ):
                        raise CuratorImportError("description reply already exists")
                    newly_stored[row.claim_id] = receipt
                    rows[index] = replace(row, stored=receipt)
        for row in rows:
            stored = row.stored
            call = row.call
            values = (
                {item.concept_id: None for item in call.items}
                if stored is None
                else validate_description_reply(
                    stored.completion.content, call, len(stored.completion.content.encode("utf-8"))
                )
            )
            descriptions.update({(call.folder, key): value for key, value in values.items()})
            evidence.append(
                description_evidence(
                    schedule,
                    call,
                    wire_request_sha256=None
                    if stored is None
                    else stored.completion.request_sha256,
                    reply_sha256=None if stored is None else stored.completion.reply_sha256,
                    skipped_claim=row.claim_id if row.skipped else None,
                )
            )
    return descriptions, evidence


def description_evidence(
    schedule: DescriptionSchedule,
    call: DescriptionCall,
    *,
    wire_request_sha256: str | None,
    reply_sha256: str | None,
    skipped_claim: str | None,
) -> dict[str, Any]:
    return {
        **call.report(),
        "provider": schedule.provider,
        "model": schedule.model,
        "wire_request_sha256": wire_request_sha256,
        "reply_sha256": reply_sha256,
        "skipped_claim": skipped_claim,
    }


def _validate_completion(
    stored: _StoredReply,
    schedule: DescriptionSchedule,
    call: DescriptionCall,
    max_reply_bytes: int,
    approved: str,
) -> None:
    completion = stored.completion
    if (
        stored.schedule_sha256 != approved
        or stored.planned_request_sha256 != call.sha256
        or completion.provider != schedule.provider
        or completion.model != schedule.model
    ):
        raise CuratorImportError("description reply binding mismatch")
    validate_description_reply(completion.content, call, max_reply_bytes)
    if sha256(completion.content.encode("utf-8")).hexdigest() != completion.reply_sha256:
        raise CuratorImportError("description reply digest mismatch")


def _read_reply(
    root: Path,
    target: Path,
    max_reply_bytes: int,
    schedule: DescriptionSchedule,
    call: DescriptionCall,
    approved: str,
) -> _StoredReply:
    # JSON escaping can expand control characters by six bytes. Add the exact fixed envelope.
    sample = _StoredReply(
        schedule_sha256=approved,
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
        max_bytes=envelope_size + 6 * max_reply_bytes,
        require_single_link=True,
    )
    try:
        stored = validate_json_bounded(_StoredReply, data, max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, ValidationError):
        raise CuratorImportError("stored description reply refused") from None
    if canonical_json_bytes(stored.model_dump()) != data:
        raise CuratorImportError("stored description reply is not canonical")
    _validate_completion(stored, schedule, call, max_reply_bytes, approved)
    return stored


def _read_claim(root: Path, claim: Path) -> tuple[str, int]:
    data = read_bounded_project_file(
        claim,
        project_root=root,
        max_bytes=_CLAIM.size,
        expected_bytes=_CLAIM.size,
        require_single_link=True,
    )
    approval, max_reply_bytes = _CLAIM.unpack(data)
    if not 0 < max_reply_bytes == bounded_ssize(max_reply_bytes):
        raise CuratorImportError("description claim reply allowance is invalid")
    return approval.hex(), max_reply_bytes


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
