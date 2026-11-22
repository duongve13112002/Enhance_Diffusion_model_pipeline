"""Capture and diagnosis of an audit reply that failed validation (decision 555; R-261).

Pre-mortem classes U-3, U-4, L-4, L-5, F-5..F-8, P-6, P-7: the record keys on the provider,
holds no credential or request, is bounded, survives a lone surrogate, is written once per call
identity, re-resolves its directory after creating it, and a write failure never changes the
audit outcome. The service-level capture per provider is in ``test_cloud_audit_service``.
"""

from __future__ import annotations

import hashlib
import json
import sys
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from image_correction.audit_reply_failure import (
    AUDIT_CAPTURE_SCHEMA_VERSION,
    AuditReplyCapture,
    AuditReplyClassification,
    FailedAuditReply,
    audit_reply_capture_from_settings,
    capture_file_name,
    classify_audit_reply_error,
)
from image_correction.capture_directory_guard import (
    NO_NEIGHBOURS,
    CaptureNeighbours,
    _path_parts,
    write_site_refusal,
)
from image_correction.observation_audit import ObservationAuditError
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.planner_failure_capture import reply_sha256

DIRECTORY = "runs/audit-failure-capture"
SECRET = "sk-ant-api03-DUMMY-NOT-A-REAL-KEY"
ALLOWED_CATEGORIES = {"json_structure", "payload_validation", "contract", "other"}


def failed(
    content: str = '{"r0": {"answer": "maybe"}}',
    *,
    provider: str = "claude",
    model: str = "claude-haiku-5-5",
    request: str = "job-1",
    call: str | None = "1" * 64,
    stage: str = "observations",
    code: str = "response_validation_failed",
) -> FailedAuditReply:
    return FailedAuditReply(
        content=content,
        sha256=reply_sha256(content),
        provider_id=provider,
        model_id=model,
        request_id=request,
        call_id_sha256=call,
        stage=stage,
        failure_code=code,
        classification=AuditReplyClassification("contract", ("root",), ("answer_not_allowed",)),
    )


def capture(root: Path, max_bytes: int = 10_000) -> AuditReplyCapture:
    return AuditReplyCapture(ProjectPaths(root), DIRECTORY, max_bytes)


def saved(root: Path) -> list[Path]:
    folder = root / DIRECTORY
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def test_a_record_names_the_provider_and_holds_only_closed_fields(tmp_path: Path) -> None:
    reply = failed()
    assert capture(tmp_path).save(reply) == "written"
    (path,) = saved(tmp_path)
    assert path.name == capture_file_name(reply) and path.name.startswith("claude-")
    record = json.loads(path.read_bytes())
    assert set(record) == {
        "schema_version",
        "response_sha256",
        "provider_id",
        "model_id",
        "request_id",
        "call_id_sha256",
        "stage",
        "failure_code",
        "classification",
        "response_text",
    }
    assert record["schema_version"] == AUDIT_CAPTURE_SCHEMA_VERSION
    assert record["classification"] == {
        "category": "contract",
        "locations": ["root"],
        "codes": ["answer_not_allowed"],
    }
    assert record["response_text"] == reply.content
    assert SECRET not in repr(reply) and "<redacted>" in repr(reply)


def test_the_same_reply_from_two_providers_models_jobs_or_calls_is_kept_apart(
    tmp_path: Path,
) -> None:
    variants = [
        failed(),
        failed(provider="gemini", model="gemini-x"),
        failed(model="claude-sonnet-5-5"),
        failed(request="job-2"),
        failed(call="2" * 64),
        failed(call=None),
    ]
    writer = capture(tmp_path)
    assert [writer.save(item) for item in variants] == ["written"] * len(variants)
    assert len({path.name for path in saved(tmp_path)}) == len(variants)
    assert writer.save(variants[0]) == "exists"
    assert len(saved(tmp_path)) == len(variants)


def test_an_existing_record_is_never_overwritten(tmp_path: Path) -> None:
    writer = capture(tmp_path)
    reply = failed()
    writer.save(reply)
    (path,) = saved(tmp_path)
    before = path.read_bytes()
    assert writer.save(reply) == "exists" and path.read_bytes() == before


