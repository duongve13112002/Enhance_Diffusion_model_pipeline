"""Decision 326 (R-073): rescoring a report's readings on the set built from its set.

Invariant under test: a rescored report reuses every row's reading unchanged and re-derives
its flags, accepted record, summary and verdict under the new set, exactly as a live run on
that set would; it is refused unless the new set without its accepted alternatives is the
report's own set; it names its source report (path, digest, set digest), and that binding is
checked on every load. CPU only; readings come from the labelled ``ScriptedVerifier`` double
or are built directly, so nothing here is live evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import ScriptedVerifier
from hypothesis import given, settings
from hypothesis import strategies as st
from test_accepted_alternative_counts import ENTITIES, count_set, documents
from test_count_qualification import ROOT, bind, pinned, qualify

from image_correction.audit_plan import RequirementStatus
from image_correction.config import resolve_runtime_settings
from image_correction.count_observation import CountBound, change_of, observe_count
from image_correction.count_qualification import (
    KIND_REVISIONS,
    SET_SCHEMA_LABELLED,
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    RescoredFrom,
    Thresholds,
    Trial,
    TrialRow,
    _row,
    load_report,
    report_digest,
    rescore_report,
    rescore_rows,
    row_flags,
    set_digest,
    source_set,
    summarise,
    verified_route,
    write_report,
)
from image_correction.paths import ProjectPaths
from image_correction.vlm_selection import identity_digest
from scripts import count_verifier_qualification as cli
from tests.support.tracked_configs import copy_tracked_tree

SOURCE_PATH = "runs/count/source.json"
# Test-only lies: the verifier reads 4 cups where the user counted 3 (decision 325 fixture).
LIES = {"case-000.2": 4, "case-000.4": 4}


def _live(root: Path, **alternatives: Any) -> tuple[CountVerifierSet, CountQualificationReport]:
    cases, truth = documents(root, **alternatives)
    registered = count_set(cases, SET_SCHEMA_LABELLED)
    report = qualify(root, pinned(registered), registered, ScriptedVerifier(truth, lies=LIES))
    return registered, report


def _rescored(root: Path, **alternatives: Any) -> tuple[CountQualificationReport, Any, Any]:
    _plain_set, plain = _live(root)
    new_set, live = _live(root, **alternatives)
    rescored = rescore_report(
        plain, source_path=SOURCE_PATH, source_sha256=report_digest(plain), count_set=new_set
    )
    return plain, rescored, live


def _reading(row: TrialRow) -> tuple[Any, ...]:
    return (row.outcome, row.error_code, row.prompt_sha256, row.status, row.count)


def _judged(row: TrialRow) -> tuple[Any, ...]:
    return (row.attested, row.false_attestation, row.exact, row.unverifiable, row.accepted)


def test_rescoring_equals_a_live_run_on_the_new_set(project_tmp: Path) -> None:
    plain, rescored, live = _rescored(project_tmp, candidate_alternatives=[4])
    # The readings are the source report's, unchanged; the judgement is the live run's.
    assert [_reading(row) for row in rescored.rows] == [_reading(row) for row in plain.rows]
    assert [row.latency_seconds for row in rescored.rows] == [
        row.latency_seconds for row in plain.rows
    ]
    assert [_judged(row) for row in rescored.rows] == [_judged(row) for row in live.rows]
    assert plain.summary.false_attestations == 2 and not plain.passed
    assert rescored.summary.false_attestations == live.summary.false_attestations == 0
    # Latency is the source run's own measure; every judged figure is the live run's.
    timing = {"latency_p50_seconds", "latency_p95_seconds", "latency_max_seconds"}
    assert rescored.passed and [
        item.model_dump(exclude=timing) for item in rescored.summary.kinds
    ] == [item.model_dump(exclude=timing) for item in live.summary.kinds]
    assert (rescored.route, rescored.route_sha256, rescored.thresholds) == (
        plain.route,
        plain.route_sha256,
        plain.thresholds,
    )
    assert rescored.set_sha256 == live.set_sha256 != plain.set_sha256
    assert rescored.rescored_from == RescoredFrom(
        report_path=SOURCE_PATH, report_sha256=report_digest(plain), set_sha256=plain.set_sha256
    )
    # A live report names no source, so its bytes are unchanged by the new field.
    assert "rescored_from" not in live.model_dump(mode="json")


def test_rescoring_a_vacuous_report_cannot_pass_and_a_legacy_one_is_refused(
    project_tmp: Path,
) -> None:
    # Every reading unverifiable (the cntset-20261210 run shape): the rescored verdict is a
    # fail, because rescoring goes through the same run-wide summary; a report written before
    # min_attested_positive_rate existed carries no such threshold and no longer loads.
    cases, truth = documents(project_tmp)
    registered = count_set(cases, SET_SCHEMA_LABELLED)
    status = {
        f"{trial.case_id}.{trial.index}": RequirementStatus.UNVERIFIABLE
        for trial in registered.trials()
    }
    vacuous = qualify(
        project_tmp, pinned(registered), registered, ScriptedVerifier(truth, status=status)
    )
    assert sum(kind.attested_positives for kind in vacuous.summary.kinds) == 0
    assert not vacuous.passed
    alternatives_cases, _truth = documents(project_tmp, candidate_alternatives=[4])
    alternatives = count_set(alternatives_cases, SET_SCHEMA_LABELLED)
    rescored = rescore_report(
        vacuous,
        source_path=SOURCE_PATH,
        source_sha256=report_digest(vacuous),
        count_set=alternatives,
    )
    assert not rescored.passed and not rescored.summary.passed
    path = project_tmp / "runs" / "count" / "legacy.json"
    document = vacuous.model_dump(mode="json")
    del document["thresholds"]["min_attested_positive_rate"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(CountQualificationError, match="min_attested_positive_rate"):
        load_report(path, expected_sha256=identity_digest(document))


def test_a_rescored_report_reads_back_and_binds_like_a_live_one(project_tmp: Path) -> None:
    _plain, rescored, _live_report = _rescored(project_tmp, candidate_alternatives=[4])
    path = project_tmp / "runs" / "count" / "rescored.json"
    digest = write_report(rescored, path)
    assert load_report(path, expected_sha256=digest) == rescored
    # Decision 326: bound under use: attest exactly as a live report of the same route.
    resolved = resolve_runtime_settings(
        bind(pinned(rescored.count_set), project_tmp, rescored), project_tmp
    )
    qualification = resolved.settings.count_verification.qualification  # type: ignore[union-attr]
    assert qualification is not None and qualification.report_sha256 == report_digest(rescored)


def test_the_rescore_command_writes_a_new_report_without_a_profile(project_tmp: Path) -> None:
    plain, rescored, _live_report = _rescored(project_tmp, candidate_alternatives=[4])
    # The command reads the project's own language tables, as in a real root.
    copy_tracked_tree(ROOT, project_tmp, "configs/languages")
    source = project_tmp / SOURCE_PATH
    write_report(plain, source)
    set_path = project_tmp / "data" / "count-set" / "set-v2.json"
    set_path.write_text(json.dumps(rescored.count_set.model_dump(mode="json")), encoding="utf-8")
    argv = [
        "rescore",
        "--project-root",
        str(project_tmp),
        "--report",
        SOURCE_PATH,
        "--set",
        "data/count-set/set-v2.json",
        "--output",
        "runs/count/rescored.json",
    ]
    assert cli.main(argv) == 0
    output = project_tmp / "runs" / "count" / "rescored.json"
    written = load_report(output, expected_sha256=report_digest(rescored))
    assert written == rescored
    # Never overwritten; a set not built from the report's set writes nothing.
    assert cli.main(argv) == 2
    argv[argv.index("--output") + 1] = "runs/count/other.json"
    argv[argv.index("--set") + 1] = SOURCE_PATH
    assert cli.main(argv) == 2
    assert not (project_tmp / "runs" / "count" / "other.json").exists()


def _set_document(registered: CountVerifierSet) -> dict[str, Any]:
    return registered.model_dump(mode="json")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # The new set has no alternatives: nothing to rescore.
        (None, "writes a report on a count-verifier-set/3"),
        # Another image path, set id, case list or claim than the report measured.
        (
            lambda doc: doc["cases"][1].update(source_image="data/count-set/001/other.png"),
            "not built from the report's set",
        ),
        (lambda doc: doc.update(set_id="other-set"), "not built from the report's set"),
        (lambda doc: doc["cases"].pop(), "not built from the report's set"),
        (
            lambda doc: doc["cases"][1]["claims"].__setitem__(
                1,
                {"text": "three cups", "kind": "total", "expected_total": 3, "noun_quote": "cups"},
            ),
            "not built from the report's set",
        ),
    ],
)
def test_rescoring_refuses_a_set_not_built_from_the_reports_set(
    project_tmp: Path, change: Any, message: str
) -> None:
    plain_set, plain = _live(project_tmp)
    document = _set_document(plain_set)
    if change is not None:
        change(document)
        document["cases"][0]["candidate_alternatives"] = [4]
    new_set = CountVerifierSet.model_validate(document)
    with pytest.raises(CountQualificationError, match=message):
        rescore_report(
            plain, source_path=SOURCE_PATH, source_sha256=report_digest(plain), count_set=new_set
        )


def test_rescoring_refuses_a_wrong_digest_a_rescored_or_an_alternatives_source(
    project_tmp: Path,
) -> None:
    plain, rescored, live = _rescored(project_tmp, candidate_alternatives=[4])
    new_set = rescored.count_set
    with pytest.raises(CountQualificationError, match="differs from its digest"):
        rescore_report(plain, source_path=SOURCE_PATH, source_sha256="0" * 64, count_set=new_set)
    with pytest.raises(CountQualificationError, match="never rescored again"):
        rescore_report(
            rescored,
            source_path=SOURCE_PATH,
            source_sha256=report_digest(rescored),
            count_set=new_set,
        )
    # A live report on the set that already carries the alternatives has nothing to rescore.
    with pytest.raises(CountQualificationError, match="writes a report on a count-verifier-set/3"):
        rescore_report(
            live, source_path=SOURCE_PATH, source_sha256=report_digest(live), count_set=new_set
        )


@pytest.mark.parametrize(
    "edit",
    [
        lambda doc: doc["rescored_from"].update(set_sha256="1" * 64),
        lambda doc: doc["rescored_from"].update(report_path="configs/x.json"),
        lambda doc: doc["rescored_from"].update(report_sha256="not-a-digest"),
    ],
)
def test_an_altered_source_binding_is_refused_at_load(project_tmp: Path, edit: Any) -> None:
    _plain, rescored, _live_report = _rescored(project_tmp, candidate_alternatives=[4])
    document = rescored.model_dump(mode="json")
    edit(document)
    path = project_tmp / "runs" / "count" / "tampered.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(CountQualificationError):
        load_report(path, expected_sha256=identity_digest(document))


def test_a_live_report_on_a_set_without_alternatives_cannot_claim_a_source(
    project_tmp: Path,
) -> None:
    _plain_set, plain = _live(project_tmp)
    document = plain.model_dump(mode="json")
    document["rescored_from"] = {
        "report_path": SOURCE_PATH,
        "report_sha256": "2" * 64,
        "set_sha256": plain.set_sha256,
    }
    with pytest.raises(ValueError, match="built from its source report's set"):
        CountQualificationReport.model_validate(document)


def test_the_source_set_is_the_set_without_alternatives(project_tmp: Path) -> None:
    cases, _truth = documents(project_tmp)
    plain = count_set(cases, SET_SCHEMA_LABELLED)
    with_alternatives, _ = documents(project_tmp, source_alternatives=[1])
    built = count_set(with_alternatives, SET_SCHEMA_LABELLED)
    assert source_set(plain) == plain
    assert set_digest(source_set(built)) == set_digest(plain)


# --- the source report a rescored report names (opus 2c review F5) ----------------------------


def _bound(root: Path, rescored: CountQualificationReport) -> Any:
    return bind(pinned(rescored.count_set), root, rescored)


def test_a_rescored_report_re_verifies_its_source_when_the_file_exists(
    project_tmp: Path,
) -> None:
    plain, rescored, _live_report = _rescored(project_tmp, candidate_alternatives=[4])
    write_report(plain, project_tmp / SOURCE_PATH)
    route = verified_route(_bound(project_tmp, rescored), ProjectPaths(project_tmp))
    assert route.route_kind == "vlm" and route.report_sha256 == report_digest(rescored)


def test_a_pruned_source_keeps_the_report_bound_as_provenance_only(project_tmp: Path) -> None:
    _plain, rescored, _live_report = _rescored(project_tmp, candidate_alternatives=[4])
    assert not (project_tmp / SOURCE_PATH).exists()
    route = verified_route(_bound(project_tmp, rescored), ProjectPaths(project_tmp))
    assert route.report_sha256 == report_digest(rescored)


def test_a_source_file_that_is_no_longer_the_named_report_refuses(project_tmp: Path) -> None:
    plain, rescored, live = _rescored(project_tmp, candidate_alternatives=[4])
    assert report_digest(live) != report_digest(plain)
    # Another report's bytes sit where the source was: its digest is not the recorded one.
    write_report(live, project_tmp / SOURCE_PATH)
    with pytest.raises(CountQualificationError, match="rescored_from source report"):
        verified_route(_bound(project_tmp, rescored), ProjectPaths(project_tmp))


def test_a_report_whose_rows_are_not_its_sources_readings_refuses(project_tmp: Path) -> None:
    # Readings of another run, named as if they were the source's: the source file is the
    # recorded report (its digest holds), but rescoring it does not give the bound report.
    plain_set, plain = _live(project_tmp)
    _cases, truth = documents(project_tmp)
    other = qualify(project_tmp, pinned(plain_set), plain_set, ScriptedVerifier(truth))
    assert other.set_sha256 == plain.set_sha256 and other.rows != plain.rows
    new_set, _live_report = _live(project_tmp, candidate_alternatives=[4])
    from_other = rescore_report(
        other, source_path=SOURCE_PATH, source_sha256=report_digest(other), count_set=new_set
    )
    forged = from_other.model_copy(
        update={
            "rescored_from": RescoredFrom(
                report_path=SOURCE_PATH,
                report_sha256=report_digest(plain),
                set_sha256=plain.set_sha256,
            )
        }
    )
    write_report(plain, project_tmp / SOURCE_PATH)
    with pytest.raises(CountQualificationError, match="not the rescoring of its rescored_from"):
        verified_route(_bound(project_tmp, forged), ProjectPaths(project_tmp))


_STATUSES = st.sampled_from(
    [
        RequirementStatus.SATISFIED,
        RequirementStatus.VIOLATED,
        RequirementStatus.UNVERIFIABLE,
        None,  # a failed call
    ]
)


def _built_rows(trials: tuple[Trial, ...], readings: list[tuple[Any, int, int]]) -> list[TrialRow]:
    rows: list[TrialRow] = []
    for trial, (status, observed, source) in zip(trials, readings, strict=True):
        if status is None:
            rows.append(_row(trial, "call_failed", "timeout", None, None, None, 0.5))
            continue
        if trial.kind == "total":
            count = observe_count(
                trial.claim,
                CountBound.EXACT,
                trial.expected_total,
                observed,
                ENTITIES,
                fields=True,
                reading=trial.reading,
            )
        else:
            change = change_of(trial.claim, ENTITIES, fields=True, reading=trial.reading)
            count = observe_count(
                trial.claim,
                CountBound.RELATIVE,
                None if change is None else abs(change),
                observed,
                ENTITIES,
                source=source,
                fields=True,
                reading=trial.reading,
            )
        rows.append(_row(trial, "answered", None, "a" * 64, status, count, 0.5))
    return rows


def _readings(size: int) -> st.SearchStrategy[list[tuple[Any, int, int]]]:
    return st.lists(
        st.tuples(_STATUSES, st.integers(0, 6), st.integers(0, 6)), min_size=size, max_size=size
    )


@settings(max_examples=60, deadline=None)
@given(data=st.data())
def test_rescoring_with_no_alternatives_reproduces_the_rows_and_summary(
    data: st.DataObject, tmp_path_factory: pytest.TempPathFactory
) -> None:
    root = tmp_path_factory.mktemp("rescore-none")
    cases, _truth = documents(root)
    trials = count_set(cases, SET_SCHEMA_LABELLED).trials()
    rows = _built_rows(trials, data.draw(_readings(len(trials))))
    bound = Thresholds(
        min_cases=1, max_false_attestations=0, min_attested_positive_rate=0.1, confidence=0.95
    )
    assert list(rescore_rows(trials, rows)) == rows
    assert summarise(rescore_rows(trials, rows), bound, KIND_REVISIONS) == summarise(
        rows, bound, KIND_REVISIONS
    )


@settings(max_examples=60, deadline=None)
@given(
    data=st.data(),
    candidate=st.lists(st.integers(0, 6).filter(lambda value: value != 3), max_size=3, unique=True),
    source=st.lists(st.integers(0, 6).filter(lambda value: value != 2), max_size=3, unique=True),
)
def test_rescored_flags_are_the_new_sets_judgement_of_the_same_reading(
    data: st.DataObject,
    candidate: list[int],
    source: list[int],
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    root = tmp_path_factory.mktemp("rescore-alternatives")
    cases, _truth = documents(root)
    trials = count_set(cases, SET_SCHEMA_LABELLED).trials()
    rows = _built_rows(trials, data.draw(_readings(len(trials))))
    alternatives: dict[str, Any] = {}
    if candidate:
        alternatives["candidate_alternatives"] = sorted(candidate)
    if source:
        alternatives["source_alternatives"] = sorted(source)
    new_cases, _ = documents(root, **alternatives)
    new_trials = count_set(new_cases, SET_SCHEMA_LABELLED).trials()
    rescored = rescore_rows(new_trials, rows)
    for trial, old, new in zip(new_trials, rows, rescored, strict=True):
        assert _reading(new) == _reading(old)
        assert (new.attested, new.false_attestation, new.exact, new.unverifiable) == row_flags(
            trial, new.status, new.count
        )
        # A case without alternatives is judged exactly as before.
        if trial.case_id == "case-001":
            assert new == old
