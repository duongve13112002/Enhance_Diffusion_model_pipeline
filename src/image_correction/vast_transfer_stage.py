"""Approval-bound input staging for the existing Vast transfer producer and consumer."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import select
import shutil
import stat
import sys
import tarfile
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO, cast

from . import vast_flow_profile as flow
from . import vast_host as host
from .safe_artifact_io import read_at_most
from .wait_limits import bounded_wait

RECEIPT_SCHEMA = "vast-transfer-stage/1"
RECEIPT_PATH = ".cache/vast/transfer-stage-receipt.json"
_PENDING_ROOT = ".tmp/vast/transfer-stage"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_STAGING_ID = re.compile(r"[0-9a-f]{32}")
# Native Linux transfer paths must fit POSIX directory-entry and path byte limits.
_MAX_COMPONENT_BYTES = 255
_MAX_PATH_BYTES = 4095
# Bounded I/O granularity, matching the existing transfer producer's file hash reader.
_BLOCK_BYTES = 1 << 20

CheckTime = Callable[[], None]
ReadBlock = Callable[[int], bytes]


class TransferStageError(host.VastHostError):
    """A staged transfer cannot be authorized, verified or published."""


@dataclass(frozen=True)
class TransferTarget:
    destination: str
    spec: flow.FlowProfileSpec
    spec_sha256: str
    host_profile: host.HostProfile
    host_sha256: str


@dataclass(frozen=True)
class ApprovedManifest:
    raw: bytes
    sha256: str
    archive_sha256: str
    archive_bytes: int
    members: dict[str, tuple[int, str]]

    def receipt(self, target: TransferTarget, rental_epoch: str) -> dict[str, Any]:
        return {
            "schema": RECEIPT_SCHEMA,
            "rental_start_epoch": rental_epoch,
            "destination": target.destination,
            "host_sha256": target.host_sha256,
            "spec_sha256": target.spec_sha256,
            "manifest_sha256": self.sha256,
            "manifest_bytes": len(self.raw),
            "archive_sha256": self.archive_sha256,
            "archive_bytes": self.archive_bytes,
        }


@dataclass(frozen=True)
class TransferSnapshot:
    archive: Path
    manifest: ApprovedManifest
    target: TransferTarget


def _sha256(value: object) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise TransferStageError("a transfer SHA-256 must be 64 lowercase hexadecimal digits")
    return value


def _integer(value: object, *, positive: bool = False) -> int:
    if type(value) is not int or value < int(positive):
        raise TransferStageError("a transfer size is invalid")
    return value


def _object(raw: bytes) -> dict[str, Any]:
    if len(raw) > flow.MAX_JSON_FILE_BYTES:
        raise TransferStageError("transfer JSON exceeds its parser bound")
    try:
        value = flow._loads_bounded(raw.decode("utf-8"), object_pairs_hook=flow._no_duplicates)
    except (UnicodeError, ValueError) as error:
        raise TransferStageError("transfer JSON is invalid") from error
    if not isinstance(value, dict):
        raise TransferStageError("transfer JSON must be an object")
    return value


def _portable(value: object, label: str, prefixes: tuple[str, ...]) -> str:
    try:
        relative = flow.relative_path(value, label, prefixes=prefixes)
    except flow.FlowProfileError as error:
        raise TransferStageError(f"{label} is not a registered portable path") from error
    if (
        any(
            len(part) > _MAX_COMPONENT_BYTES
            or part.endswith(".")
            or PureWindowsPath(part).is_reserved()
            for part in relative.split("/")
        )
        or len(relative) > _MAX_PATH_BYTES
    ):
        raise TransferStageError(f"{label} is not a registered portable path")
    return relative


def _inside(root: Path, relative: str) -> Path:
    """Reject redirected components, even when their resolved target stays inside the root."""

    resolved = host.resolve_in_root(root, relative)
    candidate = root.resolve()
    for part in relative.split("/"):
        candidate = candidate / part
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            raise TransferStageError("a transfer path contains a link")
    if candidate.resolve() != resolved:
        raise TransferStageError("a transfer path has changed")
    return candidate


@contextmanager
def _regular_file(path: Path) -> Iterator[BinaryIO]:
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise TransferStageError("transfer input must be a single regular file")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not os.path.samestat(before, opened):
            raise TransferStageError("transfer input changed while opening")
        yield handle
        if (
            not os.path.samestat(opened, path.lstat())
            or opened.st_size != os.fstat(handle.fileno()).st_size
            or opened.st_mtime_ns != os.fstat(handle.fileno()).st_mtime_ns
        ):
            raise TransferStageError("transfer input changed while reading")


def _bounded_file(path: Path, limit: int) -> bytes:
    with _regular_file(path) as handle:
        raw = read_at_most(handle, limit + 1)
    if len(raw) > limit:
        raise TransferStageError("transfer metadata exceeds its parser bound")
    return raw


def _overlaps(first: str, second: str) -> bool:
    a, b = first.casefold(), second.casefold()
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def transfer_destination(profile: host.HostProfile) -> str | None:
    effective = {**profile.inputs, **profile.prompts}
    value = effective.get("transfer_dir")
    return None if value is None else _portable(value, "transfer destination", ("runs",))


def _verify_place_consumer(profile: host.HostProfile, destination: str) -> None:
    place = next((step for step in profile.steps if step.step_id == "place-transfer"), None)
    effective = {**profile.inputs, **profile.prompts}
    if place is None or {"root", "python"} & effective.keys():
        raise TransferStageError("the place-transfer step lacks its checkout binding")
    # Profile strings refuse NUL. These in-memory sentinels therefore prove that
    # the formatter used the runtime placeholders, even for a literal alias.
    root_marker = "\x00root"
    python_marker = "\x00python"
    context = {"root": root_marker, "python": python_marker, **effective}
    command = host.format_command(place.command, context)
    requirements = host.format_command(place.requires_files, context)
    if command[:4] != [python_marker, "-B", "-m", "image_correction.vast_flow_profile"]:
        raise TransferStageError("the place-transfer step lacks its consumer binding")
    try:
        # Apply the same parser as the consumer, including equals and abbreviated options.
        # Parser errors and help must not echo untrusted command arguments.
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            args = flow.build_parser().parse_args(command[4:])
    except SystemExit as error:
        raise TransferStageError("the place-transfer command is invalid") from error
    if (
        args.command != "place-transfer"
        or args.project_root != root_marker
        or args.spec != flow.DEFAULT_SPEC
        or args.input_dir != destination
        or f"{destination}/{flow.TRANSFER_MANIFEST}" not in requirements
    ):
        raise TransferStageError(
            "the selected place-transfer step does not consume the destination"
        )


def load_target(root: Path, profile_path: str) -> TransferTarget:
    profile_path = _portable(profile_path, "host profile path", ("configs",))
    profile_bytes = _bounded_file(_inside(root, profile_path), host.MAX_PROFILE_BYTES)
    spec_bytes = _bounded_file(_inside(root, flow.DEFAULT_SPEC), flow.MAX_SPEC_BYTES)
    profile = host.parse_host_profile(_object(profile_bytes))
    spec = flow.parse_spec(_object(spec_bytes))
    destination = transfer_destination(profile)
    if destination is None:
        raise TransferStageError("the host profile has no transfer destination")
    if any(
        _overlaps(destination, item)
        for item in ("runs/vast", "runs/vast-inputs", *(entry.path for entry in spec.transfer))
    ):
        raise TransferStageError("the transfer destination overlaps another registered path")
    _verify_place_consumer(profile, destination)
    _inside(root, destination)
    return TransferTarget(
        destination,
        spec,
        hashlib.sha256(spec_bytes).hexdigest(),
        profile,
        hashlib.sha256(profile_bytes).hexdigest(),
    )


def validate_manifest(
    raw: bytes, approved_sha256: str, spec: flow.FlowProfileSpec
) -> ApprovedManifest:
    digest = _sha256(approved_sha256)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise TransferStageError("the transfer manifest differs from its approval")
    data = _object(raw)
    if set(data) != {"schema", "archive_sha256", "archive_bytes", "files", "skipped_optional"}:
        raise TransferStageError("the transfer manifest has unexpected fields")
    if data["schema"] != flow.TRANSFER_SCHEMA:
        raise TransferStageError("the transfer manifest schema is invalid")
    rows = data["files"]
    skipped = data["skipped_optional"]
    if not isinstance(rows, list) or not rows or not isinstance(skipped, list):
        raise TransferStageError("the transfer manifest file list is invalid")
    members: dict[str, tuple[int, str]] = {}
    # Component nodes bind case aliases and file/directory conflicts in linear path space.
    children: dict[tuple[int, str], tuple[int, str]] = {}
    directories: set[int] = set()
    terminals: set[int] = set()
    represented: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "size", "sha256"}:
            raise TransferStageError("a transfer manifest member is malformed")
        name = _portable(row["path"], "manifest member", flow.TRANSFER_PREFIXES)
        owners = [
            entry.path
            for entry in spec.transfer
            if (entry.kind == "file" and name == entry.path)
            or (entry.kind == "dir" and name.startswith(entry.path + "/"))
        ]
        if len(owners) != 1:
            raise TransferStageError("a transfer manifest member is unregistered")
        node = 0
        for part in name.split("/"):
            if node in terminals:
                raise TransferStageError("transfer manifest files overlap")
            directories.add(node)
            node, spelling = children.setdefault((node, part.casefold()), (len(children) + 1, part))
            if spelling != part:
                raise TransferStageError("transfer manifest paths have conflicting case aliases")
        if node in terminals or node in directories:
            raise TransferStageError("a transfer manifest member is duplicated or overlaps")
        terminals.add(node)
        represented.add(owners[0])
        members[name] = (_integer(row["size"]), _sha256(row["sha256"]))
    if any(entry.required and entry.path not in represented for entry in spec.transfer):
        raise TransferStageError("the transfer manifest lacks a required registration")
    expected_skips = [
        entry.path
        for entry in spec.transfer
        if not entry.required and entry.path not in represented
    ]
    if not all(isinstance(item, str) for item in skipped) or sorted(skipped) != sorted(
        expected_skips
    ):
        raise TransferStageError("the transfer manifest optional coverage is inconsistent")
    return ApprovedManifest(
        raw,
        digest,
        _sha256(data["archive_sha256"]),
        _integer(data["archive_bytes"], positive=True),
        members,
    )


def _copy_and_hash(
    read: ReadBlock, write: Callable[[bytes], int | None], size: int, check_time: CheckTime
) -> str:
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        check_time()
        chunk = read(min(remaining, _BLOCK_BYTES))
        if not chunk or len(chunk) > remaining:
            raise TransferStageError("the transfer stream has the wrong size")
        written = write(chunk)
        if written is not None and written != len(chunk):
            raise TransferStageError("a transfer write was incomplete")
        digest.update(chunk)
        remaining -= len(chunk)
    check_time()
    if read(1):
        raise TransferStageError("the transfer stream exceeds its approved size")
    check_time()
    return digest.hexdigest()


class _CappedTarReader:
    """Tarfile may read PAX metadata in one call; regular file reads are chunked."""

    def __init__(self, handle: BinaryIO, check_time: CheckTime) -> None:
        self.handle = handle
        self.check_time = check_time
        self.header_remaining: int | None = flow.MAX_JSON_FILE_BYTES

    def read(self, size: int = -1) -> bytes:
        if (
            size < 0
            or size > flow.MAX_JSON_FILE_BYTES
            or (self.header_remaining is not None and size > self.header_remaining)
        ):
            raise TransferStageError("transfer tar metadata exceeds its parser bound")
        self.check_time()
        data = self.handle.read(size)
        if self.header_remaining is not None:
            self.header_remaining -= len(data)
        self.check_time()
        return data

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        return self.handle.seek(offset, whence)

    def tell(self) -> int:
        return self.handle.tell()


def _validate_tar(path: Path, approved: ApprovedManifest, check_time: CheckTime) -> None:
    seen: set[str] = set()
    with path.open("rb") as raw:
        reader = _CappedTarReader(raw, check_time)
        _validate_tar_members(raw, reader, approved, check_time, seen)


def _validate_tar_members(
    raw: BinaryIO,
    reader: _CappedTarReader,
    approved: ApprovedManifest,
    check_time: CheckTime,
    seen: set[str],
) -> None:
    # The uncompressed reader uses only read, seek and tell from this bounded adapter.
    with tarfile.open(mode="r:", fileobj=cast(BinaryIO, reader)) as archive:
        expected_offset = 0
        for member in archive:
            check_time()
            name = _portable(member.name, "tar member", flow.TRANSFER_PREFIXES)
            expected = approved.members.get(name)
            if (
                expected is None
                or name in seen
                or member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                or member.sparse is not None
                or archive.pax_headers
                or not set(member.pax_headers) <= {"path", "size"}
                or member.size != expected[0]
                or member.linkname
                or member.offset != expected_offset
            ):
                raise TransferStageError("a tar member is unapproved, redirected or duplicated")
            _validate_tar_header(raw, member)
            reader.header_remaining = None
            source = archive.extractfile(member)
            if source is None:
                raise TransferStageError("a tar member could not be read")
            with source:
                if (
                    _copy_and_hash(source.read, lambda _: None, member.size, check_time)
                    != expected[1]
                ):
                    raise TransferStageError("a tar member differs from its approved digest")
            seen.add(name)
            position = raw.tell()
            raw.seek(member.offset_data + member.size)
            padding = (-member.size) % tarfile.BLOCKSIZE
            if any(raw.read(padding)):
                raise TransferStageError("transfer tar contains unrelated padding")
            expected_offset = member.offset_data + member.size + padding
            raw.seek(position)
            reader.header_remaining = flow.MAX_JSON_FILE_BYTES
        if seen != approved.members.keys() or archive.offset != expected_offset:
            raise TransferStageError("tar coverage differs from the transfer manifest")
        raw.seek(archive.offset)
        tail_size = 0
        while True:
            check_time()
            block = raw.read(_BLOCK_BYTES)
            if not block:
                break
            tail_size += len(block)
            if any(block):
                raise TransferStageError("transfer tar contains unrelated trailing bytes")
        if tail_size < 2 * tarfile.BLOCKSIZE:
            raise TransferStageError("transfer tar end records are missing")


def _validate_tar_header(raw: BinaryIO, member: tarfile.TarInfo) -> None:
    """Accept ordinary headers and the producer's one canonical PAX extension."""

    position = raw.tell()
    raw.seek(member.offset)
    extra = member.offset_data - member.offset - tarfile.BLOCKSIZE
    if extra < 0 or extra > flow.MAX_JSON_FILE_BYTES:
        raise TransferStageError("transfer tar metadata exceeds its parser bound")
    if extra:
        canonical = member.tobuf(format=tarfile.PAX_FORMAT, encoding="utf-8", errors="strict")
        extension = canonical[: -tarfile.BLOCKSIZE]
        if not member.pax_headers or len(extension) != extra or raw.read(extra) != extension:
            raise TransferStageError("transfer tar contains unsupported metadata")
    elif member.pax_headers:
        raise TransferStageError("transfer tar contains unsupported metadata")
    header = tarfile.TarInfo.frombuf(raw.read(tarfile.BLOCKSIZE), "utf-8", "strict")
    if header.type not in (tarfile.REGTYPE, tarfile.AREGTYPE):
        raise TransferStageError("transfer tar contains unsupported metadata")
    raw.seek(position)