def test_concurrent_writers_of_one_identity_write_exactly_once(tmp_path: Path) -> None:
    writer = capture(tmp_path)
    reply = failed()
    barrier = threading.Barrier(8)
    labels: list[str] = []

    def work() -> None:
        barrier.wait()
        labels.append(writer.save(reply))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(labels) == ["exists"] * 7 + ["written"]
    (path,) = saved(tmp_path)
    assert json.loads(path.read_bytes())["response_text"] == reply.content


EXTENDED = "\\\\?\\"


def test_an_extended_drive_spelling_of_a_directory_compares_equal_to_the_plain_one() -> None:
    # CPython 3.12 ``ntpath.realpath(strict=False)`` returns the prefixed spelling of a directory
    # that another thread creates between its two probes (measured: Win32 errors 3 then 2).
    plain = r"D:\proj\runs\audit-failure-capture"
    assert _path_parts(EXTENDED + plain) == _path_parts(plain)
    assert _path_parts(Path(EXTENDED + plain)) == _path_parts(plain)
    # Device and UNC forms are not drive paths: they stay distinct (fail closed).
    assert _path_parts(EXTENDED + "UNC" + "\\srv\\share\\runs\\x") != _path_parts(
        r"\\srv\share\runs\x"
    )
    assert _path_parts(EXTENDED + "GLOBALROOT" + r"\Device\runs\x") != _path_parts(
        r"GLOBALROOT\Device\runs\x"
    )


class _ExtendedFirstResolve:
    """The measured Windows race made deterministic: the first resolve of the not yet created
    capture directory comes back with the extended drive prefix, as in the CI failure."""

    def __init__(self, inner: ProjectPaths) -> None:
        self._inner = inner
        self.root = inner.root
        self.prefixed = 0

    def resolve(self, candidate: str | Path, **kwargs: Any) -> Path:
        resolved = self._inner.resolve(candidate, **kwargs)
        if self.prefixed == 0 and isinstance(candidate, str) and not resolved.exists():
            self.prefixed += 1
            return Path(EXTENDED + str(resolved))
        return resolved


@pytest.mark.skipif(sys.platform != "win32", reason="the extended drive spelling is Windows-only")
def test_a_prefixed_resolve_of_a_new_directory_still_writes_once(tmp_path: Path) -> None:
    writer = capture(tmp_path)
    paths = _ExtendedFirstResolve(ProjectPaths(tmp_path))
    writer._paths = paths  # type: ignore[assignment]
    reply = failed()
    assert writer.save(reply) == "written"
    assert paths.prefixed == 1
    assert writer.save(reply) == "exists"
    (path,) = saved(tmp_path)
    assert json.loads(path.read_bytes())["response_text"] == reply.content


@pytest.mark.skipif(sys.platform != "win32", reason="the extended drive spelling is Windows-only")
@pytest.mark.parametrize("target", ["runs", "outside"])
def test_a_prefixed_spelling_does_not_loosen_the_write_site_refusal(
    tmp_path: Path, target: str
) -> None:
    # The refusal is on the resolved parts: the runs root itself, or a directory outside runs,
    # is refused with or without the prefix.
    directory = tmp_path / target
    for spelling in (directory, Path(EXTENDED + str(directory))):
        assert (
            write_site_refusal(tmp_path, spelling, neighbours=NO_NEIGHBOURS, output_directory=None)
            == "runs"
        )
    inside = tmp_path / "runs" / "cap"
    assert (
        write_site_refusal(
            tmp_path,
            Path(EXTENDED + str(inside)),
            neighbours=NO_NEIGHBOURS,
            output_directory="runs/cap",
        )
        == "request.output_dir"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="the extended drive spelling is Windows-only")
def test_a_prefixed_realpath_of_the_reference_directories_compares_equal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The racing ``realpath`` also feeds the runs root, the request directory and the neighbours.
    monkeypatch.setattr(
        "image_correction.capture_directory_guard.os.path.realpath",
        lambda path: EXTENDED + str(path),
    )
    inside = tmp_path / "runs" / "cap"
    neighbours = CaptureNeighbours(directories=(("neighbour", "runs/cap"),))
    assert (
        write_site_refusal(tmp_path, inside, neighbours=NO_NEIGHBOURS, output_directory=None)
        is None
    )
    assert (
        write_site_refusal(tmp_path, inside, neighbours=NO_NEIGHBOURS, output_directory="runs/cap")
        == "request.output_dir"
    )
    assert (
        write_site_refusal(tmp_path, inside, neighbours=neighbours, output_directory=None)
        == "neighbour"
    )


