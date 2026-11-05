"""T-VLM-GAPS-1A part D (decision 555): the failure-capture directories stay apart from owned ones.

Fail-closed allowlist invariant under test: a capture directory (planner or audit, enabled or not)
never equals, contains or sits inside a directory another component owns (evidence trees, store
artifact roots, call-ledger directories) or a request's run directory. The load-time check is
lexical; the write site compares resolved paths, so a link planted after load writes nothing.
Comparison is component-wise, NFC- and case-folded, and ignores a trailing dot or space.
"""

from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_reply_failure import AuditReplyCapture
from image_correction.capture_directory_guard import (
    NO_NEIGHBOURS,
    CaptureNeighbours,
    directory_parts,
    parts_overlap,
    write_site_refusal,
)
from image_correction.config import (
    AuditFailureCaptureSettings,
    PlannerSchemaFailureCaptureSettings,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import PlannerFailureCapture
from tests.unit.test_audit_failure_capture import _link, failed
from tests.unit.test_gemini_edit_profiles import edit_raw, load, refused
from tests.unit.test_planner_failure_capture import _failed

AUDIT_KEY = "requirement_planner.audit_failure_capture.directory"
PLANNER_KEY = "requirement_planner.schema_failure_capture.directory"
CAPTURE = "runs/audit-failure-capture"


def overlap(first: str, second: str) -> bool:
    return parts_overlap(directory_parts(first), directory_parts(second))


@pytest.mark.parametrize(
    "form",
    [
        "runs/a",
        "./runs/a",
        "runs//a",
        "runs/a/",
        "runs/a/.",
        "runs/./a",
        "runs\\a",
        "runs/a/b",
        "runs/a/b/c",
        "runs/A",
    ],
)
def test_capture_overlap_lexical_forms(form: str) -> None:
    assert overlap(form, "runs/a")
    assert overlap("runs/a", form)


def test_capture_overlap_is_component_wise_never_a_string_prefix() -> None:
    assert not overlap("runs/audit", "runs/audit-2")
    assert not overlap("runs/a", "runs/ab")
    assert not overlap("runs/a", "runs/b")
    assert not overlap("runs", "")


def test_capture_sibling_prefix_is_not_overlap() -> None:
    neighbours = CaptureNeighbours(directories=(("evidence", "runs/claude-provider/evidence"),))
    assert neighbours.lexical_overlap("runs/claude-provider/evidence-2") is None
    assert neighbours.lexical_overlap("runs/claude-provider/evidenc") is None
    assert neighbours.lexical_overlap("runs/claude-provider/evidence/x") == "evidence"
    assert neighbours.lexical_overlap("runs/claude-provider") == "evidence"


def test_capture_overlap_case_and_unicode() -> None:
    assert overlap("runs/Audit", "runs/audit")
    # NFC and NFD spell one directory; casefold also folds ß to ss (a documented false positive:
    # refusing a rare spelling is the safe side).
    assert overlap(unicodedata.normalize("NFC", "runs/é"), unicodedata.normalize("NFD", "runs/é"))
    assert overlap("runs/ß", "runs/ss")
    # A fullwidth letter is another name on every supported file system.
    assert not overlap("runs/ａ", "runs/a")  # noqa: RUF001
    # Turkish dotless i: the case-insensitive upper-case table maps it to I, so it aliases i.
    assert overlap("runs/ı", "runs/i")  # noqa: RUF001


def test_capture_windows_alias_forms() -> None:
    assert overlap("runs/a.", "runs/a")
    assert overlap("runs/a ", "runs/a")
    assert overlap("runs/a. .", "runs/a")
    for refused_form in ("runs/a:stream", "C:/runs/a", "\\\\?\\C:\\runs\\a"):
        with pytest.raises(ValidationError):
            PlannerSchemaFailureCaptureSettings.model_validate(
                {"enabled": False, "directory": refused_form}
            )


@pytest.mark.parametrize(
    "directory",
    [
        "runs",
        "",
        "/abs",
        "C:/x",
        "~/x",
        ".tmp/x",
        "runs/a/../b",
        "runs/../x",
        "runs/" + "a" * 600,
        "other/x",
    ],
)
def test_capture_directory_shape_refusals(directory: str) -> None:
    with pytest.raises(ValidationError):
        PlannerSchemaFailureCaptureSettings.model_validate(
            {"enabled": False, "directory": directory}
        )
    with pytest.raises(ValidationError):
        AuditFailureCaptureSettings.model_validate(
            {"enabled": False, "directory": directory, "max_bytes": 1000}
        )


# --- the profile (load time) --------------------------------------------------------------------


def with_capture(key: str, directory: str, **updates: Any) -> dict[str, Any]:
    raw = edit_raw()
    block = "audit_failure_capture" if key == AUDIT_KEY else "schema_failure_capture"
    raw["requirement_planner"][block]["directory"] = directory
    for path, value in updates.items():
        node = raw
        *parents, leaf = path.split("__")
        for part in parents:
            node = node[part]
        node[leaf] = value
    return raw


def test_the_committed_edit_profile_loads_and_names_its_neighbours() -> None:
    neighbours = load(edit_raw()).capture_neighbours()
    keys = {key for key, _ in (*neighbours.directories, *neighbours.files)}
    assert {"claude.evidence_directory", "correction.store.artifact_root"} <= keys
    assert "generation_pipeline.store.artifact_root" in keys


def test_capture_vs_each_other_directory() -> None:
    neighbours = load(edit_raw()).capture_neighbours()
    checked = 0
    for key in (AUDIT_KEY, PLANNER_KEY):
        for _name, path in neighbours.directories:
            for directory in (path, f"{path}/inside", str(Path(path).parent)):
                if len(Path(directory).parts) < 2 or not directory.removeprefix("./").startswith(
                    "runs"
                ):
                    continue
                checked += 1
                refused(with_capture(key, directory), f"{key} must not overlap")
        for name, path in neighbours.files:
            parent = str(Path(path.removeprefix("./")).parent).replace("\\", "/")
            if len(Path(parent).parts) < 2 or not parent.startswith("runs"):
                continue
            checked += 1
            # The neighbour named may be another one sharing the same directory.
            assert name
            refused(with_capture(key, parent), f"{key} must not overlap")
    assert checked >= 10


def test_the_refusal_names_both_keys() -> None:
    raw = with_capture(AUDIT_KEY, "runs/claude-provider/evidence/audit")
    refused(raw, f"{AUDIT_KEY} must not overlap claude.evidence_directory")
    raw = with_capture(PLANNER_KEY, "./runs/corrections/planner")
    refused(raw, f"{PLANNER_KEY} must not overlap correction.store.artifact_root")


def test_a_disabled_capture_is_still_checked() -> None:
    raw = with_capture(AUDIT_KEY, "runs/corrections/x")
    assert raw["requirement_planner"]["audit_failure_capture"]["enabled"] is False
    refused(raw, "must not overlap correction.store.artifact_root")


def test_an_apart_capture_directory_loads_and_enabling_it_changes_nothing_else() -> None:
    raw = with_capture(AUDIT_KEY, "runs/some-other-place/audit")
    raw["requirement_planner"]["audit_failure_capture"]["enabled"] = True
    assert load(raw).requirement_planner is not None


def test_the_planner_and_audit_directories_stay_apart_with_their_message() -> None:
    refused(
        with_capture(PLANNER_KEY, "runs/audit-failure-capture/nested"),
        "must not be equal or nested",
    )


# --- the write site (resolved paths) ------------------------------------------------------------


def audit_capture(
    root: Path, neighbours: CaptureNeighbours = NO_NEIGHBOURS, directory: str = CAPTURE
) -> AuditReplyCapture:
    return AuditReplyCapture(ProjectPaths(root), directory, 10_000, neighbours)


def planner_capture(
    root: Path, neighbours: CaptureNeighbours = NO_NEIGHBOURS, directory: str = CAPTURE
) -> PlannerFailureCapture:
    return PlannerFailureCapture(ProjectPaths(root), directory, neighbours)


def written(root: Path, directory: str = CAPTURE) -> list[Path]:
    folder = root / directory
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


@pytest.mark.parametrize(
    "output_dir",
    [
        CAPTURE,
        "./runs/audit-failure-capture/",
        "runs/Audit-Failure-Capture",
        f"{CAPTURE}/job-1",
        f"{CAPTURE}/job-1/vlm",
        "runs",
    ],
)
def test_capture_write_refused_inside_or_around_output_dir(tmp_path: Path, output_dir: str) -> None:
    audit = audit_capture(tmp_path)
    assert audit.save(failed(), output_directory=output_dir) == "failed"
    planner = planner_capture(tmp_path)
    assert planner.save(_failed(), max_bytes=100_000, output_directory=output_dir) == "failed"
    assert written(tmp_path) == [] and not (tmp_path / CAPTURE).exists()


@pytest.mark.parametrize("output_dir", ["runs/job-1", "runs/job-1/vlm", "runs/audit-failure", None])
def test_capture_write_unaffected_when_apart(tmp_path: Path, output_dir: str | None) -> None:
    assert audit_capture(tmp_path).save(failed(), output_directory=output_dir) == "written"
    assert (
        planner_capture(tmp_path).save(_failed(), max_bytes=100_000, output_directory=output_dir)
        == "written"
    )
    assert len(written(tmp_path)) == 2


def test_both_captures_share_the_overlap_predicate(tmp_path: Path) -> None:
    neighbours = CaptureNeighbours(directories=(("claude.evidence_directory", CAPTURE),))
    assert audit_capture(tmp_path, neighbours).save(failed()) == "failed"
    assert planner_capture(tmp_path, neighbours).save(_failed(), max_bytes=100_000) == "failed"
    assert written(tmp_path) == []
    # Files: the capture directory that is the ledger's own directory is refused, a sub-directory
    # of it is apart.
    files = CaptureNeighbours(files=(("claude.ledger.path", f"{CAPTURE}/ledger.sqlite3"),))
    assert audit_capture(tmp_path, files).save(failed()) == "failed"
    assert audit_capture(tmp_path, files, f"{CAPTURE}/sub").save(failed()) == "written"


def test_capture_link_swapped_after_load_refused(tmp_path: Path) -> None:
    owned = tmp_path / "runs" / "claude-provider" / "evidence"
    owned.mkdir(parents=True)
    neighbours = CaptureNeighbours(
        directories=(("claude.evidence_directory", "runs/claude-provider/evidence"),)
    )
    audit = audit_capture(tmp_path, neighbours)
    planner = planner_capture(tmp_path, neighbours)
    _link(tmp_path / CAPTURE, owned)
    assert audit.save(failed()) == "failed"
    assert planner.save(_failed(), max_bytes=100_000) == "failed"
    assert list(owned.iterdir()) == []


@pytest.mark.parametrize("directory", ["runs", "./runs/", "RUNS", "runs .", ".", "", "other/dir"])
def test_the_runs_root_and_anything_outside_it_is_no_capture_directory_lexically(
    directory: str,
) -> None:
    # Residual 2 of the first review: the guard now also covers the ``runs`` root itself.
    assert NO_NEIGHBOURS.lexical_overlap(directory) == "runs"


@pytest.mark.parametrize("directory", ["runs/a", "./runs/a/b", "runs/Audit-Failure-Capture"])
def test_a_proper_subdirectory_of_runs_is_apart_from_no_neighbours(directory: str) -> None:
    assert NO_NEIGHBOURS.lexical_overlap(directory) is None


def test_a_link_to_the_runs_root_is_refused_at_both_write_sites(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    audit = audit_capture(tmp_path)
    planner = planner_capture(tmp_path)
    _link(tmp_path / CAPTURE, runs)

    assert audit.save(failed()) == "failed"
    assert planner.save(_failed(), max_bytes=100_000) == "failed"
    # Nothing landed in the root the link points at.
    assert not list(runs.glob("*.json"))


def test_write_site_refusal_names_the_runs_root_for_the_root_and_its_parent(
    tmp_path: Path,
) -> None:
    (tmp_path / "runs").mkdir()
    for directory in (tmp_path / "runs", tmp_path):
        assert (
            write_site_refusal(tmp_path, directory, neighbours=NO_NEIGHBOURS, output_directory=None)
            == "runs"
        )
    inside = tmp_path / "runs" / "cap"
    assert (
        write_site_refusal(tmp_path, inside, neighbours=NO_NEIGHBOURS, output_directory=None)
        is None
    )


def test_capture_junction_to_output_dir_refused_at_write(tmp_path: Path) -> None:
    output = tmp_path / "runs" / "job-1" / "vlm"
    output.mkdir(parents=True)
    audit = audit_capture(tmp_path)
    _link(tmp_path / CAPTURE, output)
    assert audit.save(failed(), output_directory="runs/job-1") == "failed"
    assert list(output.iterdir()) == []
    # Without the request directory the same capture is a plain write through the link inside the
    # project, which the existing containment check allows.
    if sys.platform != "win32":
        assert audit.save(failed()) in {"written", "failed"}


def test_audit_failure_capture_record_holds_reply_only(tmp_path: Path) -> None:
    capture = audit_capture(tmp_path)
    assert capture.save(failed(), output_directory="runs/job-1") == "written"
    (record,) = written(tmp_path)
    data = json.loads(record.read_text(encoding="ascii"))
    assert set(data) == {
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
    # The reply is saved once and never overwritten.
    assert capture.save(failed(), output_directory="runs/job-1") == "exists"


# --- H4: the predicate's laws --------------------------------------------------------------------

NAMES = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="/\\:.\x00 "),
    min_size=1,
    max_size=8,
)


@given(st.lists(NAMES, min_size=1, max_size=4), st.lists(NAMES, min_size=0, max_size=3))
def test_property_overlap_is_symmetric_reflexive_and_contains_descendants(
    base: list[str], extra: list[str]
) -> None:
    first = "runs/" + "/".join(base)
    nested = first + "".join(f"/{item}" for item in extra)
    assert overlap(first, first) and overlap(first, nested) and overlap(nested, first)
    assert overlap(first, nested) == overlap(nested, first)


@given(st.lists(NAMES, min_size=1, max_size=4), NAMES)
def test_property_a_sibling_whose_name_extends_ours_never_overlaps(
    base: list[str], suffix: str
) -> None:
    first = "runs/" + "/".join(base)
    sibling = first + suffix
    if directory_parts(sibling) != directory_parts(first):
        assert not overlap(first, sibling)


@given(st.lists(NAMES, min_size=1, max_size=4))
def test_property_aliases_of_one_directory_compare_equal(base: list[str]) -> None:
    plain = "runs/" + "/".join(base)
    aliases = [
        "./" + plain,
        plain.replace("/", "\\"),
        plain + "/",
        plain.upper(),
        unicodedata.normalize("NFD", plain),
        plain + ". ",
    ]
    for alias in aliases:
        assert overlap(plain, alias)