@contextmanager
def verified_snapshot(
    root: Path,
    source_dir: str,
    approved_sha256: str,
    profile_path: str,
    expected_host: host.HostProfile,
    scratch_parent: Path,
    check_time: CheckTime,
) -> Iterator[TransferSnapshot]:
    """Validate and copy the pair privately before any connection is attempted."""

    try:
        target = load_target(root, profile_path)
        if target.host_profile != expected_host:
            raise TransferStageError("the selected host profile changed before transfer")
        source = _inside(root, _portable(source_dir, "transfer source directory", ("runs",)))
        if not source.is_dir() or {path.name for path in source.iterdir()} != {
            flow.TRANSFER_MANIFEST,
            flow.TRANSFER_ARCHIVE,
        }:
            raise TransferStageError(
                "the transfer source directory must contain exactly the approved pair"
            )
        manifest_path = _inside(root, f"{source_dir}/{flow.TRANSFER_MANIFEST}")
        archive_path = _inside(root, f"{source_dir}/{flow.TRANSFER_ARCHIVE}")
        approved = validate_manifest(
            _bounded_file(manifest_path, flow.MAX_JSON_FILE_BYTES), approved_sha256, target.spec
        )
        if archive_path.stat().st_size != approved.archive_bytes:
            raise TransferStageError("the transfer archive size differs from its manifest")
        check_time()
        relative_scratch = _portable(
            scratch_parent.relative_to(root.resolve()).as_posix(), "transfer scratch", (".tmp",)
        )
        scratch_parent = _inside(root, relative_scratch)
        scratch_parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(scratch_parent).free < approved.archive_bytes:
            raise TransferStageError("insufficient disk for the approved transfer snapshot")
        with tempfile.TemporaryDirectory(prefix="transfer-", dir=scratch_parent) as temporary:
            snapshot = Path(temporary) / flow.TRANSFER_ARCHIVE
            with _regular_file(archive_path) as source_file, snapshot.open("xb") as output:
                digest = _copy_and_hash(
                    source_file.read, output.write, approved.archive_bytes, check_time
                )
            if digest != approved.archive_sha256:
                raise TransferStageError("the transfer archive differs from its approved digest")
            _validate_tar(snapshot, approved, check_time)
            if (
                hashlib.sha256(_bounded_file(manifest_path, flow.MAX_JSON_FILE_BYTES)).hexdigest()
                != approved.sha256
            ):
                raise TransferStageError("the transfer manifest changed during inspection")
            check_time()
            yield TransferSnapshot(snapshot, approved, target)
    except (
        flow.FlowProfileError,
        tarfile.TarError,
        OSError,
        UnicodeError,
        RecursionError,
    ) as error:
        raise TransferStageError("the transfer source could not be safely verified") from error