@pytest.mark.skipif(sys.platform != "win32", reason="the extended drive spelling is Windows-only")
def test_a_prefixed_capture_directory_still_meets_its_configured_neighbours(
    tmp_path: Path,
) -> None:
    # Only the capture directory carries the prefix here; the neighbours resolve plain, so the
    # refusal depends on ``resolved_overlap`` comparing the directory without the prefix.
    inside = Path(EXTENDED + str(tmp_path / "runs" / "cap"))
    directory_neighbour = CaptureNeighbours(directories=(("owned_directory", "runs/cap/sub"),))
    file_neighbour = CaptureNeighbours(files=(("owned_file", "runs/cap/ledger.json"),))
    apart = CaptureNeighbours(
        directories=(("other_directory", "runs/other"),),
        files=(("other_file", "runs/other/ledger.json"),),
    )
    for neighbours, key in (
        (directory_neighbour, "owned_directory"),
        (file_neighbour, "owned_file"),
    ):
        assert (
            write_site_refusal(tmp_path, inside, neighbours=neighbours, output_directory=None)
            == key
        )
        assert neighbours.resolved_overlap(tmp_path, inside) == key
    assert apart.resolved_overlap(tmp_path, inside) is None
    assert write_site_refusal(tmp_path, inside, neighbours=apart, output_directory=None) is None


def test_a_write_error_that_is_not_an_existing_record_stays_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, *args: Any, **kwargs: Any) -> Any:
        raise PermissionError(13, "denied")

    monkeypatch.setattr(Path, "open", refuse)
    assert capture(tmp_path).save(failed()) == "failed"
    monkeypatch.undo()
    assert saved(tmp_path) == []


@pytest.mark.parametrize(
    "content",
    ["\ud800", "a\udfffb", "\ud83d", "emoji \U0001f600", "\x00nul", "\ufeffbom", "\u202ebidi", ""],
)
def test_awkward_reply_text_round_trips_and_never_raises(tmp_path: Path, content: str) -> None:
    reply = failed(content)
    assert capture(tmp_path).save(reply) == "written"
    (path,) = saved(tmp_path)
    assert json.loads(path.read_bytes())["response_text"] == content
    assert reply.sha256 == hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest()


def test_a_reply_whose_digest_does_not_match_writes_nothing(tmp_path: Path) -> None:
    reply = failed()
    assert capture(tmp_path).save(replace(reply, sha256="0" * 64)) == "failed"
    assert capture(tmp_path).save(replace(reply, sha256="XYZ")) == "failed"
    assert saved(tmp_path) == []


def test_the_bound_is_on_the_saved_record_and_nothing_is_written_over_it(tmp_path: Path) -> None:
    reply = failed("x" * 400)
    assert capture(tmp_path, 100).save(reply) == "too_large"
    assert saved(tmp_path) == []
    # The bound counts the record, not the reply text alone: grow it to exactly the record size.
    assert capture(tmp_path, 10_000).save(reply) == "written"
    size = saved(tmp_path)[0].stat().st_size
    assert size > 400
    other = failed("y" * 400, call="3" * 64)
    assert capture(tmp_path, size - 1).save(other) == "too_large"
    assert capture(tmp_path, size).save(other) == "written"


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "10", None])
def test_max_bytes_must_be_a_positive_integer(tmp_path: Path, bad: Any) -> None:
    with pytest.raises(ValueError):
        AuditReplyCapture(ProjectPaths(tmp_path), DIRECTORY, bad)


def test_there_is_no_source_ceiling_on_max_bytes(tmp_path: Path) -> None:
    assert capture(tmp_path, 10**12).save(failed()) == "written"


@pytest.mark.parametrize(
    "directory",
    ["", "audit", "../outside", "/abs/runs/x", "C:/x/runs", "runs/../audit", "docs/runs/x"],
)
def test_a_directory_outside_runs_is_refused_at_composition(tmp_path: Path, directory: str) -> None:
    with pytest.raises((ProjectPathError, ValueError)):
        AuditReplyCapture(ProjectPaths(tmp_path), directory, 1000)


def test_a_write_error_is_a_label_and_never_an_exception(tmp_path: Path) -> None:
    (tmp_path / "runs").write_text("a file where the directory should be", encoding="utf-8")
    assert capture(tmp_path).save(failed()) == "failed"


