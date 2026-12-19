"""R3-COUNT-ROUTES: the ``agreement`` count route (R-256; decisions 318, 324; design 2, 5, 6).

Fail-closed allowlist invariants under test:
- an agreement row is SATISFIED only when both members are SATISFIED with clean typed
  readings of the same count (and the same SOURCE count for a relative claim); both
  VIOLATED alike is VIOLATED; anything else is UNVERIFIABLE; a member call failure fails
  the row (``equal_typed_total_v1``);
- the agreement report is combined from exactly one member report per configured member,
  each on the registered set with the profile's thresholds, its stated digest and a route
  equal field by field to the member's configured identity; nothing else is combined;
- the stored member readings are re-checked on load (a tampered row does not load).

CPU only: SAM, the VLM and the verifier are labelled doubles; nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import ScriptedVerifier
from pydantic import ValidationError
from test_sam_count_route import (  # noqa: F401  (english_only_reports is a fixture)
    ScriptedConcepts,
    ScriptedSam,
    _script_project,
    english_only_reports,
    registered,
    run_sam,
    runtime,
    sam_document,
    sam_truth,
    words_case,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.count_observation import CountBound
from image_correction.count_qualification import (
    AGREEMENT_KIND_REVISIONS,
    AGREEMENT_MEMBER_FAILED,
    AGREEMENT_RULE,
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    MemberReading,
    agreement_reading,
    combine_agreement,
    read_member_report,
    report_digest,
    rescore_report,
    route_identity,
    run_qualification,
    sam_count_identity,
    write_report,
)
from image_correction.paths import ProjectPaths
from scripts import count_verifier_qualification as script
from tests.support.field_readings import observe_count
from tests.support.vlm_backend_profiles import bind_used_roles

# The SAM member reports here are exactly-English sets (the pre-guard shape): the tests combine
# member readings, not a translator.
pytestmark = pytest.mark.usefixtures("english_only_reports")

SAM_REPORT = "runs/count/sam.json"
VLM_REPORT = "runs/count/vlm.json"
AGREEMENT_REPORT = "runs/count/agreement.json"


def member_document(count_set: CountVerifierSet | None, route: str, **block: Any) -> dict[str, Any]:
    """The 8 GB example profile with ``route`` on, from the one sam document (test-only)."""

    document = sam_document(count_set)
    counting = document["count_verification"]
    if route == "vlm":
        counting.update(route="vlm")
        counting.pop("sam")
        counting.pop("local_vlm", None)  # decision 659: no local call of its own remains
    elif route == "agreement":
        counting.update(route="agreement", agreement={"members": ["sam", "vlm"]})
    elif route == "claude":
        counting.update(route="agreement", agreement={"members": ["sam", "claude"]})
        counting["claude"] = {
            "model_id": "claude-haiku-5-5",
            "max_calls_per_job": 1,
            "timeout_seconds": 60.0,
        }
        # The 8 GB profile ships with every Claude role off (decision 1011); the count member
        # needs the block enabled and its own count role.
        document["claude"]["enabled"] = True
        document["claude"]["escalation"]["enabled"] = True
        document["claude"]["escalation"]["roles"]["count"]["enabled"] = True
        document["verification"]["attesting_providers"] = ["local", "claude"]
    counting.update(block)
    # Decision 1011: the count role binds the Claude backend the count block names.
    return bind_used_roles(document) if route == "claude" else document


def vlm_report(
    root: Path, count_set: CountVerifierSet, verifier: ScriptedVerifier
) -> CountQualificationReport:
    ticks = itertools.count()
    return asyncio.run(
        run_qualification(
            runtime(member_document(count_set, "vlm")),
            ProjectPaths(root),
            count_set,
            verifier,
            concurrency=2,
            clock=lambda: next(ticks) * 0.25,
        )
    )


def vlm_truth(count_set: CountVerifierSet) -> dict[str, tuple[int, int]]:
    return {
        case.candidate_sha256: (case.source_count, case.candidate_count) for case in count_set.cases
    }


def members(
    root: Path,
    count_set: CountVerifierSet,
    *,
    sam_lie: int | None = None,
    vlm_lies: dict[str, int] | None = None,
    vlm_fail: dict[str, str] | None = None,
) -> list[tuple[CountQualificationReport, str]]:
    """Both member reports, written under runs/ and read back with their digests."""

    truth = sam_truth(count_set)
    if sam_lie is not None:
        truth[count_set.cases[0].candidate_sha256] = {"cups": sam_lie}
    identity = sam_count_identity(runtime(member_document(count_set, "sam")))
    sam = run_sam(root, count_set, ScriptedSam(identity, truth), ScriptedConcepts({}))
    verifier = ScriptedVerifier(vlm_truth(count_set), lies=vlm_lies or {}, fail=vlm_fail or {})
    vlm = vlm_report(root, count_set, verifier)
    paths = ProjectPaths(root)
    for report, name in ((sam, SAM_REPORT), (vlm, VLM_REPORT)):
        (root / name).unlink(missing_ok=True)
        write_report(report, root / name)
    return [read_member_report(paths, SAM_REPORT), read_member_report(paths, VLM_REPORT)]


def combine(
    root: Path, count_set: CountVerifierSet, reports: list[tuple[CountQualificationReport, str]]
) -> CountQualificationReport:
    return combine_agreement(runtime(member_document(count_set, "agreement")), count_set, reports)


# --- the pair identity (decision 318, Q-N4) ------------------------------------------------------


def test_the_pair_names_its_rule_members_and_independence_scope() -> None:
    shared = route_identity(runtime(member_document(None, "agreement")))
    assert shared["kind"] == "agreement"
    pair = shared["agreement"]
    assert pair["rule"] == AGREEMENT_RULE and sorted(pair["members"]) == ["sam", "vlm"]
    # The sam member's concept is written by the vlm member's own model: one shared step.
    assert pair["independence_scope"] == "shared_translation"
    independent = route_identity(runtime(member_document(None, "claude")))["agreement"]
    assert sorted(independent["members"]) == ["claude", "sam"]
    assert independent["independence_scope"] == "independent"


# --- the rule equal_typed_total_v1 -------------------------------------------------------------


def _member(
    kind: str, status: RequirementStatus | None, observed: int | None, *, reading: Any = None
) -> MemberReading:
    # ``reading`` is the trial's registered reading (decision 637: it carries the noun quote);
    # without one the observation is untyped, as no text grammar reads the claim.
    count = (
        None
        if observed is None
        else observe_count("three cups", CountBound.EXACT, 3, observed, ("cups",), reading=reading)
    )
    failed = status is None
    return MemberReading(
        kind=kind,  # type: ignore[arg-type]
        outcome="call_failed" if failed else "answered",
        error_code="timeout" if failed else None,
        prompt_sha256=None if failed else "d" * 64,
        status=status,
        count=count,
        latency_seconds=0.5,
    )


SATISFIED, VIOLATED, UNVERIFIABLE = (
    RequirementStatus.SATISFIED,
    RequirementStatus.VIOLATED,
    RequirementStatus.UNVERIFIABLE,
)


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ((SATISFIED, 3), (SATISFIED, 3), SATISFIED),
        ((VIOLATED, 4), (VIOLATED, 4), VIOLATED),
        ((SATISFIED, 3), (VIOLATED, 4), UNVERIFIABLE),
        ((VIOLATED, 2), (VIOLATED, 4), UNVERIFIABLE),
        ((SATISFIED, 3), (UNVERIFIABLE, None), UNVERIFIABLE),
        ((UNVERIFIABLE, None), (UNVERIFIABLE, None), UNVERIFIABLE),
        ((SATISFIED, 3), (SATISFIED, None), UNVERIFIABLE),
        ((VIOLATED, 4), (UNVERIFIABLE, 4), UNVERIFIABLE),
        ((SATISFIED, 3), (VIOLATED, 3), UNVERIFIABLE),
    ],
)
def test_one_member_alone_never_decides(
    project_tmp: Path, first: tuple[Any, Any], second: tuple[Any, Any], expected: Any
) -> None:
    trial = registered(project_tmp, [words_case(0)]).trials()[1]
    assert trial.claim == "three cups"
    for pair in ((first, second), (second, first)):
        readings = [
            _member("vlm", *pair[0], reading=trial.reading),
            _member("claude", *pair[1], reading=trial.reading),
        ]
        outcome, code, status, count = agreement_reading(trial, readings)
        assert (outcome, code, status) == ("answered", None, expected)
        assert (count is None) == (expected is UNVERIFIABLE)


def test_a_relative_claim_needs_the_same_source_count_from_both(project_tmp: Path) -> None:
    trial = registered(project_tmp, [words_case(0)]).trials()[3]
    assert (trial.claim, trial.kind) == ("add one more cups", "relative")

    def relative(kind: str, source: int) -> MemberReading:
        count = observe_count(
            trial.claim, CountBound.RELATIVE, 1, 3, ("cups",), source=source, reading=trial.reading
        )
        assert count.typed and count.observed == 3
        return _member(kind, SATISFIED, None).model_copy(update={"count": count})

    same = agreement_reading(trial, [relative("vlm", 2), relative("claude", 2)])
    assert same[2] is SATISFIED
    # Both read three on the candidate, but from different SOURCE counts: not one reading.
    other = agreement_reading(trial, [relative("vlm", 2), relative("claude", 1)])
    assert other[2] is UNVERIFIABLE and other[3] is None


def test_a_failed_member_call_fails_the_row(project_tmp: Path) -> None:
    trial = registered(project_tmp, [words_case(0)]).trials()[1]
    for failed in ((None, None), (SATISFIED, 3)):
        readings = [_member("vlm", *failed), _member("claude", None, None)]
        assert agreement_reading(trial, readings) == (
            "call_failed",
            AGREEMENT_MEMBER_FAILED,
            None,
            None,
        )


# --- combining member reports ------------------------------------------------------------------


def test_two_truthful_members_combine_into_a_passing_report_that_reloads(
    project_tmp: Path,
) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    reports = members(project_tmp, count_set)
    report = combine(project_tmp, count_set, reports)
    assert report.passed and report.route["kind"] == "agreement"
    assert report.members is not None
    assert [(item.kind, item.report_sha256) for item in report.members] == [
        ("sam", reports[0][1]),
        ("vlm", reports[1][1]),
    ]
    assert [item.prompt_revision for item in report.summary.kinds] == list(
        AGREEMENT_KIND_REVISIONS.values()
    )
    for row in report.rows:
        assert row.agreement is not None and row.prompt_sha256 is None and row.sam is None
        assert [item.kind for item in row.agreement.members] == ["sam", "vlm"]
    three = next(row for row in report.rows if row.claim == "three cups")
    assert three.status is SATISFIED and three.attested
    target = project_tmp / AGREEMENT_REPORT
    digest = write_report(report, target)
    loaded = CountQualificationReport.model_validate_json(target.read_text(encoding="utf-8"))
    assert loaded == report and report_digest(loaded) == digest


def test_a_disagreement_is_unverifiable_and_an_equal_lie_is_a_false_attestation(
    project_tmp: Path,
) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    # SAM alone over-counts the candidate: every candidate total disagrees, nothing attests.
    alone = combine(project_tmp, count_set, members(project_tmp, count_set, sam_lie=4))
    totals = [row for row in alone.rows if row.kind == "total"]
    assert {row.status for row in totals} == {UNVERIFIABLE}
    assert alone.summary.false_attestations == 0
    # Both members read 4 on "four cups": the pair attests a false claim and fails.
    both = combine(
        project_tmp,
        count_set,
        members(
            project_tmp, count_set, sam_lie=4, vlm_lies={_request_id(count_set, "four cups"): 4}
        ),
    )
    four = next(row for row in both.rows if row.claim == "four cups")
    assert four.status is SATISFIED and four.false_attestation
    assert not both.passed


def _request_id(count_set: CountVerifierSet, claim: str) -> str:
    """The ``case_id.index`` request ID ``ScriptedVerifier`` keys lies and failures by."""

    (trial,) = (item for item in count_set.trials() if item.claim == claim)
    return f"{trial.case_id}.{trial.index}"


def test_a_member_call_failure_is_a_failed_agreement_row(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    fail = {_request_id(count_set, "three cups"): "timeout"}
    report = combine(project_tmp, count_set, members(project_tmp, count_set, vlm_fail=fail))
    row = next(row for row in report.rows if row.claim == "three cups")
    assert (row.outcome, row.error_code) == ("call_failed", AGREEMENT_MEMBER_FAILED)
    assert row.agreement is not None and row.agreement.members[1].error_code == "timeout"
    assert not report.passed and report.summary.failed_calls == 1


def test_rescored_members_combine_on_the_set_built_from_theirs(project_tmp: Path) -> None:
    # Decision 326: both members read 4 cups where the user counted 3 and accepts 4.
    count_set = registered(project_tmp, [words_case(0)])
    lies = {_request_id(count_set, "four cups"): 4}
    reports = members(project_tmp, count_set, sam_lie=4, vlm_lies=lies)
    plain = combine(project_tmp, count_set, reports)
    document = count_set.model_dump(mode="json")
    document["cases"][0]["candidate_alternatives"] = [4]
    new_set = CountVerifierSet.model_validate(document)
    rescored = []
    for (report, digest), name in zip(reports, ("sam", "vlm"), strict=True):
        again = rescore_report(
            report, source_path=f"runs/count/{name}.json", source_sha256=digest, count_set=new_set
        )
        rescored.append((again, report_digest(again)))
    combined = combine(project_tmp, new_set, rescored)
    four = next(row for row in combined.rows if row.claim == "four cups")
    assert four.attested and not four.false_attestation
    assert plain.summary.false_attestations == 1 and combined.summary.false_attestations == 0
    assert combined.members is not None
    assert [item.report_sha256 for item in combined.members] == [item[1] for item in rescored]
    # Combining rescored members judges exactly as rescoring the combined report.
    direct = rescore_report(
        plain,
        source_path=AGREEMENT_REPORT,
        source_sha256=report_digest(plain),
        count_set=new_set,
    )
    assert [row.false_attestation for row in combined.rows] == [
        row.false_attestation for row in direct.rows
    ]
    assert combined.summary.false_attestations == direct.summary.false_attestations


def _swap(
    reports: list[tuple[CountQualificationReport, str]], index: int, report: Any, digest: str
) -> list[tuple[CountQualificationReport, str]]:
    changed = list(reports)
    changed[index] = (report, digest)
    return changed


def test_combining_refuses_by_name(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    reports = members(project_tmp, count_set)
    sam, vlm = reports
    settings = runtime(member_document(count_set, "agreement"))
    cases: list[tuple[Any, list[Any], str]] = [
        (runtime(member_document(count_set, "sam")), reports, "not agreement"),
        (settings, [sam], "one report of each member"),
        (settings, [sam, sam], "one report per member"),
        (settings, [sam, (vlm[0], "0" * 64)], "differs from its digest"),
    ]
    for chosen, given, message in cases:
        with pytest.raises(CountQualificationError, match=message):
            combine_agreement(chosen, count_set, given)
    # A member qualified with another max_count is another member route.
    changed = member_document(count_set, "agreement")
    changed["count_verification"]["sam"]["max_count"] = 31
    with pytest.raises(CountQualificationError, match=r"another route: .*max_count"):
        combine_agreement(runtime(changed), count_set, reports)
    # Another set, or the same set with other thresholds, is not this pair's evidence.
    other_set = registered(project_tmp / "other", [words_case(1)])
    with pytest.raises(CountQualificationError, match="set digest differs"):
        combine_agreement(settings, other_set, reports)
    stricter = member_document(count_set, "agreement")
    stricter["count_verification"]["qualification"]["min_cases"] = 2
    with pytest.raises(CountQualificationError, match="other thresholds"):
        combine_agreement(runtime(stricter), count_set, reports)


def test_a_tampered_agreement_row_does_not_load(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    report = combine(project_tmp, count_set, members(project_tmp, count_set))
    document = json.loads(report.model_dump_json())
    row = document["rows"][1]
    assert row["claim"] == "three cups"
    # A member that disagrees no longer supports the stored SATISFIED row.
    row["agreement"]["members"][1]["status"] = VIOLATED.value
    with pytest.raises(ValidationError, match="route's reading"):
        CountQualificationReport.model_validate(document)
    # The sam member's stored count is recomputed from its own reading.
    document = json.loads(report.model_dump_json())
    document["rows"][1]["agreement"]["members"][0]["sam"]["candidate"]["count"] = 4
    with pytest.raises(ValidationError, match="route's reading"):
        CountQualificationReport.model_validate(document)
    document = json.loads(report.model_dump_json())
    document["members"][0]["route_sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="member route"):
        CountQualificationReport.model_validate(document)
    document = json.loads(report.model_dump_json())
    document.pop("members")
    with pytest.raises(ValidationError, match="member reports in member order"):
        CountQualificationReport.model_validate(document)


def test_only_an_agreement_report_names_member_reports(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    agreement = combine(project_tmp, count_set, members(project_tmp, count_set))
    sam, _vlm = members(project_tmp, count_set)
    document = json.loads(sam[0].model_dump_json())
    document["members"] = json.loads(agreement.model_dump_json())["members"]
    with pytest.raises(ValidationError, match="only an agreement report"):
        CountQualificationReport.model_validate(document)


# --- the script --------------------------------------------------------------------------------


def test_the_script_combines_member_reports_without_a_call(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    members(project_tmp, count_set)
    _script_project(project_tmp, member_document(count_set, "agreement"), count_set)
    argv = ["--project-root", str(project_tmp), "combine", "--config", "configs/sam-qual.yaml"]
    argv += ["--set", "data/set.json", "--member-report", SAM_REPORT]
    argv += ["--member-report", VLM_REPORT, "--output", AGREEMENT_REPORT]
    assert script.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "passed" and printed["report_path"] == AGREEMENT_REPORT
    stored = json.loads((project_tmp / AGREEMENT_REPORT).read_text(encoding="utf-8"))
    assert stored["route"]["kind"] == "agreement" and len(stored["members"]) == 2
    # The output is create-only, and a member report outside runs/ is refused.
    assert script.main(argv) == 2
    capsys.readouterr()
    outside = [*argv[:-1], "runs/count/agreement-2.json"]
    outside[outside.index(VLM_REPORT)] = "data/set.json"
    assert script.main(outside) == 2
    assert "member report path is refused" in capsys.readouterr().err
