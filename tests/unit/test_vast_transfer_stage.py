"""CPU-only tests of approved archive admission and host-side publication."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import string
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction import vast_flow_profile as flow
from image_correction import vast_host as host
from image_correction import vast_transfer_stage as stage

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
PROFILE = "configs/vast/l40s-host.json"
SOURCE = "runs/approved-input-pair"
EPOCH = "1700000000"
STAGING_ID = "1234" * 8


def make_project(root: Path, *, destination: str = "runs/vast-transfer") -> stage.TransferTarget:
    for relative in (PROFILE, flow.DEFAULT_SPEC):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    path = root / PROFILE
    raw = json.loads(path.read_bytes())
    raw["prompts"]["transfer_dir"] = destination
    # The host's plan context gives prompts precedence over inputs.
    raw["inputs"]["transfer_dir"] = "runs/ignored-input-alias"
    path.write_text(json.dumps(raw), encoding="utf-8")
    (root / stage.RECEIPT_PATH).parent.mkdir(parents=True, exist_ok=True)
    return stage.load_target(root, PROFILE)


def make_pair(root: Path, target: stage.TransferTarget) -> tuple[bytes, bytes]:
    for entry in target.spec.transfer:
        if not entry.required:
            continue
        path = root / entry.path
        if entry.kind == "dir":
            path /= "sample.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic:" + entry.path.encode())
    flow.build_transfer(root, target.spec, SOURCE)
    manifest = (root / SOURCE / flow.TRANSFER_MANIFEST).read_bytes()
    archive = (root / SOURCE / flow.TRANSFER_ARCHIVE).read_bytes()
    return manifest, archive


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def project(tmp_path: Path) -> tuple[Path, stage.TransferTarget, bytes, bytes]:
    root = tmp_path / "source"
    target = make_project(root)
    manifest, archive = make_pair(root, target)
    return root, target, manifest, archive


def snapshot(root: Path, target: stage.TransferTarget, digest: str, check=lambda: None):
    return stage.verified_snapshot(
        root, SOURCE, digest, PROFILE, target.host_profile, root / ".tmp" / "stage", check
    )


def test_snapshot_and_host_publish_are_consumable_by_the_real_place_transfer(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], tmp_path: Path
) -> None:
    root, target, manifest, archive = project
    remote = tmp_path / "host"
    destination = "runs/nondefault-transfer"
    remote_target = make_project(remote, destination=destination)
    # Select the identical host configuration in the controller before validation.
    shutil.copyfile(remote / PROFILE, root / PROFILE)
    target = stage.load_target(root, PROFILE)
    assert target.destination == destination == remote_target.destination
    receiver = stage.TransferReceiver(remote, remote_target, EPOCH, lambda: None)

    with snapshot(root, target, sha(manifest)) as approved:
        assert approved.archive.read_bytes() == archive
        (root / SOURCE / flow.TRANSFER_ARCHIVE).write_bytes(b"changed original")
        assert receiver.prepare(STAGING_ID, sha(manifest), manifest) == {"status": "prepared"}
        assert not (remote / destination).exists()
        with approved.archive.open("rb") as handle:
            receiver.receive(STAGING_ID, sha(manifest), handle.read)
        expected = approved.manifest.receipt(remote_target, EPOCH)
        assert receiver.proof() == expected
        assert receiver.prepare(STAGING_ID, sha(manifest), manifest) == expected
        assert (remote / destination / flow.TRANSFER_ARCHIVE).read_bytes() == archive
    assert not approved.archive.exists()
    result = flow.place_transfer(remote, remote_target.spec, destination)
    listed = json.loads(manifest)["files"]
    assert result["placed"] == len(listed)
    for row in listed:
        assert sha((remote / row["path"]).read_bytes()) == row["sha256"]


@pytest.mark.parametrize(
    "change", ["hash", "extra", "duplicate", "missing", "optional", "bool-size", "case-alias"]
)
def test_manifest_requires_exact_approved_registered_coverage(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], change: str
) -> None:
    _, target, original, _ = project
    document = json.loads(original)
    if change == "extra":
        document["files"].append(
            {"path": "runs/unregistered/payload", "size": 1, "sha256": "0" * 64}
        )
    elif change == "duplicate":
        document["files"].append(document["files"][0])
    elif change == "missing":
        required = target.spec.transfer[0].path + "/"
        document["files"] = [
            row for row in document["files"] if not row["path"].startswith(required)
        ]
    elif change == "optional":
        document["skipped_optional"] = []
    elif change == "bool-size":
        document["files"][0]["size"] = True
    elif change == "case-alias":
        document["files"] += [
            {"path": f"data/knowledge/{directory}/{name}", "size": 1, "sha256": "0" * 64}
            for directory, name in (("Album", "one.bin"), ("album", "two.bin"))
        ]
    mutated = json.dumps(document).encode()
    approval = "0" * 64 if change == "hash" else sha(mutated)
    with pytest.raises(stage.TransferStageError):
        stage.validate_manifest(mutated, approval, target.spec)


def test_duplicate_json_key_is_refused_even_with_the_matching_raw_digest(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
) -> None:
    _, target, manifest, _ = project
    doubled = b'{"schema":"vast-transfer/1",' + manifest.lstrip()[1:]
    with pytest.raises(stage.TransferStageError, match="JSON"):
        stage.validate_manifest(doubled, sha(doubled), target.spec)


@given(
    name=st.one_of(
        st.sampled_from(["../x", "data/knowledge/../x", "data/knowledge/X.", "data/knowledge/CON"]),
        st.tuples(
            st.text(alphabet=string.ascii_letters, min_size=1, max_size=12),
            st.sampled_from(["..", ".", "NUL", "COM1", "AUX", "bad."]),
            st.text(alphabet=string.ascii_letters, min_size=1, max_size=12),
        ).map(lambda parts: "data/knowledge/" + "/".join(parts)),
    )
)
def test_manifest_rejects_unportable_member_names(name: str) -> None:
    spec = flow.load_spec(ROOT)
    row = {"path": name, "size": 0, "sha256": sha(b"")}
    raw = json.dumps(
        {
            "schema": flow.TRANSFER_SCHEMA,
            "archive_sha256": "0" * 64,
            "archive_bytes": 1,
            "skipped_optional": [],
            "files": [row],
        }
    ).encode()
    with pytest.raises(stage.TransferStageError, match="portable path"):
        stage.validate_manifest(raw, sha(raw), spec)


@pytest.mark.parametrize("mutation", ["hash", "trailing", "link", "duplicate", "unknown-member"])
def test_snapshot_refuses_unapproved_archive_bytes(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], mutation: str
) -> None:
    root, target, original, archive = project
    manifest = json.loads(original)
    path = root / SOURCE / flow.TRANSFER_ARCHIVE
    if mutation == "hash":
        path.write_bytes(archive[:-1] + b"x")
    elif mutation == "trailing":
        path.write_bytes(archive + b"unlisted")
    else:
        with tarfile.open(path, "r:") as source:
            rows = []
            for member in source:
                handle = source.extractfile(member)
                assert handle is not None
                with handle:
                    rows.append((member, handle.read()))
        if mutation == "duplicate":
            rows.append(rows[0])
        elif mutation == "link":
            info, _ = rows[0]
            info.type = tarfile.SYMTYPE
            info.linkname = "target"
            info.size = 0
            rows[0] = (info, b"")
        else:
            info = tarfile.TarInfo("data/unregistered/payload")
            info.size = 1
            rows.append((info, b"x"))
        with tarfile.open(path, "w") as output:
            for info, data in rows:
                output.addfile(info, io.BytesIO(data))
    if mutation != "hash":
        manifest["archive_bytes"] = path.stat().st_size
        manifest["archive_sha256"] = sha(path.read_bytes())
    raw = json.dumps(manifest).encode()
    (root / SOURCE / flow.TRANSFER_MANIFEST).write_bytes(raw)
    with pytest.raises(stage.TransferStageError), snapshot(root, target, sha(raw)):
        pytest.fail("an unapproved archive was accepted")


@pytest.mark.parametrize("format", [tarfile.PAX_FORMAT, tarfile.GNU_FORMAT])
def test_long_names_accept_only_the_existing_producers_pax_metadata(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    format: int,
) -> None:
    root, target, _, _ = project
    long_relative = f"data/knowledge/{'a' * 90}/payload.bin"
    path = root / long_relative
    path.parent.mkdir()
    path.write_bytes(b"test metadata")
    flow.build_transfer(root, target.spec, SOURCE)
    directory = root / SOURCE
    archive_path = directory / flow.TRANSFER_ARCHIVE
    raw_manifest = json.loads((directory / flow.TRANSFER_MANIFEST).read_bytes())
    if format == tarfile.GNU_FORMAT:
        with tarfile.open(archive_path, "r:") as original:
            files = []
            for info in original:
                source = original.extractfile(info)
                assert source is not None
                with source:
                    info.pax_headers = {}
                    files.append((info, source.read()))
        with tarfile.open(archive_path, "w", format=format) as replacement:
            for info, data in files:
                replacement.addfile(info, io.BytesIO(data))
        raw_manifest["archive_sha256"] = sha(archive_path.read_bytes())
        raw_manifest["archive_bytes"] = archive_path.stat().st_size
    manifest = json.dumps(raw_manifest).encode()
    (directory / flow.TRANSFER_MANIFEST).write_bytes(manifest)
    if format == tarfile.PAX_FORMAT:
        with snapshot(root, target, sha(manifest)) as approved:
            assert long_relative in approved.manifest.members
    else:
        with (
            pytest.raises(stage.TransferStageError, match="metadata"),
            snapshot(root, target, sha(manifest)),
        ):
            pytest.fail("the unexpected archive format was accepted")


@pytest.mark.parametrize(
    "bad_target", ["runs/vast", "runs/vast-inputs/pair", "data/bad", "runs/count-verifier"]
)
def test_transfer_destination_cannot_overlap_ordinary_paths(
    tmp_path: Path, bad_target: str
) -> None:
    with pytest.raises(stage.TransferStageError):
        make_project(tmp_path, destination=bad_target)


def test_transfer_requires_a_destination_when_enabled(tmp_path: Path) -> None:
    make_project(tmp_path)
    path = tmp_path / PROFILE
    document = json.loads(path.read_bytes())
    del document["inputs"]["transfer_dir"]
    del document["prompts"]["transfer_dir"]
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(host.VastHostError):
        stage.load_target(tmp_path, PROFILE)


@pytest.mark.parametrize("option", ["--spec", "--spec=", "--sp", "--sp="])
def test_alternate_place_transfer_spec_is_refused_in_every_parser_option_form(
    tmp_path: Path, option: str
) -> None:
    make_project(tmp_path)
    path = tmp_path / PROFILE
    profile = json.loads(path.read_bytes())
    step = next(item for item in profile["steps"] if item["id"] == "place-transfer")
    index = step["command"].index("place-transfer")
    alternate = "configs/vast/alternate-flow.json"
    shutil.copyfile(tmp_path / flow.DEFAULT_SPEC, tmp_path / alternate)
    arguments = [option + alternate] if option.endswith("=") else [option, alternate]
    step["command"][index:index] = arguments
    path.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(stage.TransferStageError, match="does not consume"):
        stage.load_target(tmp_path, PROFILE)


@pytest.mark.parametrize(
    "change",
    [
        "root-input",
        "root-prompt",
        "python-input",
        "python-prompt",
        "alternate-root-option",
        "alternate-destination-option",
        "literal-root-alias",
        "literal-python-alias",
        "wrong-executable",
        "wrong-module",
        "extra-executable-argument",
        "wrong-step-gate",
    ],
)
def test_place_transfer_requires_effective_consumer_and_checkout_binding(
    tmp_path: Path, change: str
) -> None:
    make_project(tmp_path)
    path = tmp_path / PROFILE
    profile = json.loads(path.read_bytes())
    step = next(item for item in profile["steps"] if item["id"] == "place-transfer")
    command = step["command"]
    if change in {"root-input", "root-prompt", "python-input", "python-prompt"}:
        name, section = change.split("-")
        profile[f"{section}s"][name] = "other-checkout"
    elif change == "alternate-root-option":
        command.insert(command.index("place-transfer"), "--project-root=other-checkout")
    elif change == "alternate-destination-option":
        command.append("--input-dir=runs/other-pair")
    elif change == "literal-root-alias":
        profile["prompts"]["checkout_alias"] = "{root}"
        command[command.index("{root}")] = "{checkout_alias}"
    elif change == "literal-python-alias":
        profile["prompts"]["interpreter_alias"] = "{python}"
        command[0] = "{interpreter_alias}"
    elif change == "wrong-executable":
        command[0] = "other-python"
    elif change == "wrong-module":
        command[3] = "image_correction.vast_host"
    elif change == "extra-executable-argument":
        command.insert(1, "unapproved-script")
    else:
        step["requires_files"] = ["runs/other-pair/MANIFEST.json"]
    path.write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(stage.TransferStageError):
        stage.load_target(tmp_path, PROFILE)


def test_consumer_parser_equivalent_options_keep_the_selected_destination(tmp_path: Path) -> None:
    target = make_project(tmp_path, destination="runs/alternate-transfer")
    path = tmp_path / PROFILE
    profile = json.loads(path.read_bytes())
    step = next(item for item in profile["steps"] if item["id"] == "place-transfer")
    step["command"] = [
        "{python}",
        "-B",
        "-m",
        "image_correction.vast_flow_profile",
        "--project-root={root}",
        f"--spec={flow.DEFAULT_SPEC}",
        "place-transfer",
        "--input-dir={transfer_dir}",
    ]
    path.write_text(json.dumps(profile), encoding="utf-8")
    selected = stage.load_target(tmp_path, PROFILE)
    assert selected.destination == target.destination
    assert selected.spec_sha256 == target.spec_sha256


def test_source_pair_rejects_extra_file_and_hardlinked_archive(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
) -> None:
    root, target, manifest, _ = project
    extra = root / SOURCE / "unused.txt"
    extra.write_bytes(b"extra")
    with (
        pytest.raises(stage.TransferStageError, match="exactly"),
        snapshot(root, target, sha(manifest)),
    ):
        pytest.fail("the pair contains unrelated data")
    extra.unlink()
    path = root / SOURCE / flow.TRANSFER_ARCHIVE
    alias = root / SOURCE / "alias"
    os.link(path, alias)
    alias.rename(root / "alias")
    with (
        pytest.raises(stage.TransferStageError, match="regular file"),
        snapshot(root, target, sha(manifest)),
    ):
        pytest.fail("the pair contains a linked archive")


def test_snapshot_refuses_mutated_source_and_leaves_no_transmit_candidate(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, target, manifest, archive = project
    original = stage._copy_and_hash

    def mutate(*args: Any, **kwargs: Any) -> str:
        (root / SOURCE / flow.TRANSFER_ARCHIVE).write_bytes(archive + b"changed")
        return original(*args, **kwargs)

    monkeypatch.setattr(stage, "_copy_and_hash", mutate)
    with pytest.raises(stage.TransferStageError), snapshot(root, target, sha(manifest)):
        pytest.fail("the changed source was accepted")
    assert not list((root / ".tmp" / "stage").glob("transfer-*"))


def test_source_symlink_is_refused_before_snapshot(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
) -> None:
    root, target, manifest, _ = project
    pair = root / SOURCE
    actual = pair.rename(root / "actual-pair")
    if os.name == "nt":
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(pair), str(actual)],
            capture_output=True,
            check=True,
        )
    else:
        pair.symlink_to(actual, target_is_directory=True)
    try:
        with (
            pytest.raises(stage.TransferStageError, match="link"),
            snapshot(root, target, sha(manifest)),
        ):
            pytest.fail("the linked source directory was accepted")
    finally:
        if os.name == "nt":
            pair.rmdir()
        else:
            pair.unlink()
    assert (actual / flow.TRANSFER_MANIFEST).is_file()


@pytest.mark.parametrize(
    "failure", ["truncated", "long", "hash", "interrupted", "cutoff", "conflict"]
)
def test_receive_failure_never_publishes_approval_or_overwrites_existing_data(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], tmp_path: Path, failure: str
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    expired = False

    def check() -> None:
        if expired:
            raise stage.TransferStageError("test cutoff")

    receiver = stage.TransferReceiver(root, target, EPOCH, check)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    data = {"truncated": archive[:-1], "long": archive + b"x", "hash": b"X" + archive[1:]}.get(
        failure, archive
    )
    source = io.BytesIO(data)

    def read(size: int) -> bytes:
        nonlocal expired
        if failure == "interrupted":
            raise KeyboardInterrupt
        result = source.read(size)
        if failure == "cutoff":
            expired = True
        return result

    destination = root / target.destination
    if failure == "conflict":
        destination.mkdir(parents=True)
        (destination / "existing.txt").write_bytes(b"original evidence")
    error = {"conflict": FileExistsError, "interrupted": KeyboardInterrupt}.get(
        failure, stage.TransferStageError
    )
    with pytest.raises(error):
        receiver.receive(STAGING_ID, sha(manifest), read)
    assert not (destination / flow.TRANSFER_MANIFEST).exists()
    assert not (root / stage.RECEIPT_PATH).exists()
    assert not receiver._pending(STAGING_ID).exists()
    if failure == "conflict":
        assert (destination / "existing.txt").read_bytes() == b"original evidence"


def test_failed_publication_removes_only_the_new_links(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    original = os.link
    observed: list[str] = []

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        if dest.parent == root / target.destination or dest == root / stage.RECEIPT_PATH:
            observed.append(dest.name)
            if dest.name == flow.TRANSFER_MANIFEST:
                raise OSError("synthetic publication failure")
        original(source, dest, **kwargs)

    monkeypatch.setattr(stage.os, "link", link)
    with pytest.raises(OSError, match="synthetic"):
        receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
    assert observed == [
        flow.TRANSFER_ARCHIVE,
        Path(stage.RECEIPT_PATH).name,
        flow.TRANSFER_MANIFEST,
    ]
    assert not (root / target.destination).exists()
    assert not (root / stage.RECEIPT_PATH).exists()


def test_late_publication_rolls_back_the_manifest_and_archive(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    expired = False

    def check_time() -> None:
        if expired:
            raise stage.TransferStageError("synthetic publication cutoff")

    receiver = stage.TransferReceiver(root, target, EPOCH, check_time)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    original = os.link

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        nonlocal expired
        original(source, dest, **kwargs)
        if dest == root / target.destination / flow.TRANSFER_MANIFEST:
            expired = True

    monkeypatch.setattr(stage.os, "link", link)
    with pytest.raises(stage.TransferStageError, match="cutoff"):
        receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
    assert not (root / target.destination).exists()
    assert not (root / stage.RECEIPT_PATH).exists()


@pytest.mark.parametrize("boundary", ["archive", "receipt", "manifest"])
def test_interruption_after_publication_link_removes_the_just_linked_target(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    destination = root / target.destination
    public = {
        "archive": destination / flow.TRANSFER_ARCHIVE,
        "receipt": root / stage.RECEIPT_PATH,
        "manifest": destination / flow.TRANSFER_MANIFEST,
    }
    original = os.link

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        original(source, dest, **kwargs)
        if dest == public[boundary]:
            raise KeyboardInterrupt("synthetic publication interruption")

    monkeypatch.setattr(stage.os, "link", link)
    with pytest.raises(KeyboardInterrupt, match="synthetic publication interruption"):
        receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
    assert not any(path.exists() for path in public.values())
    assert not destination.exists()
    assert not receiver._pending(STAGING_ID).exists()


@pytest.mark.parametrize("conflict", ["before-link", "replaced-archive"])
def test_rollback_continues_after_a_conflicting_target_and_preserves_primary_failure(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    conflict: str,
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    destination = root / target.destination
    public_manifest = destination / flow.TRANSFER_MANIFEST
    public_archive = destination / flow.TRANSFER_ARCHIVE
    original = os.link

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        if dest == public_manifest and conflict == "before-link":
            dest.write_bytes(b"unrelated data")
            raise FileExistsError("synthetic competing target")
        original(source, dest, **kwargs)
        if dest == public_manifest:
            public_archive.unlink()
            public_archive.write_bytes(b"unrelated data")
            raise KeyboardInterrupt("synthetic competing target")

    monkeypatch.setattr(stage.os, "link", link)
    error_type = FileExistsError if conflict == "before-link" else KeyboardInterrupt
    with pytest.raises(error_type, match="synthetic competing target"):
        receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
    unrelated = public_manifest if conflict == "before-link" else public_archive
    rolled_back = public_archive if conflict == "before-link" else public_manifest
    assert unrelated.read_bytes() == b"unrelated data"
    assert not rolled_back.exists()
    assert not (root / stage.RECEIPT_PATH).exists()
    assert not receiver._pending(STAGING_ID).exists()


@pytest.mark.parametrize("boundary", ["manifest", "approval", "claim", "archive"])
def test_private_exclusive_link_interruptions_do_not_leave_owned_files(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    pending = receiver._pending(STAGING_ID)
    name = {
        "manifest": flow.TRANSFER_MANIFEST,
        "approval": "approval.json",
        "claim": "claim",
        "archive": flow.TRANSFER_ARCHIVE,
    }[boundary]
    original = os.link
    if boundary in {"claim", "archive"}:
        receiver.prepare(STAGING_ID, sha(manifest), manifest)

    def link(source: Path, dest: Path, **kwargs: Any) -> None:
        original(source, dest, **kwargs)
        if dest == pending / name:
            raise KeyboardInterrupt("synthetic private interruption")

    with monkeypatch.context() as context:
        context.setattr(stage.os, "link", link)
        with pytest.raises(KeyboardInterrupt, match="synthetic private interruption"):
            if boundary in {"manifest", "approval"}:
                receiver.prepare(STAGING_ID, sha(manifest), manifest)
            else:
                receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
    if boundary == "claim":
        # The original prepared pair is still available to abort after claim rollback.
        assert {item.name for item in pending.iterdir()} == {
            flow.TRANSFER_MANIFEST,
            "approval.json",
        }
        receiver.abort(STAGING_ID, sha(manifest))
    assert not pending.exists()
    assert not (root / target.destination).exists()
    assert not (root / stage.RECEIPT_PATH).exists()


def test_abort_reclaims_only_its_prepared_private_files(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], tmp_path: Path
) -> None:
    _, _, manifest, _ = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    other_id = "5678" * 8
    receiver.prepare(other_id, sha(manifest), manifest)
    receiver.abort(STAGING_ID, sha(manifest))
    receiver.abort(STAGING_ID, sha(manifest))
    assert not receiver._pending(STAGING_ID).exists()
    assert receiver._pending(other_id).is_dir()
    assert not (root / target.destination).exists()
    receiver.abort(other_id, sha(manifest))


def test_conflicting_claim_preserves_the_current_receivers_inputs(
    project: tuple[Path, stage.TransferTarget, bytes, bytes], tmp_path: Path
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    receiver = stage.TransferReceiver(root, target, EPOCH, lambda: None)
    receiver.prepare(STAGING_ID, sha(manifest), manifest)
    pending = receiver._pending(STAGING_ID)
    with receiver._claim(STAGING_ID, sha(manifest)):
        with pytest.raises(FileExistsError):
            receiver.abort(STAGING_ID, sha(manifest))
        with pytest.raises(FileExistsError):
            receiver.receive(STAGING_ID, sha(manifest), io.BytesIO(archive).read)
        assert (pending / flow.TRANSFER_MANIFEST).read_bytes() == manifest
        assert (pending / "claim").exists()
    assert not pending.exists()
    assert not (root / target.destination).exists()


def test_host_cli_receive_uses_one_boot_bound_cutoff_and_exact_receipt(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, manifest, archive = project
    root = tmp_path / "host"
    target = make_project(root)
    boot_id = "00112233-4455-6677-8899-aabbccddeeff"
    marker = root / host.SESSION_START_FILE
    marker.write_bytes(host._RentalOrigin(int(EPOCH), boot_id, 10_000, 0).record())
    clock = 10.0
    source = io.BytesIO()
    monkeypatch.setattr(host, "_boot_identity", lambda: boot_id)
    monkeypatch.setattr(host, "_boot_seconds", lambda: clock)
    monkeypatch.setattr(stage.sys, "stdin", SimpleNamespace(fileno=lambda: 999))
    monkeypatch.setattr(stage.select, "select", lambda read, *_: (read, [], []))
    monkeypatch.setattr(stage.os, "read", lambda _, size: source.read(size))
    args = [
        "--project-root",
        str(root),
        "--host-profile",
        PROFILE,
        "--host-sha256",
        target.host_sha256,
        "--spec-sha256",
        target.spec_sha256,
        "--rental-start-epoch",
        EPOCH,
        "--cutoff-epoch",
        str(int(EPOCH) + 20),
    ]
    pending = ["--staging-id", STAGING_ID, "--manifest-sha256", sha(manifest)]
    source = io.BytesIO(manifest)
    assert stage.main(["prepare", *args, *pending]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "prepared"}
    clock = 15.0
    source = io.BytesIO(archive)
    assert stage.main(["receive", *args, *pending]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "received"}
    assert stage.main(["proof", *args]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt == stage.validate_manifest(manifest, sha(manifest), target.spec).receipt(
        target, EPOCH
    )
    clock = 30.0
    assert stage.main(["proof", *args]) == 2
    assert "cutoff" in capsys.readouterr().err


def test_snapshot_refuses_at_validation_cutoff(
    project: tuple[Path, stage.TransferTarget, bytes, bytes],
) -> None:
    root, target, manifest, _ = project
    calls = 0

    def check() -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise stage.TransferStageError("synthetic validation cutoff")

    with (
        pytest.raises(stage.TransferStageError, match="cutoff"),
        snapshot(root, target, sha(manifest), check),
    ):
        pytest.fail("the expired snapshot was accepted")
    assert not list((root / ".tmp" / "stage").glob("transfer-*"))