def parse_receipt(raw: bytes, target: TransferTarget, rental_epoch: str) -> dict[str, Any] | None:
    record = _object(raw)
    if record == {"status": "absent"}:
        return None
    if set(record) != {
        "schema",
        "rental_start_epoch",
        "destination",
        "host_sha256",
        "spec_sha256",
        "manifest_sha256",
        "manifest_bytes",
        "archive_sha256",
        "archive_bytes",
    } or (
        record["schema"] != RECEIPT_SCHEMA
        or record["rental_start_epoch"] != rental_epoch
        or record["destination"] != target.destination
        or record["host_sha256"] != target.host_sha256
        or record["spec_sha256"] != target.spec_sha256
    ):
        raise TransferStageError("the transfer receipt lacks its original approval binding")
    _sha256(record["manifest_sha256"])
    _sha256(record["archive_sha256"])
    if _integer(record["manifest_bytes"], positive=True) > flow.MAX_JSON_FILE_BYTES:
        raise TransferStageError("the transfer receipt has an invalid manifest size")
    _integer(record["archive_bytes"], positive=True)
    return record


def _link_owned(source: Path, target: Path, owned: dict[Path, os.stat_result]) -> None:
    # A completed link may be followed by an interruption before os.link returns.
    # Record the source inode first, and preserve any pre-existing target.
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError("the transfer publication target already exists")
    owned[target] = source.lstat()
    os.link(source, target, follow_symlinks=False)


