"""CPU-only evidence collector inventory, batch and owned subprocess regressions."""

from __future__ import annotations

import copy
import io
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction import vast_evidence_pull as pull
from image_correction import vast_host as host
from image_correction import vast_transfer_stage as transfer
from tests.unit.test_vast_transfer_stage import EPOCH, PROFILE, ROOT, make_pair, make_project, sha

assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
REMOTE = "configs/vast/l40s-remote.json"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
BOOT_ID = "00112233-4455-6677-8899-aabbccddeeff"


def prepare_host(
    root: Path, limits: pull.Limits, monkeypatch: pytest.MonkeyPatch
) -> tuple[transfer.TransferTarget, dict[str, Any]]:
    target = make_project(root, destination="runs/registered-transfer")
    remote = json.loads((ROOT / REMOTE).read_bytes())
    remote["session"]["max_pull_files"] = limits.batch_files
    remote["session"]["max_pull_file_bytes"] = limits.batch_bytes
    if os.name != "nt":
        remote["ssh"]["remote_project_root"] = root.resolve().as_posix()
    data = json.dumps(remote).encode()
    (root / REMOTE).write_bytes(data)
    (root / host.SESSION_START_FILE).write_bytes(
        host._RentalOrigin(int(EPOCH), BOOT_ID, 10_000, 0).record()
    )
    monkeypatch.setattr(host, "_boot_identity", lambda: BOOT_ID)
    monkeypatch.setattr(host, "_boot_seconds", lambda: 10.0)
    (root / "runs").mkdir(exist_ok=True)
    return target, {
        "role": pull.ROLE,
        "epoch": EPOCH,
        "cutoff_epoch": str(int(EPOCH) + 100),
        "deadline_minutes": 480,
        "commit": COMMIT,
        "host_profile": PROFILE,
        "host_sha256": target.host_sha256,
        "spec_sha256": target.spec_sha256,
        "remote_profile": REMOTE,
        "remote_sha256": sha(data),
        "limits": limits.document(),
    }


def clean_runner(words: Any) -> tuple[int, str]:
    if words == ["git", "rev-parse", "HEAD"]:
        return 0, COMMIT
    if f"--query-gpu={host.NVIDIA_SMI_QUERY}" in words:
        return 0, "0, NVIDIA L40S, 46068, 0, 580.65.06, 8.9"
    assert f"--query-compute-apps={host.NVIDIA_SMI_COMPUTE_APPS_QUERY}" in words
    return 0, ""


def put(root: Path, relative: str, data: bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_inventory_and_batches_cover_all_369_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, local = tmp_path / "host", tmp_path / "local"
    limits = pull.Limits(369, 369 * 12, 200, 499)
    target, binding = prepare_host(root, limits, monkeypatch)
    expected = {
        f"runs/flow/job-{index:03}/terminal.json": bytes([index % 256]) * 12 for index in range(369)
    }
    for path, data in expected.items():
        put(root, path, data)
    response = io.BytesIO()
    pull.serve(
        root,
        "inventory",
        {"binding": binding, "approval": None},
        response,
        clean_runner,
        lambda: None,
    )
    raw = response.getvalue()
    rows = pull.parse_inventory(raw, binding, target, None, limits)
    assert len(rows) == len(expected)
    output = local / "remote"
    output.mkdir(parents=True)
    delivered: list[pull.Member] = []
    for batch in pull.batches(rows, limits):
        assert len(batch) <= limits.batch_files
        assert sum(row.size for row in batch) <= limits.batch_bytes
        spool = io.BytesIO()
        pull.serve(
            root,
            "batch",
            {
                "binding": binding,
                "approval": None,
                "files": [row.document() for row in batch],
            },
            spool,
            clean_runner,
            lambda: None,
        )
        pull.accept_batch(
            local, output, io.BytesIO(spool.getvalue()), batch, delivered, lambda: None
        )
    assert delivered == rows
    assert {
        item.path: (output / item.path.removeprefix("runs/")).read_bytes() for item in rows
    } == expected
    pull.verify_local(local, output, rows, lambda: None)
    assert pull.inventory(root, target, binding, None, limits, lambda: None) == raw


@pytest.mark.parametrize(
    "limits, data",
    [
        (pull.Limits(1, 20, 2, 10), [b"1", b"2"]),
        (pull.Limits(2, 3, 2, 10), [b"12", b"34"]),
        (pull.Limits(2, 20, 2, 3), [b"1234"]),
    ],
)
def test_inventory_refuses_insufficient_totals_and_oversized_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: pull.Limits, data: list[bytes]
) -> None:
    target, binding = prepare_host(tmp_path, limits, monkeypatch)
    for index, payload in enumerate(data):
        put(tmp_path, f"runs/{index}.json", payload)
    with pytest.raises(pull.EvidencePullError, match="limit"):
        pull.inventory(tmp_path, target, binding, None, limits, lambda: None)