def _link(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this account cannot create a symlink")


def test_a_link_planted_after_composition_is_caught_at_the_write(tmp_path: Path) -> None:
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    (root / "runs").mkdir(parents=True)
    outside.mkdir()
    writer = capture(root)
    _link(root / DIRECTORY, outside)
    assert writer.save(failed()) == "failed"
    assert list(outside.iterdir()) == []


def test_a_directory_that_is_a_link_outside_the_project_is_refused_at_composition(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    (root / "runs").mkdir(parents=True)
    outside.mkdir()
    _link(root / DIRECTORY, outside)
    with pytest.raises(ProjectPathError):
        capture(root)


def test_the_switch_off_builds_no_writer_and_creates_no_directory(tmp_path: Path) -> None:
    from image_correction.config import AuditFailureCaptureSettings

    class Planner:
        audit_failure_capture = AuditFailureCaptureSettings(
            enabled=False, directory=DIRECTORY, max_bytes=1000
        )

    paths = ProjectPaths(tmp_path)
    assert audit_reply_capture_from_settings(paths, None) is None
    assert audit_reply_capture_from_settings(paths, Planner()) is None  # type: ignore[arg-type]
    assert not (tmp_path / "runs").exists()
    Planner.audit_failure_capture = AuditFailureCaptureSettings(
        enabled=True, directory=DIRECTORY, max_bytes=1000
    )
    built = audit_reply_capture_from_settings(paths, Planner())  # type: ignore[arg-type]
    assert isinstance(built, AuditReplyCapture)


class _Inner(BaseModel):
    answer: int


class _Outer(BaseModel):
    items: list[_Inner]


def test_the_classifier_names_codes_and_closed_locations_but_never_a_value() -> None:
    with pytest.raises(ValidationError) as caught:
        _Outer.model_validate({"items": [{"answer": "SECRET-VALUE"}], "../../x" * 50: 1})
    label = classify_audit_reply_error(caught.value)
    text = json.dumps([label.category, label.locations, label.codes, label.summary()])
    assert "SECRET-VALUE" not in text and "../../x" not in text
    assert label.category == "payload_validation"
    assert all(len(item) < 80 for item in label.locations)


def test_the_classifier_reports_the_fixed_sentence_of_a_contract_error_as_a_slug() -> None:
    label = classify_audit_reply_error(ObservationAuditError("Answer is not allowed!"))
    assert (label.category, label.codes) == ("contract", ("answer_is_not_allowed",))
    assert label.summary() == "contract:answer_is_not_allowed"


class _CodedError(Exception):
    code = "json_nan"


def test_a_coded_client_error_and_an_unknown_one_get_closed_categories() -> None:
    assert classify_audit_reply_error(_CodedError()).summary() == "json_structure:json_nan"
    unknown = classify_audit_reply_error(RuntimeError("secret text"))
    assert (unknown.category, unknown.codes) == ("other", ("other_validation",))


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=20), children, max_size=3)
    ),
    max_leaves=12,
)


@settings(max_examples=150)
@given(JSON_VALUES)
def test_property_the_diagnosis_alphabet_is_closed_whatever_the_reply(payload: Any) -> None:
    try:
        _Outer.model_validate(payload)
    except ValidationError as error:
        label = classify_audit_reply_error(error)
    else:
        return
    assert label.category in ALLOWED_CATEGORIES
    assert len(label.locations) == len(label.codes) <= 8
    for location in label.locations:
        assert all(
            part in {"item", "unknown", "root", "items", "answer"} or part.isidentifier()
            for part in location.split(".")
        )
        assert len(location.split(".")) <= 4
    serialized = json.dumps([label.locations, label.codes])
    for leaf in _strings(payload):
        if len(leaf) >= 3:
            assert leaf not in serialized or leaf in {"item", "items", "answer", "unknown", "root"}


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for part in value for item in _strings(part)]
    if isinstance(value, dict):
        return [item for key, part in value.items() for item in [key, *_strings(part)]]
    return []


@settings(max_examples=100)
@given(st.text(max_size=60))
def test_property_any_text_round_trips_through_a_record(
    tmp_path_factory: pytest.TempPathFactory, content: str
) -> None:
    root = tmp_path_factory.mktemp("capture")
    assert capture(root, 100_000).save(failed(content)) == "written"
    (path,) = saved(root)
    assert json.loads(path.read_bytes())["response_text"] == content