def _write_exclusive(path: Path, data: bytes, owned: dict[Path, os.stat_result]) -> None:
    # A private same-filesystem file gives rollback an identity before publication,
    # including interruptions between the exclusive create and the caller's return.
    with _private_write_directory(path.parent) as temporary:
        source = temporary / "payload"
        with source.open("xb") as handle:
            if handle.write(data) != len(data):
                raise TransferStageError("a transfer metadata write was incomplete")
        _link_owned(source, path, owned)


def _unlink_owned(path: Path, identity: os.stat_result) -> None:
    try:
        current = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(current.st_mode) or not os.path.samestat(identity, current):
        raise TransferStageError("a transfer scratch file no longer has its recorded identity")
    path.unlink()


def _note_cleanup_failure(primary: BaseException) -> None:
    # add_note is available on controller Python 3.11+, but the host may use 3.10.
    note = getattr(primary, "add_note", None)
    if note is not None:
        note("transfer cleanup could not confirm removal of all owned paths")


@contextmanager
def _private_write_directory(parent: Path) -> Iterator[Path]:
    directory = tempfile.TemporaryDirectory(prefix=".transfer-write-", dir=parent)
    try:
        yield Path(directory.name)
    except BaseException as error:
        try:
            directory.cleanup()
        except BaseException:
            _note_cleanup_failure(error)
        raise
    else:
        directory.cleanup()