@pytest.mark.parametrize("field", ["total_files", "total_bytes", "batch_files", "batch_bytes"])
def test_explicit_limits_are_required_and_positive(field: str) -> None:
    document = pull.Limits(5, 50, 2, 30).document()
    for invalid in (0, -1, True, None):
        bad = {**document, field: invalid}
        with pytest.raises(pull.EvidencePullError):
            pull.Limits.parse(bad)
    del document[field]
    with pytest.raises(pull.EvidencePullError):
        pull.Limits.parse(document)


@pytest.mark.parametrize("kind", ["hardlink", "directory-link", "invalid-name", "fifo"])
def test_refuse_nonplain_entry_without_skipping_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    limits = pull.Limits(10, 1000, 200, 1000)
    target, binding = prepare_host(tmp_path, limits, monkeypatch)
    put(tmp_path, "runs/good.json", b"good")
    path = tmp_path / "runs" / "unexpected"
    if kind == "hardlink":
        os.link(tmp_path / "runs/good.json", path)
    elif kind == "directory-link":
        (tmp_path / "other").mkdir()
        if os.name == "nt":
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(path), str(tmp_path / "other")],
                check=True,
                capture_output=True,
            )
        else:
            path.symlink_to(tmp_path / "other", target_is_directory=True)
    elif kind == "invalid-name":
        path = path.with_name("bad name")
        path.write_bytes(b"unsafe")
    else:
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFO creation is POSIX-only")
        os.mkfifo(path)
    try:
        with pytest.raises(host.VastHostError):
            pull.inventory(tmp_path, target, binding, None, limits, lambda: None)
        assert (tmp_path / "runs/good.json").read_bytes() == b"good"
    finally:
        if kind == "directory-link":
            if os.name == "nt":
                path.rmdir()
            else:
                path.unlink()


@given(st.sampled_from(["runs/a/../b", "runs/a/./b", "runs/a/CON", "runs/a/b.", "configs/a"]))
def test_evidence_path_refuses_nonportable_and_outside_names(name: str) -> None:
    with pytest.raises(host.VastHostError):
        pull.evidence_path(name)


@pytest.mark.parametrize("second", ["runs/Folder/b", "runs/folder/a", "runs/folder/a/b"])
def test_inventory_rows_refuse_alias_duplicate_or_overlap(second: str) -> None:
    first = pull.Member("runs/folder/a", 1, sha(b"x")).document()
    other = pull.Member(second, 1, sha(b"y")).document()
    with pytest.raises(pull.EvidencePullError):
        pull.parse_members([first, other], pull.Limits(5, 50, 5, 50))


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=20))
def test_canonically_sorted_members_still_refuse_component_aliases(name: str) -> None:
    first = pull.Member(f"runs/dir-{name.upper()}/a", 1, sha(b"x")).document()
    second = pull.Member(f"runs/dir-{name}/b", 1, sha(b"y")).document()
    with pytest.raises(pull.EvidencePullError):
        pull.parse_members([first, second], pull.Limits(5, 50, 5, 50))


