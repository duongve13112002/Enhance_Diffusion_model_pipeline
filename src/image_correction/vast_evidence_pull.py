"""Read-only evidence return from an explicitly selected supervised Vast host."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import select
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from . import vast_flow_profile as flow
from . import vast_host as host
from . import vast_transfer_stage as transfer
from .wait_limits import bounded_wait

SCHEMA = "vast-supervised-evidence/1"
ROLE = "supervised-host-evidence"
# Preserve the ordinary pull's path grammar in the separate collector.
EVIDENCE_PATH = re.compile(r"^runs/[A-Za-z0-9._][A-Za-z0-9._/-]{0,255}$")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_BLOCK_BYTES = transfer._BLOCK_BYTES


class EvidencePullError(host.VastHostError):
    """An evidence inventory or retrieval cannot be verified."""


def encode(document: object) -> bytes:
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(raw) > flow.MAX_JSON_FILE_BYTES:
        raise EvidencePullError("evidence metadata exceeds its parser bound")
    return raw


def _positive(value: object) -> int:
    if type(value) is not int or value <= 0:
        raise EvidencePullError("evidence limits must be positive integers")
    return value


@dataclass(frozen=True)
class Limits:
    total_files: int
    total_bytes: int
    batch_files: int
    batch_bytes: int

    def __post_init__(self) -> None:
        for value in (self.total_files, self.total_bytes, self.batch_files, self.batch_bytes):
            _positive(value)

    def document(self) -> dict[str, int]:
        return {
            "total_files": self.total_files,
            "total_bytes": self.total_bytes,
            "batch_files": self.batch_files,
            "batch_bytes": self.batch_bytes,
        }

    @classmethod
    def parse(cls, value: object) -> Limits:
        if not isinstance(value, dict) or set(value) != {
            "total_files",
            "total_bytes",
            "batch_files",
            "batch_bytes",
        }:
            raise EvidencePullError("evidence limits are missing or malformed")
        return cls(
            _positive(value["total_files"]),
            _positive(value["total_bytes"]),
            _positive(value["batch_files"]),
            _positive(value["batch_bytes"]),
        )


@dataclass(frozen=True)
class Member:
    path: str
    size: int
    sha256: str

    def document(self) -> dict[str, Any]:
        return {"path": self.path, "size": self.size, "sha256": self.sha256}


def evidence_path(value: object) -> str:
    if not isinstance(value, str) or not EVIDENCE_PATH.fullmatch(value):
        raise EvidencePullError("an evidence path is not a plain runs/ path")
    return transfer._portable(value, "evidence path", ("runs",))


class _Names:
    """Reject aliases at every component, not just duplicate whole file names."""

    def __init__(self) -> None:
        self.entries: dict[tuple[int, str], tuple[int, str, bool]] = {}
        self.path_bytes = 0

    def add(self, path: str, *, directory: bool) -> None:
        parts = path.split("/")
        parent = 0
        for index, part in enumerate(parts):
            key = (parent, part.casefold())
            is_dir = index < len(parts) - 1 or directory
            previous = self.entries.get(key)
            if previous is not None:
                parent, spelling, previous_dir = previous
                if spelling != part or previous_dir != is_dir or not is_dir:
                    raise EvidencePullError("evidence names overlap or have conflicting aliases")
            else:
                self.path_bytes += len(part) + 1
                if self.path_bytes > flow.MAX_JSON_FILE_BYTES:
                    raise EvidencePullError("evidence paths exceed the metadata parser bound")
                parent = len(self.entries) + 1
                self.entries[key] = (parent, part, is_dir)


def parse_members(value: object, limits: Limits, *, batch: bool = False) -> list[Member]:
    if not isinstance(value, list):
        raise EvidencePullError("evidence members must be an array")
    count_limit = min(limits.total_files, limits.batch_files) if batch else limits.total_files
    bytes_limit = min(limits.total_bytes, limits.batch_bytes) if batch else limits.total_bytes
    if len(value) > count_limit:
        raise EvidencePullError("evidence exceeds its file count limit")
    names = _Names()
    members: list[Member] = []
    total = 0
    for row in value:
        if not isinstance(row, dict) or set(row) != {"path", "size", "sha256"}:
            raise EvidencePullError("an evidence member is malformed")
        path = evidence_path(row["path"])
        names.add(path, directory=False)
        size = row["size"]
        if type(size) is not int or not 0 <= size <= limits.batch_bytes:
            raise EvidencePullError("an evidence file exceeds its byte limit")
        total += size
        if total > bytes_limit:
            raise EvidencePullError("evidence exceeds its total byte limit")
        members.append(Member(path, size, transfer._sha256(row["sha256"])))
    if members != sorted(members, key=lambda member: member.path):
        raise EvidencePullError("evidence members are not in canonical order")
    return members


def batches(members: Sequence[Member], limits: Limits) -> Iterator[list[Member]]:
    current: list[Member] = []
    total = 0
    for member in members:
        if not 0 <= member.size <= limits.batch_bytes:
            raise EvidencePullError("an evidence file exceeds its byte limit")
        if current and (
            len(current) == limits.batch_files or total + member.size > limits.batch_bytes
        ):
            yield current
            current, total = [], 0
        current.append(member)
        total += member.size
    if current:
        yield current


def _pair_paths(target: transfer.TransferTarget) -> tuple[str, str]:
    return (
        f"{target.destination}/{flow.TRANSFER_MANIFEST}",
        f"{target.destination}/{flow.TRANSFER_ARCHIVE}",
    )


def _pair_names(target: transfer.TransferTarget, approval: dict[str, Any] | None) -> dict[str, int]:
    if approval is None:
        return {}
    manifest, archive = _pair_paths(target)
    return {manifest: approval["manifest_bytes"], archive: approval["archive_bytes"]}


def parse_inventory(
    raw: bytes,
    binding: dict[str, Any],
    target: transfer.TransferTarget,
    approval: dict[str, Any] | None,
    limits: Limits,
) -> list[Member]:
    data = transfer._object(raw)
    if (
        set(data) != {"schema", "binding", "excluded", "files", "total_bytes"}
        or data["schema"] != SCHEMA
        or encode(data["binding"]) != encode(binding)
        or encode(data["excluded"]) != encode(approval)
    ):
        raise EvidencePullError("the evidence inventory lacks its collection binding")
    members = parse_members(data["files"], limits)
    if (
        not members
        or type(data["total_bytes"]) is not int
        or data["total_bytes"] != sum(member.size for member in members)
        or any(member.path in _pair_paths(target) for member in members)
    ):
        raise EvidencePullError("the evidence inventory is incomplete or inconsistent")
    return members


def inventory(
    root: Path,
    target: transfer.TransferTarget,
    binding: dict[str, Any],
    approval: dict[str, Any] | None,
    limits: Limits,
    check_time: transfer.CheckTime,
) -> bytes:
    """Inventory all ordinary runs files. No remote writes or silent path omissions."""
    if approval is not None:
        receiver = transfer.TransferReceiver(root, target, binding["epoch"], check_time)
        if encode(receiver.proof()) != encode(approval):
            raise EvidencePullError("the current transfer pair differs from its local approval")
    elif any(
        transfer._inside(root, path).exists()
        for path in (*_pair_paths(target), transfer.RECEIPT_PATH)
    ):
        raise EvidencePullError("the registered transfer pair has no matching local approval")
    omitted = _pair_names(target, approval)
    found_omitted: set[str] = set()
    names = _Names()
    members: list[Member] = []
    total = 0
    metadata_bytes = 0

    def visit(directory: Path) -> None:
        nonlocal total, metadata_bytes
        check_time()
        directory = transfer._inside(root, directory.relative_to(root).as_posix())
        if not stat.S_ISDIR(directory.lstat().st_mode):
            raise EvidencePullError("an evidence directory changed during inventory")
        with os.scandir(directory) as entries:
            for entry in entries:
                check_time()
                relative = evidence_path(Path(entry.path).relative_to(root).as_posix())
                path = transfer._inside(root, relative)
                info = path.lstat()
                directory_entry = stat.S_ISDIR(info.st_mode)
                names.add(relative, directory=directory_entry)
                if directory_entry:
                    visit(path)
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise EvidencePullError("runs contains a non-plain evidence entry")
                if relative in omitted:
                    if info.st_size != omitted[relative]:
                        raise EvidencePullError("the proven transfer pair changed during inventory")
                    found_omitted.add(relative)
                    continue
                if info.st_size > limits.batch_bytes:
                    raise EvidencePullError("an evidence file exceeds its byte limit")
                total += info.st_size
                if len(members) >= limits.total_files or total > limits.total_bytes:
                    raise EvidencePullError("evidence exceeds the operator's total limit")
                with transfer._regular_file(path) as source:
                    digest = transfer._copy_and_hash(
                        source.read, lambda _: None, info.st_size, check_time
                    )
                member = Member(relative, info.st_size, digest)
                metadata_bytes += len(encode(member.document())) + 1
                if metadata_bytes > flow.MAX_JSON_FILE_BYTES:
                    raise EvidencePullError("evidence membership exceeds the metadata parser bound")
                members.append(member)

    runs = transfer._inside(root, "runs")
    if not runs.is_dir():
        raise EvidencePullError("the host has no runs directory")
    visit(runs)
    if not members or found_omitted != omitted.keys():
        raise EvidencePullError(
            "the evidence inventory is empty or has an incomplete transfer pair"
        )
    members.sort(key=lambda member: member.path)
    raw = encode(
        {
            "schema": SCHEMA,
            "binding": binding,
            "excluded": approval,
            "files": [member.document() for member in members],
            "total_bytes": total,
        }
    )
    check_time()
    return raw


def send_batch(
    root: Path,
    members: Sequence[Member],
    target: transfer.TransferTarget,
    output: BinaryIO,
    check_time: transfer.CheckTime,
) -> None:
    for member in members:
        check_time()
        if member.path in _pair_paths(target):
            raise EvidencePullError("the registered input pair is not a batch member")
        path = transfer._inside(root, evidence_path(member.path))
        with transfer._regular_file(path) as source:
            digest = transfer._copy_and_hash(source.read, output.write, member.size, check_time)
        if digest != member.sha256:
            raise EvidencePullError("an evidence member changed after inventory")
    output.flush()
    check_time()


def _copy_member(
    source: BinaryIO, output: BinaryIO, member: Member, check_time: transfer.CheckTime
) -> None:
    remaining = member.size
    digest = hashlib.sha256()
    while remaining:
        check_time()
        chunk = source.read(min(remaining, _BLOCK_BYTES))
        if not chunk:
            raise EvidencePullError("the evidence batch ended early")
        if output.write(chunk) != len(chunk):
            raise EvidencePullError("an evidence write was incomplete")
        digest.update(chunk)
        remaining -= len(chunk)
    if digest.hexdigest() != member.sha256:
        raise EvidencePullError("an evidence member differs from its inventory")
    check_time()


def accept_batch(
    root: Path,
    output_dir: Path,
    source: BinaryIO,
    members: Sequence[Member],
    delivered: list[Member],
    check_time: transfer.CheckTime,
) -> None:
    """Publish verified members create-only, retaining previous verified files."""
    for member in members:
        check_time()
        relative = (output_dir / member.path.removeprefix("runs/")).relative_to(root).as_posix()
        target = transfer._inside(root, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        transfer._inside(root, relative)
        owned: dict[Path, os.stat_result] = {}
        try:
            with transfer._private_write_directory(target.parent) as temporary:
                staged = temporary / "payload"
                with staged.open("xb") as output:
                    _copy_member(source, output, member, check_time)
                check_time()
                transfer._inside(root, relative)
                transfer._link_owned(staged, target, owned)
            check_time()
            delivered.append(member)
        except BaseException as error:
            transfer._cleanup_files(owned, error)
            if delivered and delivered[-1] == member:
                delivered.pop()
            raise
    if source.read(1):
        raise EvidencePullError("the evidence batch contains extra bytes")
    check_time()


def verify_local(
    root: Path, output_dir: Path, members: Sequence[Member], check_time: transfer.CheckTime
) -> None:
    expected = {member.path: member for member in members}
    seen: set[str] = set()

    def visit(directory: Path) -> None:
        check_time()
        directory = transfer._inside(root, directory.relative_to(root).as_posix())
        if not stat.S_ISDIR(directory.lstat().st_mode):
            raise EvidencePullError("a local evidence directory changed")
        with os.scandir(directory) as entries:
            for entry in entries:
                check_time()
                path = transfer._inside(root, Path(entry.path).relative_to(root).as_posix())
                relative = evidence_path("runs/" + path.relative_to(output_dir).as_posix())
                if stat.S_ISDIR(path.lstat().st_mode):
                    visit(path)
                    continue
                member = expected.get(relative)
                if member is None or relative in seen:
                    raise EvidencePullError(
                        "the local evidence membership differs from its inventory"
                    )
                with transfer._regular_file(path) as stream:
                    digest = transfer._copy_and_hash(
                        stream.read, lambda _: None, member.size, check_time
                    )
                if digest != member.sha256:
                    raise EvidencePullError("a local evidence file differs from its inventory")
                seen.add(relative)

    visit(output_dir)
    if seen != expected.keys():
        raise EvidencePullError("the local evidence membership differs from its inventory")
    check_time()


def bounded_receive(
    argv: Sequence[str],
    source: BinaryIO,
    output: BinaryIO,
    max_bytes: int,
    timeout: float,
    cleanup_timeout: float,
    env: Mapping[str, str],
) -> int:
    """Receive at most max_bytes with an owned foreground child and a joined reader."""
    if (
        type(max_bytes) is not int
        or max_bytes < 0
        or not math.isfinite(timeout)
        or not math.isfinite(cleanup_timeout)
        or timeout <= 0
        or cleanup_timeout <= 0
    ):
        raise EvidencePullError("the evidence receive bounds are invalid")
    deadline = time.monotonic() + timeout
    process = subprocess.Popen(
        list(argv),
        stdin=source,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=dict(env),
        bufsize=0,
    )
    assert process.stdout is not None
    pipe = process.stdout
    done = threading.Event()
    cancelled = threading.Event()
    failure: list[BaseException] = []

    def read() -> None:
        try:
            remaining = max_bytes
            while not cancelled.is_set():
                data = pipe.read(min(remaining + 1, _BLOCK_BYTES))
                if not data or cancelled.is_set():
                    break
                if len(data) > remaining:
                    raise EvidencePullError("the evidence stream exceeds its byte bound")
                if output.write(data) != len(data):
                    raise EvidencePullError("an evidence stream write was incomplete")
                remaining -= len(data)
        except BaseException as error:
            failure.append(error)
        finally:
            done.set()

    reader = threading.Thread(target=read, name="vast-evidence-receive", daemon=True)
    primary: BaseException | None = None
    try:
        reader.start()
        if not done.wait(bounded_wait(max(0.0, deadline - time.monotonic()))):
            raise EvidencePullError("the evidence receive reached its deadline")
        if failure:
            raise failure[0]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EvidencePullError("the evidence receive reached its deadline")
        try:
            code = process.wait(timeout=bounded_wait(remaining))
        except subprocess.TimeoutExpired as error:
            raise EvidencePullError("the evidence receive reached its deadline") from error
        if time.monotonic() >= deadline:
            raise EvidencePullError("the evidence receive reached its deadline")
        return code
    except BaseException as error:
        primary = error
        raise
    finally:
        cancelled.set()
        cleanup_deadline = time.monotonic() + cleanup_timeout
        cleanup_failure: BaseException | None = None
        try:
            if process.poll() is None:
                process.kill()
        except BaseException as error:
            cleanup_failure = error
        try:
            process.wait(timeout=bounded_wait(max(0.0, cleanup_deadline - time.monotonic())))
        except BaseException as error:
            if cleanup_failure is None:
                cleanup_failure = error
        try:
            if reader.ident is not None:
                reader.join(bounded_wait(max(0.0, cleanup_deadline - time.monotonic())))
                if reader.is_alive():
                    raise EvidencePullError("the owned evidence reader did not stop")
        except BaseException as error:
            if cleanup_failure is None:
                cleanup_failure = error
        try:
            pipe.close()
        except BaseException as error:
            if cleanup_failure is None:
                cleanup_failure = error
        if cleanup_failure is not None:
            if primary is None:
                raise EvidencePullError(
                    "the owned evidence receive could not be stopped"
                ) from cleanup_failure
            transfer._note_cleanup_failure(primary)


def _host_binding(
    root: Path, value: object
) -> tuple[dict[str, Any], transfer.TransferTarget, Limits, float, int]:
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "role",
            "epoch",
            "deadline_minutes",
            "cutoff_epoch",
            "commit",
            "host_profile",
            "host_sha256",
            "spec_sha256",
            "remote_profile",
            "remote_sha256",
            "limits",
        }
        or value["role"] != ROLE
    ):
        raise EvidencePullError("the evidence collection binding is malformed")
    target = transfer.load_target(root, value["host_profile"])
    remote_path = transfer._portable(value["remote_profile"], "remote profile", ("configs",))
    remote_raw = transfer._bounded_file(transfer._inside(root, remote_path), host.MAX_PROFILE_BYTES)
    remote = transfer._object(remote_raw)
    if (
        remote.get("host_profile") != value["host_profile"]
        or hashlib.sha256(remote_raw).hexdigest() != value["remote_sha256"]
        or target.host_sha256 != value["host_sha256"]
        or target.spec_sha256 != value["spec_sha256"]
        or not isinstance(value["commit"], str)
        or not _COMMIT.fullmatch(value["commit"])
    ):
        raise EvidencePullError("the evidence checkout or profiles differ from the binding")
    limits = Limits.parse(value["limits"])
    session = remote.get("session")
    ssh = remote.get("ssh")
    if not isinstance(session, dict) or not isinstance(ssh, dict):
        raise EvidencePullError("the evidence remote profile is malformed")
    # The actual host is POSIX; Windows fixtures exercise the controller and the
    # read-only helper with an in-process host double.
    if os.name != "nt" and root.resolve().as_posix() != ssh.get("remote_project_root"):
        raise EvidencePullError("the evidence root differs from the selected remote profile")
    if limits.batch_files != _positive(
        session.get("max_pull_files")
    ) or limits.batch_bytes != _positive(session.get("max_pull_file_bytes")):
        raise EvidencePullError("the evidence retrieval limits differ from the selected profile")
    original = _positive(value["deadline_minutes"])
    stop = _positive(session.get("stop_wait_seconds"))
    command_timeout = _positive(ssh.get("remote_command_timeout_seconds"))
    host_session = target.host_profile.session
    if (
        original
        > min(_positive(session.get("max_deadline_minutes")), host_session.deadline_minutes)
        or host_session.finish_reserve_minutes * 60 < 2 * stop + command_timeout
    ):
        raise EvidencePullError("the evidence cutoff would exceed the authorized rental")
    if (
        not isinstance(value["epoch"], str)
        or not isinstance(value["cutoff_epoch"], str)
        or not host._RENTAL_EPOCH_PATTERN.fullmatch(value["epoch"])
        or not host._RENTAL_EPOCH_PATTERN.fullmatch(value["cutoff_epoch"])
        or int(value["cutoff_epoch"]) > int(value["epoch"]) + original * 60 - 2 * stop
    ):
        raise EvidencePullError("the evidence cutoff would exceed the shutdown margin")
    deadline = transfer._host_cutoff(
        root, target, value["epoch"], value["cutoff_epoch"], evidence=True
    )
    return value, target, limits, deadline, command_timeout


def serve(
    root: Path,
    action: str,
    request: dict[str, Any],
    output: BinaryIO,
    runner: Callable[[Sequence[str]], tuple[int, str]],
    check_time: transfer.CheckTime,
) -> None:
    """Execute one verified read-only request. The runner is fixed-argv and injectable."""
    fields = {"binding", "approval"} | ({"files"} if action == "batch" else set())
    if action not in {"inventory", "batch"} or set(request) != fields:
        raise EvidencePullError("the evidence request is malformed")
    binding, target, limits, _, _ = _host_binding(root, request["binding"])
    check_time()
    code, head = runner(["git", "rev-parse", "HEAD"])
    if code != 0 or head.strip() != binding["commit"]:
        raise EvidencePullError("the evidence checkout differs from the approved commit")
    approval = request["approval"]
    if approval is not None:
        approval = transfer.parse_receipt(encode(approval), target, binding["epoch"])
        if approval is None:
            raise EvidencePullError("the evidence transfer approval is invalid")
    if action == "inventory":
        gpus = host.query_gpus(runner)
        apps = host.query_compute_apps(runner)
        check_time()
        if (
            not gpus
            or apps
            or any(
                target.host_profile.gpu.name_contains.casefold() not in gpu.name.casefold()
                or gpu.memory_used_mib > target.host_profile.vram.idle_used_limit_mib
                for gpu in gpus
            )
        ):
            raise EvidencePullError("the supervised host has not proved GPU release")
        raw = inventory(root, target, binding, approval, limits, check_time)
        if output.write(raw) != len(raw):
            raise EvidencePullError("the evidence inventory write was incomplete")
        output.flush()
    else:
        members = parse_members(request["files"], limits, batch=True)
        if not members:
            raise EvidencePullError("the evidence batch is empty")
        send_batch(root, members, target, output, check_time)
    check_time()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inventory", "batch"))
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--rental-start-epoch", required=True)
    parser.add_argument("--cutoff-epoch", required=True)
    parser.add_argument("--deadline-minutes", type=int, required=True)
    parser.add_argument("--expect-commit", required=True)
    parser.add_argument("--host-profile", required=True)
    parser.add_argument("--host-sha256", required=True)
    parser.add_argument("--spec-sha256", required=True)
    parser.add_argument("--remote-profile", required=True)
    parser.add_argument("--remote-sha256", required=True)
    parser.add_argument("--max-total-files", type=int, required=True)
    parser.add_argument("--max-total-bytes", type=int, required=True)
    parser.add_argument("--batch-files", type=int, required=True)
    parser.add_argument("--batch-bytes", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        root = Path(args.project_root).resolve()
        authority = {
            "role": ROLE,
            "epoch": args.rental_start_epoch,
            "cutoff_epoch": args.cutoff_epoch,
            "deadline_minutes": args.deadline_minutes,
            "commit": args.expect_commit,
            "host_profile": args.host_profile,
            "host_sha256": args.host_sha256,
            "spec_sha256": args.spec_sha256,
            "remote_profile": args.remote_profile,
            "remote_sha256": args.remote_sha256,
            "limits": Limits(
                args.max_total_files, args.max_total_bytes, args.batch_files, args.batch_bytes
            ).document(),
        }
        # Boot and verified profile bounds apply before reading even the small request.
        binding, _, _, deadline, command_timeout = _host_binding(root, authority)

        def check() -> None:
            if host._boot_seconds() >= deadline:
                raise EvidencePullError("the evidence operation reached its cutoff")

        def read(size: int) -> bytes:
            check()
            descriptor = sys.stdin.fileno()
            ready, _, _ = select.select(
                [descriptor], [], [], bounded_wait(max(0.0, deadline - host._boot_seconds()))
            )
            check()
            if not ready:
                raise EvidencePullError("the evidence request reached its cutoff")
            return os.read(descriptor, size)

        request = transfer._object(transfer._read_manifest(read, check))
        if encode(request.get("binding")) != encode(binding):
            raise EvidencePullError("the evidence request changed its binding")

        def runner(words: Sequence[str]) -> tuple[int, str]:
            check()
            result = subprocess.run(
                list(words),
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=bounded_wait(min(command_timeout, deadline - host._boot_seconds())),
                check=False,
                text=True,
            )
            check()
            return result.returncode, result.stdout

        serve(root, args.action, request, sys.stdout.buffer, runner, check)
        return 0
    except (
        host.VastHostError,
        flow.FlowProfileError,
        OSError,
        UnicodeError,
        subprocess.SubprocessError,
    ) as error:
        message = (
            str(error)
            if isinstance(error, EvidencePullError)
            else "evidence host verification failed"
        )
        print(f"vast_evidence_pull: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