def _cleanup_files(files: dict[Path, os.stat_result], primary: BaseException | None = None) -> None:
    first = primary
    for path, original in reversed(tuple(files.items())):
        try:
            _unlink_owned(path, original)
        except BaseException as error:
            if first is None:
                first = error
            else:
                _note_cleanup_failure(first)
    if primary is None and first is not None:
        raise first


def _cleanup_owned(
    directory: Path,
    identity: os.stat_result,
    files: dict[Path, os.stat_result],
    primary: BaseException | None = None,
) -> None:
    try:
        if not os.path.samestat(identity, directory.lstat()):
            raise TransferStageError("the transfer scratch directory identity changed")
        _cleanup_files(files, primary)
        directory.rmdir()
    except BaseException:
        if primary is None:
            raise
        _note_cleanup_failure(primary)


class TransferReceiver:
    """Host-private pending files and one exact, create-only public pair."""

    def __init__(
        self, root: Path, target: TransferTarget, rental_epoch: str, check_time: CheckTime
    ) -> None:
        self.root = root
        self.target = target
        self.rental_epoch = rental_epoch
        self.check_time = check_time

    def _pending(self, staging_id: str) -> Path:
        if not _STAGING_ID.fullmatch(staging_id):
            raise TransferStageError("the transfer staging identity is invalid")
        return _inside(self.root, f"{_PENDING_ROOT}/{staging_id}")

    def _receipt_path(self) -> Path:
        return _inside(self.root, RECEIPT_PATH)

    def _destination(self) -> Path:
        return _inside(self.root, self.target.destination)

    def proof(self) -> dict[str, Any] | None:
        self.check_time()
        receipt_path = self._receipt_path()
        if not receipt_path.exists():
            return None
        record = parse_receipt(
            _bounded_file(receipt_path, flow.MAX_JSON_FILE_BYTES), self.target, self.rental_epoch
        )
        if record is None:
            raise TransferStageError("the durable transfer approval is invalid")
        manifest = validate_manifest(
            _bounded_file(
                _inside(self.root, f"{self.target.destination}/{flow.TRANSFER_MANIFEST}"),
                flow.MAX_JSON_FILE_BYTES,
            ),
            record["manifest_sha256"],
            self.target.spec,
        )
        if record != manifest.receipt(self.target, self.rental_epoch):
            raise TransferStageError("the durable transfer approval differs from its manifest")
        archive = _inside(self.root, f"{self.target.destination}/{flow.TRANSFER_ARCHIVE}")
        with _regular_file(archive) as source:
            digest = _copy_and_hash(
                source.read, lambda _: None, manifest.archive_bytes, self.check_time
            )
        if digest != manifest.archive_sha256:
            raise TransferStageError("the published transfer archive differs from its approval")
        self.check_time()
        return record

    def prepare(self, staging_id: str, approved_sha256: str, raw: bytes) -> dict[str, Any]:
        self.check_time()
        manifest = validate_manifest(raw, approved_sha256, self.target.spec)
        record = manifest.receipt(self.target, self.rental_epoch)
        destination = self._destination()
        if destination.exists() or self._receipt_path().exists():
            if self.proof() != record:
                raise TransferStageError(
                    "the transfer destination already contains different state"
                )
            return record
        pending = self._pending(staging_id)
        pending.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(pending.parent).free < manifest.archive_bytes:
            raise TransferStageError("insufficient host disk for the approved transfer")
        self.check_time()
        pending.mkdir(mode=0o700)
        identity = pending.lstat()
        files: dict[Path, os.stat_result] = {}
        try:
            path = pending / flow.TRANSFER_MANIFEST
            _write_exclusive(path, raw, files)
            owner = pending / "approval.json"
            _write_exclusive(owner, json.dumps(record, sort_keys=True).encode(), files)
            self.check_time()
            return {"status": "prepared"}
        except BaseException as error:
            _cleanup_owned(pending, identity, files, error)
            raise

    @contextmanager
    def _claim(
        self, staging_id: str, approved_sha256: str
    ) -> Iterator[tuple[Path, dict[Path, os.stat_result], ApprovedManifest]]:
        pending = self._pending(staging_id)
        identity = pending.lstat()
        source = pending / flow.TRANSFER_MANIFEST
        owner = pending / "approval.json"
        manifest = validate_manifest(
            _bounded_file(source, flow.MAX_JSON_FILE_BYTES), approved_sha256, self.target.spec
        )
        if _object(_bounded_file(owner, flow.MAX_JSON_FILE_BYTES)) != manifest.receipt(
            self.target, self.rental_epoch
        ):
            raise TransferStageError("the pending transfer lacks its approval binding")
        files = {source: source.lstat(), owner: owner.lstat()}
        self.check_time()
        claim = pending / "claim"
        claim_owned: dict[Path, os.stat_result] = {}
        acquired = False
        try:
            _write_exclusive(claim, b"claimed\n", claim_owned)
            acquired = True
            files.update(claim_owned)
            yield pending, files, manifest
        except BaseException as error:
            if acquired:
                files.update(claim_owned)
                _cleanup_owned(pending, identity, files, error)
            else:
                # A conflicting claim belongs to another receiver; never remove its inputs.
                _cleanup_files(claim_owned, error)
            raise
        else:
            _cleanup_owned(pending, identity, files)

    def abort(self, staging_id: str, approved_sha256: str) -> None:
        if not self._pending(staging_id).exists():
            return
        with self._claim(staging_id, approved_sha256):
            pass

    def _publish(self, pending: Path) -> None:
        destination = self._destination()
        destination.parent.mkdir(parents=True, exist_ok=True)
        receipt = self._receipt_path()
        self.check_time()
        destination.mkdir()
        identity = destination.lstat()
        linked: dict[Path, os.stat_result] = {}
        try:
            pairs = (
                (pending / flow.TRANSFER_ARCHIVE, destination / flow.TRANSFER_ARCHIVE),
                (pending / "approval.json", receipt),
                (pending / flow.TRANSFER_MANIFEST, destination / flow.TRANSFER_MANIFEST),
            )
            for source, target in pairs:
                self.check_time()
                _link_owned(source, target, linked)
            self.check_time()
        except BaseException as error:
            # The manifest is the commit point and is the first item removed on rollback.
            _cleanup_files(linked, error)
            _cleanup_owned(destination, identity, {}, error)
            raise

    def receive(self, staging_id: str, approved_sha256: str, read: ReadBlock) -> None:
        with self._claim(staging_id, approved_sha256) as (pending, files, manifest):
            archive_path = pending / flow.TRANSFER_ARCHIVE
            with _private_write_directory(pending) as temporary:
                source = temporary / flow.TRANSFER_ARCHIVE
                with source.open("xb") as stream:
                    digest = _copy_and_hash(
                        read, stream.write, manifest.archive_bytes, self.check_time
                    )
                if digest != manifest.archive_sha256:
                    raise TransferStageError("the received archive differs from its approval")
                _validate_tar(source, manifest, self.check_time)
                _link_owned(source, archive_path, files)
            self.check_time()
            self._publish(pending)