def test_inventory_does_not_hide_changed_members_or_extra_local_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, local = tmp_path / "host", tmp_path / "local"
    limits = pull.Limits(10, 1000, 10, 1000)
    target, binding = prepare_host(root, limits, monkeypatch)
    put(root, "runs/result.json", b"before")
    raw = pull.inventory(root, target, binding, None, limits, lambda: None)
    rows = pull.parse_inventory(raw, binding, target, None, limits)
    output = local / "remote"
    output.mkdir(parents=True)
    pull.accept_batch(local, output, io.BytesIO(b"before"), rows, [], lambda: None)
    put(root, "runs/result.json", b"change")
    with pytest.raises(pull.EvidencePullError, match="changed"):
        pull.send_batch(root, rows, target, io.BytesIO(), lambda: None)
    assert pull.inventory(root, target, binding, None, limits, lambda: None) != raw
    (output / "extra.json").write_bytes(b"unexpected")
    with pytest.raises(pull.EvidencePullError, match="membership"):
        pull.verify_local(local, output, rows, lambda: None)


@pytest.mark.parametrize(
    "mode",
    [
        "unproved-both",
        "unproved-manifest",
        "unproved-archive",
        "unknown-receipt-alone",
        "missing-manifest",
        "missing-archive",
        "missing-both",
        "unknown-receipt",
        "foreign-local-approval",
    ],
)
def test_registered_pair_is_never_returned_without_current_matching_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    root = tmp_path / "host"
    limits = pull.Limits(100, 100000, 50, 50000)
    target, binding = prepare_host(root, limits, monkeypatch)
    put(root, "runs/result.json", b"keep result")
    pair = root / target.destination
    pair_manifest = pair / transfer.flow.TRANSFER_MANIFEST
    pair_archive = pair / transfer.flow.TRANSFER_ARCHIVE
    receipt_path = root / transfer.RECEIPT_PATH
    approval = None
    if mode.startswith("unproved") or mode == "unknown-receipt-alone":
        if mode in {"unproved-both", "unproved-manifest"}:
            put(root, pair_manifest.relative_to(root).as_posix(), b"unproved small manifest")
        if mode in {"unproved-both", "unproved-archive"}:
            put(root, pair_archive.relative_to(root).as_posix(), b"unproved small archive")
        if mode == "unknown-receipt-alone":
            receipt_path.write_bytes(b"unknown")
    else:
        source = tmp_path / "local-source"
        source_target = make_project(source, destination=target.destination)
        manifest, archive = make_pair(source, source_target)
        receiver = transfer.TransferReceiver(root, target, EPOCH, lambda: None)
        staging_id = "1234" * 8
        receiver.prepare(staging_id, sha(manifest), manifest)
        receiver.receive(staging_id, sha(manifest), io.BytesIO(archive).read)
        approval = receiver.proof()
        assert approval is not None
        if mode in {"missing-manifest", "missing-both"}:
            pair_manifest.unlink()
        if mode in {"missing-archive", "missing-both"}:
            pair_archive.unlink()
        if mode == "unknown-receipt":
            receipt_path.write_bytes(b"unknown")
        if mode == "foreign-local-approval":
            approval["archive_sha256"] = "0" * 64
    preserved = {
        path: path.read_bytes()
        for path in (pair_manifest, pair_archive, receipt_path, root / "runs/result.json")
        if path.exists()
    }
    with pytest.raises((host.VastHostError, OSError)):
        pull.inventory(root, target, binding, approval, limits, lambda: None)
    assert all(path.read_bytes() == data for path, data in preserved.items())


def test_batch_cannot_reexport_the_registered_pair_without_inventory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, binding = prepare_host(tmp_path, pull.Limits(10, 1000, 10, 1000), monkeypatch)
    name = f"{target.destination}/{transfer.flow.TRANSFER_ARCHIVE}"
    data = b"unproved input"
    put(tmp_path, name, data)
    output = io.BytesIO()
    with pytest.raises(pull.EvidencePullError, match="registered input pair"):
        pull.serve(
            tmp_path,
            "batch",
            {
                "binding": binding,
                "approval": None,
                "files": [pull.Member(name, len(data), sha(data)).document()],
            },
            output,
            clean_runner,
            lambda: None,
        )
    assert output.getvalue() == b""


@pytest.mark.parametrize("bad", ["binding", "digest", "total", "extra", "duplicate"])
def test_manifest_validation_rejects_inconsistent_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    limits = pull.Limits(10, 1000, 10, 1000)
    target, binding = prepare_host(tmp_path, limits, monkeypatch)
    put(tmp_path, "runs/result.json", b"before")
    raw = pull.inventory(tmp_path, target, binding, None, limits, lambda: None)
    record = json.loads(raw)
    if bad == "binding":
        record["binding"]["epoch"] = "1700000001"
    elif bad == "digest":
        record["files"][0]["sha256"] = "wrong"
    elif bad == "total":
        record["total_bytes"] = True
    elif bad == "duplicate":
        record["files"].append(copy.deepcopy(record["files"][0]))
    else:
        record["extra"] = True
    with pytest.raises(host.VastHostError):
        pull.parse_inventory(pull.encode(record), binding, target, None, limits)


def test_metadata_and_bounded_batch_payload_refuse_truncation_and_extra_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits = pull.Limits(10, 1000, 5, 100)
    target, binding = prepare_host(tmp_path, limits, monkeypatch)
    put(tmp_path, "runs/result.json", b"before")
    raw = pull.inventory(tmp_path, target, binding, None, limits, lambda: None)
    for malformed in (
        raw[:-1],
        raw.replace(b'"schema":', b'"schema":"duplicate","schema":', 1),
        b" " * (pull.flow.MAX_JSON_FILE_BYTES + 1),
    ):
        with pytest.raises(host.VastHostError):
            pull.parse_inventory(malformed, binding, target, None, limits)
    monkeypatch.setattr(pull.flow, "MAX_JSON_FILE_BYTES", 100)
    with pytest.raises(pull.EvidencePullError, match="metadata"):
        pull.inventory(tmp_path, target, binding, None, limits, lambda: None)


@pytest.mark.parametrize("payload", [b"befor", b"change", b"beforeextra"])
def test_batch_rejects_incomplete_wrong_or_extra_bytes(tmp_path: Path, payload: bytes) -> None:
    output = tmp_path / "remote"
    output.mkdir()
    members = [pull.Member("runs/result.json", 6, sha(b"before"))]
    delivered: list[pull.Member] = []
    with pytest.raises(pull.EvidencePullError):
        pull.accept_batch(tmp_path, output, io.BytesIO(payload), members, delivered, lambda: None)
    if len(payload) <= 6:
        assert not (output / "result.json").exists()
        assert not delivered
    else:
        assert (output / "result.json").read_bytes() == b"before"
        assert delivered == members