def _read_manifest(read: ReadBlock, check_time: CheckTime) -> bytes:
    raw = bytearray()
    while len(raw) <= flow.MAX_JSON_FILE_BYTES:
        check_time()
        block = read(min(_BLOCK_BYTES, flow.MAX_JSON_FILE_BYTES + 1 - len(raw)))
        if not block:
            break
        raw.extend(block)
    if len(raw) > flow.MAX_JSON_FILE_BYTES:
        raise TransferStageError("transfer manifest exceeds its parser bound")
    check_time()
    return bytes(raw)


def _host_cutoff(
    root: Path, target: TransferTarget, rental_epoch: str, cutoff_epoch: str, *, evidence: bool
) -> float:
    origin = host._read_rental_start(host._rental_marker_path(root))
    if str(origin.epoch) != rental_epoch or not host._RENTAL_EPOCH_PATTERN.fullmatch(cutoff_epoch):
        raise TransferStageError("the transfer cutoff lacks the original rental identity")
    session = target.host_profile.session
    allowed = session.deadline_minutes
    if not evidence:
        allowed -= session.finish_reserve_minutes
    sample = host._boot_seconds()
    age = origin.elapsed(sample)
    return sample + min(allowed * 60, int(cutoff_epoch) - origin.epoch) - age


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "receive", "abort", "proof"))
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--host-profile", required=True)
    parser.add_argument("--host-sha256", required=True)
    parser.add_argument("--spec-sha256", required=True)
    parser.add_argument("--rental-start-epoch", required=True)
    parser.add_argument("--cutoff-epoch", required=True)
    parser.add_argument("--staging-id")
    parser.add_argument("--manifest-sha256")
    args = parser.parse_args(argv)
    try:
        root = Path(args.project_root).resolve()
        target = load_target(root, args.host_profile)
        if target.host_sha256 != args.host_sha256 or target.spec_sha256 != args.spec_sha256:
            raise TransferStageError(
                "the staged host profile or transfer spec differs from approval"
            )
        deadline = _host_cutoff(
            root,
            target,
            args.rental_start_epoch,
            args.cutoff_epoch,
            evidence=args.action == "proof",
        )

        def check_time() -> None:
            if host._boot_seconds() >= deadline:
                raise TransferStageError("the transfer operation reached its cutoff")

        def read(size: int) -> bytes:
            check_time()
            descriptor = sys.stdin.fileno()
            ready, _, _ = select.select(
                [descriptor], [], [], bounded_wait(max(0.0, deadline - host._boot_seconds()))
            )
            check_time()
            if not ready:
                raise TransferStageError("the transfer stream reached its cutoff")
            return os.read(descriptor, size)

        receiver = TransferReceiver(root, target, args.rental_start_epoch, check_time)
        if args.action == "proof":
            result = receiver.proof() or {"status": "absent"}
        else:
            if args.staging_id is None or args.manifest_sha256 is None:
                raise TransferStageError(
                    "the transfer command requires its staging identity and approval"
                )
            if args.action == "prepare":
                result = receiver.prepare(
                    args.staging_id, args.manifest_sha256, _read_manifest(read, check_time)
                )
            elif args.action == "receive":
                receiver.receive(args.staging_id, args.manifest_sha256, read)
                result = {"status": "received"}
            else:
                receiver.abort(args.staging_id, args.manifest_sha256)
                result = {"status": "aborted"}
        check_time()
        print(json.dumps(result, sort_keys=True))
        return 0
    except (
        host.VastHostError,
        flow.FlowProfileError,
        tarfile.TarError,
        OSError,
        UnicodeError,
        RecursionError,
    ) as error:
        # Never print untrusted path names, payload bytes or remote environment state.
        message = (
            str(error)
            if isinstance(error, TransferStageError)
            else "transfer host operation failed"
        )
        print(f"vast_transfer_stage: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