@pytest.mark.parametrize("mode", ["ok", "overflow", "stall", "nonzero"])
def test_actual_receive_process_enforces_binary_and_time_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    input_path, output_path = tmp_path / "request", tmp_path / "output"
    input_path.write_bytes(b"request")
    program = {
        "ok": "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())",
        "overflow": "import sys; sys.stdout.buffer.write(b'0123456789')",
        "stall": "import time; time.sleep(8)",
        "nonzero": "raise SystemExit(5)",
    }[mode]
    argv = [sys.executable, "-B", "-c", program]
    children: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen

    def start(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        process = popen(*args, **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(pull.subprocess, "Popen", start)
    with input_path.open("rb") as source, output_path.open("xb") as output:
        if mode in {"overflow", "stall"}:
            with pytest.raises(pull.EvidencePullError):
                pull.bounded_receive(
                    argv, source, output, 7, 1 if mode == "stall" else 10, 5, os.environ
                )
        else:
            assert pull.bounded_receive(argv, source, output, 7, 10, 5, os.environ) == (
                0 if mode == "ok" else 5
            )
    assert output_path.stat().st_size <= 7
    assert len(children) == 1 and children[0].poll() is not None
    assert not any(thread.name == "vast-evidence-receive" for thread in threading.enumerate())
    if mode == "ok":
        assert output_path.read_bytes() == b"request"


def test_receive_aborts_if_child_closes_output_but_does_not_exit(tmp_path: Path) -> None:
    source_path, output_path = tmp_path / "request", tmp_path / "output"
    source_path.write_bytes(b"request")
    argv = [
        sys.executable,
        "-B",
        "-c",
        "import os,time; os.close(1); time.sleep(8)",
    ]
    with (
        source_path.open("rb") as source,
        output_path.open("xb") as output,
        pytest.raises(pull.EvidencePullError, match="deadline"),
    ):
        pull.bounded_receive(argv, source, output, 7, 1, 5, os.environ)


@pytest.mark.parametrize(
    "bad", ["role", "epoch", "host_sha256", "spec_sha256", "remote_sha256", "limits", "cutoff"]
)
def test_host_rejects_binding_that_changes_verified_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    _, binding = prepare_host(tmp_path, pull.Limits(10, 1000, 5, 100), monkeypatch)
    put(tmp_path, "runs/result.json", b"ok")
    if bad == "limits":
        binding["limits"]["batch_files"] += 1
    elif bad == "cutoff":
        remote = json.loads((tmp_path / REMOTE).read_bytes())
        stop_wait = remote["session"]["stop_wait_seconds"]
        binding["cutoff_epoch"] = str(int(EPOCH) + 480 * 60 - 2 * stop_wait + 1)
    elif bad == "epoch":
        binding[bad] = str(int(EPOCH) + 1)
    else:
        binding[bad] = "incorrect"
    output = io.BytesIO()

    def unexpected(_: Any) -> tuple[int, str]:
        pytest.fail("unverified authority reached the host command runner")

    with pytest.raises(host.VastHostError):
        pull.serve(
            tmp_path,
            "inventory",
            {"binding": binding, "approval": None},
            output,
            unexpected,
            lambda: None,
        )
    assert not output.getvalue()
    assert (tmp_path / "runs/result.json").read_bytes() == b"ok"


@pytest.mark.parametrize("kind", ["batch-count", "batch-bytes"])
def test_host_rejects_batch_over_either_profile_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _, binding = prepare_host(tmp_path, pull.Limits(20, 2000, 2, 10), monkeypatch)
    count, size = (3, 1) if kind == "batch-count" else (2, 6)
    members = []
    for index in range(count):
        name, data = f"runs/member-{index}.json", b"x" * size
        put(tmp_path, name, data)
        members.append(pull.Member(name, len(data), sha(data)).document())
    output = io.BytesIO()
    with pytest.raises(host.VastHostError):
        pull.serve(
            tmp_path,
            "batch",
            {"binding": binding, "approval": None, "files": members},
            output,
            clean_runner,
            lambda: None,
        )
    assert output.getvalue() == b""


def test_host_cli_binds_profile_limits_and_original_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits = pull.Limits(10, 1000, 5, 100)
    _, binding = prepare_host(tmp_path, limits, monkeypatch)
    put(tmp_path, "runs/result.json", b"ok")
    request = io.BytesIO(pull.encode({"binding": binding, "approval": None}))
    output = io.BytesIO()
    monkeypatch.setattr(pull.sys, "stdin", SimpleNamespace(fileno=lambda: 123))
    monkeypatch.setattr(pull.sys, "stdout", SimpleNamespace(buffer=output))
    monkeypatch.setattr(pull.select, "select", lambda read, *_: (read, [], []))
    monkeypatch.setattr(pull.os, "read", lambda _, size: request.read(size))
    calls: list[list[str]] = []

    def run(words: list[str], **kwargs: Any) -> SimpleNamespace:
        assert 0 < kwargs["timeout"] <= 100
        calls.append(words)
        code, out = clean_runner(words)
        return SimpleNamespace(returncode=code, stdout=out)

    monkeypatch.setattr(pull.subprocess, "run", run)
    args = [
        "inventory",
        "--project-root",
        str(tmp_path),
        "--rental-start-epoch",
        EPOCH,
        "--cutoff-epoch",
        binding["cutoff_epoch"],
        "--deadline-minutes",
        "480",
        "--expect-commit",
        COMMIT,
        "--host-profile",
        PROFILE,
        "--host-sha256",
        binding["host_sha256"],
        "--spec-sha256",
        binding["spec_sha256"],
        "--remote-profile",
        REMOTE,
        "--remote-sha256",
        binding["remote_sha256"],
        "--max-total-files",
        "10",
        "--max-total-bytes",
        "1000",
        "--batch-files",
        "5",
        "--batch-bytes",
        "100",
    ]
    assert pull.main(args) == 0
    assert len(calls) == 3
    assert json.loads(output.getvalue())["total_bytes"] == 2
    calls.clear()
    monkeypatch.setattr(host, "_boot_seconds", lambda: 110.0)
    assert pull.main(args) == 2
    assert not calls
