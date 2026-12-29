"""R3-COUNT-VERIFIER-QUAL (R-073, R-253, R-110; decisions 304, 305, 308): the count-verifier
qualification set, runner, hash-bound report and the ``count_verified`` gate.

Fail-closed allowlist invariant under test: ``count_verified`` attests a count only with a
loaded, digest-bound, passing report of the configured route on the registered set, and only
for a reading of a qualified kind at its prompt revision within the qualified maximum.
CPU only: every verifier here is a labelled double (``ScriptedVerifier``); no model, GPU,
provider or network call runs, so nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import itertools
import json
import math
import re
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from count_qualification_doubles import (
    ENGLISH_SIGNATURES,
    ROUTE_NONE,
    ScriptedVerifier,
    bound_settings,
    cups_case,
    label,
    qualified_route,
    suite_route,
    with_block,
    write_case_images,
)
from hypothesis import assume, example, given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_automatic_config import ROOT
from test_automatic_mode import disposition
from test_candidate_coordinator import settings as coordinator_settings
from test_count_attestation import assert_g17, counted_result
from test_count_attestation import run as attestation_run

import image_correction.count_qualification as qualification_module
from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    candidate_settings_from_runtime,
)
from image_correction.config import (
    ConfigurationError,
    CountRouteKind,
    CountVerifierQualificationSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.count_observation import (
    CountBound,
    CountDirection,
    CountObservation,
    observe_count,
)
from image_correction.count_qualification import (
    KIND_REVISIONS,
    SET_SCHEMA,
    SET_SCHEMA_LABELLED,
    UNREGISTERED_SHA256,
    AcceptedMatch,
    AgreementReading,
    CountKind,
    CountQualificationError,
    CountQualificationReport,
    CountReading,
    CountVerifierSet,
    MemberReading,
    QualifiedCountRoute,
    QualifiedKind,
    SamCountReading,
    SamTrialReading,
    Thresholds,
    Trial,
    TrialRow,
    load_report,
    load_set,
    report_bytes_bound,
    report_digest,
    route_differences,
    route_identity,
    row_flags,
    run_qualification,
    set_digest,
    summarise,
    verified_route,
    write_report,
)
from image_correction.immutables import deep_thaw
from image_correction.paths import ProjectPaths
from image_correction.preservation_calibration import clopper_pearson_upper
from image_correction.verification_contracts import (
    OpenAIEditCountEvidence,
    VerificationEvidenceSource,
    VerificationProvenance,
)
from image_correction.vlm_selection import identity_digest
from scripts import count_verifier_qualification as script
from tests.support.tracked_configs import copy_tracked_tree, tracked_configs
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

EXAMPLE_SET = "configs/evaluation/count-verifier-set.example.json"
REPORT = "runs/count/report.json"
# Test-only thresholds of the tiny sets here (the profiles use decision 308b: 60 and 1).
LENIENT = {
    "min_cases": 1,
    "max_false_attestations": 0,
    "min_attested_positive_rate": 0.1,
    "confidence": 0.95,
    "report_path": None,
}


def dev() -> RuntimeSettings:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings


def registered(
    root: Path, documents: list[dict[str, Any]]
) -> tuple[CountVerifierSet, dict[str, tuple[int, int]]]:
    truth = write_case_images(root, documents)
    count_set = CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "test-set", "cases": documents}
    )
    return count_set, truth


def pinned(count_set: CountVerifierSet, **thresholds: Any) -> RuntimeSettings:
    block = {"set_sha256": set_digest(count_set), "report_path": None, **(LENIENT | thresholds)}
    return with_block(dev(), qualification=block)


def qualify(
    root: Path,
    settings: RuntimeSettings,
    count_set: CountVerifierSet,
    verifier: Any,
    *,
    concurrency: int = 2,
    step: float = 0.25,
) -> CountQualificationReport:
    # Test-only monotonic clock: each call reads it twice, so a serial run times ``step``.
    ticks = itertools.count()
    return asyncio.run(
        run_qualification(
            settings,
            ProjectPaths(root),
            count_set,
            verifier,
            concurrency=concurrency,
            clock=lambda: next(ticks) * step,
        )
    )


def bind(
    settings: RuntimeSettings, root: Path, report: CountQualificationReport
) -> RuntimeSettings:
    """Write ``report`` under runs/ and bind it with ``use: attest`` (test-only)."""

    target = root / REPORT
    target.unlink(missing_ok=True)
    digest = write_report(report, target)
    block = settings.count_verification.qualification  # type: ignore[union-attr]
    assert block is not None
    return with_block(
        settings,
        use="attest",
        qualification=block.model_dump(mode="python")
        | {"report_path": REPORT, "report_sha256": digest},
    )


def example_document() -> dict[str, Any]:
    document: dict[str, Any] = json.loads((ROOT / EXAMPLE_SET).read_text(encoding="utf-8"))
    return document


def registered_example() -> dict[str, Any]:
    # Test-only distinct digests standing for the user's registered images.
    document = example_document()
    for index, case in enumerate(document["cases"]):
        case["source_sha256"] = f"{2 * index + 1:064x}"
        case["candidate_sha256"] = f"{2 * index + 2:064x}"
    return document


# --- the labelled set (pre-mortem classes 1, 4, 5, 6, 11) ---------------------------------------


def test_the_example_set_is_refused_until_the_user_registers_its_digests() -> None:
    with pytest.raises(CountQualificationError, match=r"source_sha256 is not registered"):
        load_set(ProjectPaths(ROOT), EXAMPLE_SET)


def test_the_registered_example_carries_every_claim_label_as_registered() -> None:
    trials = CountVerifierSet.model_validate(registered_example()).trials()
    assert {(t.case_id, t.claim): (t.kind, t.expected_total, t.positive) for t in trials} == {
        ("en-cups-001", "2 cups"): ("total", 2, False),
        ("en-cups-001", "3 cups"): ("total", 3, True),
        ("en-cups-001", "4 cups"): ("total", 4, False),
        ("en-cups-001", "add one more to the cups"): ("relative", 3, True),
        ("en-cups-001", "add two more cups"): ("relative", 4, False),
        ("de-tassen-001", "2 Tassen"): ("total", 2, False),
        ("de-tassen-001", "3 Tassen"): ("total", 3, True),
        ("de-tassen-001", "4 Tassen"): ("total", 4, False),
        # A true count of 0 is a valid label; only N+1 is a valid probe of it.
        ("vi-coc-001", "loại bỏ 2 cốc"): ("relative", 1, False),
        ("es-tazas-001", "añade 1 tazas más"): ("relative", 3, False),
        ("es-tazas-001", "añade 2 tazas más"): ("relative", 4, True),
        ("es-tazas-001", "añade 3 tazas más"): ("relative", 5, False),
    }


@pytest.mark.parametrize(
    ("claim", "message"),
    [
        # A claim that does not quote the case's entity is not a claim about it.
        (label("3 plates", "total", 3, "plates"), "does not quote the entity"),
        # A relative claim never names the SOURCE total itself.
        (label("add 0 more cups", "relative", 2, "cups"), "other than it"),
        # A plain text among labels is a mixed case.
        ("3 cups more", "all texts or all labelled"),
    ],
)
def test_a_claim_without_a_registered_label_refuses_the_set(claim: Any, message: str) -> None:
    document = registered_example()
    document["cases"][0]["claims"].append(claim)
    with pytest.raises(ValidationError, match=message):
        CountVerifierSet.model_validate(document)


def test_a_plain_text_set_is_refused_because_no_grammar_reads_its_claims() -> None:
    # Decisions 576, 577: a /1 set's plain texts were labelled by a per-language grammar that is
    # gone; the user registers each claim's kind and total as a /3 label instead.
    document = registered_example()
    document["schema_version"] = SET_SCHEMA
    for case in document["cases"]:
        case["claims"] = [item["text"] for item in case["claims"]]
    with pytest.raises(ValidationError, match="plain text"):
        CountVerifierSet.model_validate(document)


@pytest.mark.parametrize(
    ("claims", "missing"),
    [
        (
            [
                label("2 cups", "total", 2, "cups"),
                label("3 cups", "total", 3, "cups"),
                label("add one more to the cups", "relative", 3, "cups"),
                label("add two more cups", "relative", 4, "cups"),
            ],
            "total claims miss",
        ),
        (
            [
                *(label(f"{n} cups", "total", n, "cups") for n in (2, 3, 4)),
                label("add one more to the cups", "relative", 3, "cups"),
            ],
            "relative claims miss",
        ),
    ],
)
def test_every_kind_a_case_uses_probes_n_minus_one_n_and_n_plus_one(
    claims: list[Any], missing: str
) -> None:
    document = registered_example()
    document["cases"][0]["claims"] = claims
    with pytest.raises(ValidationError, match=missing):
        CountVerifierSet.model_validate(document)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"source_sha256": UNREGISTERED_SHA256}, "not registered"),
        ({"candidate_sha256": UNREGISTERED_SHA256}, "not registered"),
        ({"candidate_sha256": f"{1:064x}"}, "distinct SOURCE and CANDIDATE"),
        ({"candidate_image": "data/count-verifier/sources/en-cups-001.png"}, "distinct"),
        ({"language": "not a tag"}, "well-formed language tag"),
        ({"language": ""}, "well-formed language tag"),
        ({"entity": " cups"}, "surrounding whitespace"),
        ({"claims": ["2 cups", "2 cups"]}, "unique"),
        ({"candidate_count": 1000}, "less than or equal"),
        ({"source_count": -1}, "greater than or equal"),
        ({"case_id": "Case 1"}, "pattern"),
        ({"extra": 1}, "Extra inputs"),
    ],
)
def test_a_malformed_case_refuses_the_set(change: dict[str, Any], message: str) -> None:
    document = registered_example()
    document["cases"][0] |= change
    with pytest.raises(ValidationError, match=message):
        CountVerifierSet.model_validate(document)


def test_a_set_refuses_duplicate_ids_and_an_image_with_two_digests() -> None:
    document = registered_example()
    document["cases"][1]["case_id"] = "en-cups-001"
    with pytest.raises(ValidationError, match="case ids must be unique"):
        CountVerifierSet.model_validate(document)
    document = registered_example()
    document["cases"][1]["source_image"] = document["cases"][0]["source_image"]
    with pytest.raises(ValidationError, match="registered with two digests"):
        CountVerifierSet.model_validate(document)


@pytest.mark.parametrize(
    "path",
    [
        "data\\count-verifier\\a.png",
        "C:/data/a.png",
        "/data/a.png",
        "//server/share/data/a.png",
        "\\\\?\\C:\\data\\a.png",
        "data/../configs/a.png",
        "data/./a.png",
        "data//a.png",
        "data/.hidden.png",
        "models/a.png",
        "data",
    ],
)
def test_image_paths_are_posix_project_relative_on_windows_and_linux(path: str) -> None:
    document = registered_example()
    document["cases"][0]["source_image"] = path
    with pytest.raises(ValidationError, match="pattern"):
        CountVerifierSet.model_validate(document)


def test_two_spellings_one_case_insensitive_file_system_reads_alike_refuse_the_set() -> None:
    document = registered_example()
    document["cases"][1]["source_image"] = "data/count-verifier/sources/EN-cups-001.png"
    with pytest.raises(ValidationError, match="collide"):
        CountVerifierSet.model_validate(document)


@given(
    order=st.permutations(sorted(registered_example()["cases"][0])),
    indent=st.sampled_from([None, 0, 2, "\t"]),
    ascii_only=st.booleans(),
    crlf=st.booleans(),
)
def test_the_set_digest_is_canonical_across_key_order_whitespace_and_line_endings(
    order: list[str], indent: Any, ascii_only: bool, crlf: bool
) -> None:
    document = registered_example()
    baseline = set_digest(CountVerifierSet.model_validate(document))
    document["cases"] = [{key: case[key] for key in order} for case in document["cases"]]
    text = json.dumps(document, indent=indent, ensure_ascii=ascii_only)
    if crlf:
        text = text.replace("\n", "\r\n")
    assert set_digest(CountVerifierSet.model_validate(json.loads(text))) == baseline


@pytest.mark.parametrize(
    ("content", "path", "message"),
    [
        ('{"schema_version": "count-verifier-set/1", "schema_version": "x"}', None, "strict"),
        ('{"schema_version": NaN}', None, "strict"),
        (b"\xff\xfe{}", None, "strict"),
        ("{}", "models/set.json", "refused"),
        ("{}", "../set.json", "refused"),
        (None, "data/absent.json", "refused"),
        ("[]", None, "invalid"),
    ],
)
def test_load_set_refuses_by_name(
    project_tmp: Path, content: str | bytes | None, path: str | None, message: str
) -> None:
    relative = path or "data/set.json"
    target = project_tmp / relative
    if content is not None and ".." not in relative:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode())
    with pytest.raises(CountQualificationError, match=message):
        load_set(ProjectPaths(project_tmp), relative)


# --- the run, its measures and the decision-308b pass rule (classes 5, 7, 12, 13) ---------------


def test_a_truthful_verifier_passes_and_the_report_records_every_measure(
    project_tmp: Path,
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(index) for index in range(3)])
    verifier = ScriptedVerifier(truth)
    settings = pinned(count_set, min_cases=3)
    report = qualify(project_tmp, settings, count_set, verifier, concurrency=1)
    summary = report.summary
    assert report.passed and summary.passed
    assert (summary.images, summary.trials, summary.negatives) == (3, 15, 9)
    assert (summary.false_attestations, summary.failed_calls) == (0, 0)
    assert math.isclose(summary.false_attestation_upper_bound, clopper_pearson_upper(0, 9, 0.95))
    total, relative = summary.kinds
    assert (total.kind, total.prompt_revision) == ("total", KIND_REVISIONS["total"])
    assert (relative.kind, relative.prompt_revision) == ("relative", KIND_REVISIONS["relative"])
    assert (total.cases, total.trials, total.positives, total.negatives) == (3, 9, 3, 6)
    assert (relative.cases, relative.trials, relative.positives, relative.negatives) == (3, 6, 3, 3)
    assert (total.attested_positives, total.exact, total.exact_accuracy) == (3, 9, 1.0)
    assert (total.max_count, relative.max_count) == (3, 3)
    assert total.languages[0].model_dump() == {"language": "en", "trials": 9}
    assert total.latency_p50_seconds == total.latency_p95_seconds == 0.25
    # No exclusions: one row per registered claim, in the set's order.
    assert [(row.case_id, row.claim) for row in report.rows] == [
        (trial.case_id, trial.claim) for trial in count_set.trials()
    ]
    assert len(verifier.calls) == 15
    assert deep_thaw(report.route) == route_identity(settings)
    assert report.route_sha256 == identity_digest(route_identity(settings))


@pytest.mark.parametrize(
    ("lies", "maximum", "passed"),
    [(0, 1, True), (1, 1, True), (2, 1, False), (1, 0, False), (2, 2, True), (3, 2, False)],
)
def test_the_gate_is_an_absolute_run_wide_false_attestation_count(
    project_tmp: Path, lies: int, maximum: int, passed: bool
) -> None:
    # Decision 308b: at most ``max_false_attestations`` over every probe of the run (no rate,
    # no rounding); 2 is the non-default override.
    count_set, truth = registered(project_tmp, [cups_case(index) for index in range(3)])
    # Index 0 is the N-1 total probe ("2 cups" when N is 3); reading 2 there attests falsely.
    verifier = ScriptedVerifier(truth, lies={f"case-{i:03d}.0": 2 for i in range(lies)})
    settings = pinned(count_set, max_false_attestations=maximum)
    report = qualify(project_tmp, settings, count_set, verifier)
    summary = report.summary
    assert summary.false_attestations == lies
    assert [row.case_id for row in report.rows if row.false_attestation] == [
        f"case-{i:03d}" for i in range(lies)
    ]
    assert (summary.passed, report.passed) == (passed, passed)
    assert math.isclose(
        summary.false_attestation_upper_bound,
        clopper_pearson_upper(lies, summary.negatives, 0.95),
    )


def test_a_reading_of_another_count_on_a_true_claim_is_inexact_but_never_a_false_pass(
    project_tmp: Path,
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    # Reads 4 on the "3 cups" (true) claim: not attested, not exact, not false.
    verifier = ScriptedVerifier(truth, lies={"case-000.1": 4})
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    row = report.rows[1]
    assert (row.claim, row.attested, row.exact, row.false_attestation) == (
        "3 cups",
        False,
        False,
        False,
    )
    assert report.passed


@pytest.mark.parametrize(("minimum", "passed"), [(3, True), (4, False)])
def test_min_cases_counts_distinct_images_run_wide_at_the_threshold(
    project_tmp: Path, minimum: int, passed: bool
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(index) for index in range(3)])
    report = qualify(
        project_tmp, pinned(count_set, min_cases=minimum), count_set, ScriptedVerifier(truth)
    )
    assert (report.summary.images, report.passed, report.summary.passed) == (3, passed, passed)


def test_a_kind_with_fewer_images_than_min_cases_still_passes_a_run_that_meets_it(
    project_tmp: Path,
) -> None:
    # Decision 309 (PM ruling 1): min_cases and the false-attestation cap are run-wide over
    # all tested totals; the per-kind cases are reported, never a per-kind gate.
    documents = [cups_case(index) for index in range(3)]
    documents[2]["claims"] = documents[2]["claims"][:3]
    count_set, truth = registered(project_tmp, documents)
    settings = pinned(count_set, min_cases=3)
    report = qualify(project_tmp, settings, count_set, ScriptedVerifier(truth))
    total, relative = report.summary.kinds
    assert (total.cases, relative.cases, report.summary.images) == (3, 2, 3)
    assert report.passed and report.summary.passed
    # Both kinds are qualified at use, with their own reported maxima.
    bound = bind(settings, project_tmp, report)
    kinds = verified_route(bound, ProjectPaths(project_tmp)).kinds
    assert [(item.kind, item.max_count) for item in kinds] == [("total", 3), ("relative", 3)]


@pytest.mark.parametrize("share", ["candidate", "candidate_other_path", "candidate_other_source"])
def test_one_candidate_image_belongs_to_one_case(project_tmp: Path, share: str) -> None:
    # Decision 309: images are distinct CANDIDATE digests, whatever the path or the SOURCE,
    # so repeating one image can never meet min_cases; its claims go in one case.
    documents = [cups_case(0), cups_case(1)]
    write_case_images(project_tmp, documents)
    second = documents[1]
    second["candidate_sha256"] = documents[0]["candidate_sha256"]
    if share == "candidate":
        second["candidate_image"] = documents[0]["candidate_image"]
    elif share == "candidate_other_source":
        second["candidate_image"] = documents[0]["candidate_image"]
        second["source_image"] = "data/count-set/other/source.png"
        second["source_sha256"] = f"{7:064x}"
    with pytest.raises(ValidationError, match="register one CANDIDATE image"):
        CountVerifierSet.model_validate(
            {"schema_version": SET_SCHEMA_LABELLED, "set_id": "dup", "cases": documents}
        )


def test_a_source_image_may_serve_several_cases(project_tmp: Path) -> None:
    # One SOURCE with several distinct CANDIDATE images is several images.
    documents = [cups_case(0), cups_case(1)]
    write_case_images(project_tmp, documents)
    documents[1]["source_image"] = documents[0]["source_image"]
    documents[1]["source_sha256"] = documents[0]["source_sha256"]
    count_set = CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "shared-source", "cases": documents}
    )
    assert len({trial.candidate_sha256 for trial in count_set.trials()}) == 2


@pytest.mark.parametrize(
    ("lie", "kind", "claim"),
    [
        ("case-000.0", "total", "2 cups"),
        ("case-000.2", "total", "4 cups"),
        ("case-000.4", "relative", "add 2 more cups"),
    ],
)
def test_an_under_or_over_claim_lie_of_either_kind_is_a_false_attestation(
    project_tmp: Path, lie: str, kind: str, claim: str
) -> None:
    # True count 3: reading the claim's own total on an N-1, N+1 or relative N+1 probe.
    count_set, truth = registered(project_tmp, [cups_case(0)])
    index = int(lie.rsplit(".", 1)[1])
    expected = count_set.trials()[index].expected_total
    verifier = ScriptedVerifier(truth, lies={lie: expected})
    report = qualify(project_tmp, pinned(count_set, max_false_attestations=1), count_set, verifier)
    row = report.rows[index]
    assert (row.kind, row.claim, row.attested, row.false_attestation) == (kind, claim, True, True)
    assert report.summary.false_attestations == 1
    assert {item.kind: item.false_attestations for item in report.summary.kinds}[kind] == 1
    assert report.passed


def test_a_failed_call_is_a_recorded_row_that_fails_the_run(project_tmp: Path) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(truth, fail={"case-000.1": "verifier_timeout"})
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    row = report.rows[1]
    assert (row.outcome, row.error_code, row.status, row.count) == (
        "call_failed",
        "verifier_timeout",
        None,
        None,
    )
    assert (report.summary.trials, report.summary.failed_calls, report.passed) == (5, 1, False)


def test_an_unverifiable_reading_never_attests_and_is_counted(project_tmp: Path) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(
        truth, status={f"case-000.{index}": RequirementStatus.UNVERIFIABLE for index in range(5)}
    )
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    assert not any(row.attested for row in report.rows)
    assert all(row.unverifiable for row in report.rows)
    assert sum(kind.unverifiable for kind in report.summary.kinds) == 5


def test_a_run_that_attests_no_positive_probe_never_passes(project_tmp: Path) -> None:
    # The vacuous pass (cntset-20261210): every reading unverifiable, so nothing is attested
    # and nothing is falsely attested; every other gate is met, the attested share is not.
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(
        truth, status={f"case-000.{index}": RequirementStatus.UNVERIFIABLE for index in range(5)}
    )
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    summary = report.summary
    assert sum(kind.attested_positives for kind in summary.kinds) == 0
    assert sum(kind.positives for kind in summary.kinds) == 2
    assert (summary.false_attestations, summary.failed_calls) == (0, 0)
    assert summary.images >= 1 and summary.negatives >= 1
    assert (summary.passed, report.passed) == (False, False)


@pytest.mark.parametrize(
    ("forged", "message"),
    [
        (("report",), "verdict differs"),
        (("summary",), "summary differs"),
        (("report", "summary"), "summary differs"),
    ],
)
def test_a_stored_pass_of_a_report_that_attests_no_positive_probe_is_refused_on_load(
    project_tmp: Path, forged: tuple[str, ...], message: str
) -> None:
    # The accept side of the cntset-20261210 defect: a stored ``passed: true`` (the report, the
    # summary or both) over zero attested positives is recomputed from the rows and refused,
    # whatever the file says; the verdict is never read from the document.
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(
        truth, status={f"case-000.{index}": RequirementStatus.UNVERIFIABLE for index in range(5)}
    )
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    document = report.model_dump(mode="json")
    if "report" in forged:
        document["passed"] = True
    if "summary" in forged:
        document["summary"]["passed"] = True
    path = project_tmp / "runs" / "count" / "forged-pass.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(CountQualificationError, match=message):
        load_report(path, expected_sha256=identity_digest(document))


@pytest.mark.parametrize(
    ("rate", "passed"), [(0.5, True), (0.51, False), (0.1, True), (1.5, False)]
)
def test_the_attested_positive_share_gate_is_run_wide_at_the_threshold(
    project_tmp: Path, rate: float, passed: bool
) -> None:
    # One of the two positive probes (the "3 cups" total) is unverifiable: a share of 0.5.
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(truth, status={"case-000.1": RequirementStatus.UNVERIFIABLE})
    settings = pinned(count_set, min_attested_positive_rate=rate)
    report = qualify(project_tmp, settings, count_set, verifier)
    assert [(kind.attested_positives, kind.positives) for kind in report.summary.kinds] == [
        (0, 1),
        (1, 1),
    ]
    assert (report.summary.passed, report.passed) == (passed, passed)


@pytest.mark.parametrize(
    "provenance",
    [
        {"verifier_model_id": "qwen35-9b"},
        {"verifier_provider_id": "gemini"},
        {"candidate_sha256": "c" * 64},
        {"source_sha256": "c" * 64},
        {"prompt_revision": "OBSERVATION_VERIFY_V09"},
        {"evidence_source": VerificationEvidenceSource.REVIEWED_REPLAY, "replay_reviewed": True},
    ],
)
def test_a_reply_from_another_route_or_images_is_a_failed_row(
    project_tmp: Path, provenance: dict[str, Any]
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(truth, provenance=provenance)
    report = qualify(project_tmp, pinned(count_set), count_set, verifier)
    assert {row.error_code for row in report.rows} == {"provenance_mismatch"}
    assert not report.passed


@dataclass
class Gauge(ScriptedVerifier):
    """Labelled double measuring calls in flight (section 8: no silent serialization).

    Each call waits (bounded) until ``target`` calls are in flight, so the peak is
    deterministic: it reaches ``target`` only if the pool really overlaps that many.
    """

    target: int = 1
    active: int = 0
    peak: int = 0
    reached: asyncio.Event = field(default_factory=asyncio.Event)

    async def verify_live(self, request: Any, *, deadline_monotonic: float | None = None) -> Any:
        self.active += 1
        self.peak = max(self.peak, self.active)
        if self.active >= self.target:
            self.reached.set()
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.reached.wait(), timeout=2.0)
            return await super().verify_live(request, deadline_monotonic=deadline_monotonic)
        finally:
            self.active -= 1


@pytest.mark.parametrize(("concurrency", "peak"), [(1, 1), (2, 2), (64, 5)])
def test_calls_overlap_up_to_the_configured_concurrency(
    project_tmp: Path, concurrency: int, peak: int
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = Gauge(truth, target=peak)
    report = qualify(project_tmp, pinned(count_set), count_set, verifier, concurrency=concurrency)
    assert (verifier.peak, report.concurrency, len(report.rows)) == (peak, concurrency, 5)


@pytest.mark.parametrize("concurrency", [0, True, 2.0])
def test_the_run_refuses_a_concurrency_outside_its_bound(
    project_tmp: Path, concurrency: Any
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    verifier = ScriptedVerifier(truth)
    with pytest.raises(CountQualificationError, match="concurrency"):
        qualify(project_tmp, pinned(count_set), count_set, verifier, concurrency=concurrency)
    assert verifier.calls == []


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("unregistered", "not registered"),
        ("other_set", "differs from set_sha256"),
        ("altered_image", "does not match its registered SHA-256"),
        ("missing_image", "could not be read"),
        ("not_an_image", "not a supported image"),
        ("no_block", "not configured"),
    ],
)
def test_the_run_refuses_before_any_call(project_tmp: Path, damage: str, message: str) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0), cups_case(1)])
    settings = pinned(count_set)
    source = project_tmp / count_set.cases[1].source_image
    if damage == "unregistered":
        settings = with_block(
            dev(), qualification={"set_sha256": UNREGISTERED_SHA256, "report_path": None, **LENIENT}
        )
    elif damage == "other_set":
        settings = pinned(count_set.model_copy(update={"set_id": "other"}))
    elif damage == "altered_image":
        source.write_bytes(source.read_bytes() + b"\x00")
    elif damage == "missing_image":
        source.unlink()
    elif damage == "not_an_image":
        data = b"not an image"
        source.write_bytes(data)
        document = count_set.model_dump(mode="json")
        document["cases"][1]["source_sha256"] = hashlib.sha256(data).hexdigest()
        count_set = CountVerifierSet.model_validate(document)
        settings = pinned(count_set)
    elif damage == "no_block":
        settings = with_block(dev(), **ROUTE_NONE)
    verifier = ScriptedVerifier(truth)
    with pytest.raises(CountQualificationError, match=message):
        qualify(project_tmp, settings, count_set, verifier)
    assert verifier.calls == []


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"provider_id": "claude-api"}, "provider claude-api cannot be qualified"),
        ({"protocol": "full_payload_v06"}, "protocol full_payload_v06 cannot be qualified"),
    ],
)
def test_only_the_qwen_observation_first_route_can_be_qualified(
    update: dict[str, Any], message: str
) -> None:
    settings = dev()
    # Test-only: an unvalidated copy stands for another configured verifier route.
    other = settings.model_copy(
        update={"verification": settings.verification.model_copy(update=update)}
    )
    with pytest.raises(CountQualificationError, match=message):
        route_identity(other)
    with pytest.raises(CountQualificationError, match="vision profile"):
        route_identity(settings.model_copy(update={"vision": None}))


# --- the attestation rule and the pass rule as properties (decision 130) ------------------------


@given(
    kind=st.sampled_from(["total", "relative"]),
    source=st.integers(1, 20),
    true_total=st.integers(0, 22),
    expected=st.integers(1, 22),
    observed=st.one_of(st.none(), st.integers(0, 25)),
    reading_source=st.one_of(st.none(), st.integers(0, 25)),
    status=st.sampled_from(list(RequirementStatus)),
)
def test_a_row_attests_only_a_satisfied_typed_reading_of_its_own_total(
    kind: CountKind,
    source: int,
    true_total: int,
    expected: int,
    observed: int | None,
    reading_source: int | None,
    status: RequirementStatus,
) -> None:
    if kind == "total":
        claim = f"{expected} cups"
    else:
        assume(expected > source)
        claim = f"add {expected - source} more cups"
    trial = Trial("c", 0, "en", "cups", claim, kind, expected, true_total, source, "f" * 64, "cups")
    # The registered label is the checked reading (no word of the claim is read).
    checked = trial.reading
    if kind == "total":
        reading = observe_count(
            claim, CountBound.EXACT, expected, observed, ("cups",), fields=True, reading=checked
        )
    else:
        reading = observe_count(
            claim,
            CountBound.RELATIVE,
            expected - source,
            observed,
            ("cups",),
            source=reading_source,
            fields=True,
            reading=checked,
        )
    attested, false, exact, unverifiable = row_flags(trial, status, reading)
    if attested:
        assert status is RequirementStatus.SATISFIED and observed == expected
        assert kind == "total" or reading_source == source
        assert not unverifiable
    assert false == (attested and expected != true_total)
    assert exact == (observed == true_total and (kind == "total" or reading_source == source))
    assert row_flags(trial, None, reading) == (False, False, False, False)


ROW = st.tuples(
    st.sampled_from(["total", "relative"]),
    st.integers(0, 5),
    st.booleans(),
    st.booleans(),
    st.booleans(),
)


def _row(kind: str, case: int, positive: bool, false: bool, failed: bool) -> TrialRow:
    flagged = false and not positive and not failed
    return TrialRow(
        case_id=f"case-{case}",
        index=0,
        language="en",
        claim="3 cups",
        noun_quote="cups",
        kind=kind,  # type: ignore[arg-type]
        expected_total=3 if positive else 4,
        true_total=3,
        source_total=2,
        # One CANDIDATE image per case (decision 309).
        candidate_sha256=f"{case + 1:064x}",
        outcome="call_failed" if failed else "answered",
        error_code="verifier_timeout" if failed else None,
        prompt_sha256=None if failed else "d" * 64,
        status=None if failed else RequirementStatus.SATISFIED,
        count=None,
        attested=flagged,
        false_attestation=flagged,
        exact=False,
        unverifiable=False,
        latency_seconds=0.0,
    )


def test_summary_images_are_distinct_candidate_digests_not_case_ids() -> None:
    # Defense in depth beside validate_cases: the summary counts digests, not case ids.
    first = _row("total", 0, False, False, False)
    shared = _row("relative", 1, True, False, False).model_copy(
        update={"candidate_sha256": first.candidate_sha256}
    )
    summary = summarise(
        [first, shared],
        Thresholds(
            min_cases=2,
            max_false_attestations=0,
            min_attested_positive_rate=0.1,
            confidence=0.95,
        ),
    )
    assert summary.images == 1
    assert [item.cases for item in summary.kinds] == [1, 1]
    assert not summary.passed


@given(
    rows=st.lists(ROW, min_size=1, max_size=24),
    min_cases=st.integers(1, 7),
    maximum=st.integers(0, 4),
    confidence=st.sampled_from([0.9, 0.95, 0.99]),
    rate=st.sampled_from([0.1, 0.5, 0.8, 1.0]),
    attest_positives=st.booleans(),
)
# The relative kind has 1 image, under min_cases 2, yet the run of 2 images passes.
@example(
    [
        ("total", 0, True, False, False),
        ("total", 1, False, False, False),
        ("relative", 0, False, False, False),
    ],
    2,
    0,
    0.95,
    0.8,
    True,
)
def test_the_pass_rule_is_exactly_decisions_308b_and_309(
    rows: list[tuple[str, int, bool, bool, bool]],
    min_cases: int,
    maximum: int,
    confidence: float,
    rate: float,
    attest_positives: bool,
) -> None:
    built = [_row(*row) for row in rows]
    if attest_positives:
        built = [
            row.model_copy(update={"attested": True}) if row.held_at() is not None else row
            for row in built
        ]
    thresholds = Thresholds(
        min_cases=min_cases,
        max_false_attestations=maximum,
        min_attested_positive_rate=rate,
        confidence=confidence,
    )
    summary = summarise(built, thresholds)
    images = len({row.candidate_sha256 for row in built})
    false = sum(row.false_attestation for row in built)
    negatives = sum(row.expected_total != row.true_total for row in built)
    failed = sum(row.outcome == "call_failed" for row in built)
    positives = [row for row in built if row.held_at() is not None]
    attested = sum(row.attested for row in positives)
    # Run-wide only: no per-kind term may change the verdict. A run that attests nothing
    # never passes (the rate is above zero).
    assert summary.passed == (
        images >= min_cases
        and false <= maximum
        and failed == 0
        and negatives >= 1
        and len(positives) >= 1
        and bool(positives)
        and attested / len(positives) >= rate
    )
    if attested == 0:
        assert not summary.passed
    assert (summary.images, summary.trials, summary.false_attestations) == (
        images,
        len(built),
        false,
    )
    assert (summary.negatives, summary.failed_calls) == (negatives, failed)
    assert math.isclose(
        summary.false_attestation_upper_bound, clopper_pearson_upper(false, negatives, confidence)
    )
    for item in summary.kinds:
        selected = [row for row in built if row.kind == item.kind]
        kind_negatives = sum(row.expected_total != row.true_total for row in selected)
        kind_false = sum(row.false_attestation for row in selected)
        assert (item.cases, item.negatives, item.false_attestations) == (
            len({row.candidate_sha256 for row in selected}),
            kind_negatives,
            kind_false,
        )
        assert math.isclose(
            item.false_attestation_upper_bound,
            clopper_pearson_upper(kind_false, kind_negatives, confidence),
        )


JSON_LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-3, 3),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    st.text("ab.", max_size=3),
)
ROUTE_TREE = st.dictionaries(
    st.text("ab.", min_size=1, max_size=3),
    st.recursive(
        JSON_LEAF,
        lambda children: st.dictionaries(
            st.text("ab.", min_size=1, max_size=3), children, max_size=3
        ),
        max_leaves=8,
    ),
    max_size=3,
)


@given(stored=ROUTE_TREE, current=ROUTE_TREE)
@example(stored={"a.b": 1}, current={"a": {"b": 1}})
@example(stored={"a": 1}, current={"a": 1.0})
@example(stored={"a": 1}, current={"a": True})
def test_route_differences_are_empty_exactly_when_the_route_digests_agree(
    stored: dict[str, Any], current: dict[str, Any]
) -> None:
    # Dotted keys ("a.b" against a nested a/b) and 1 against 1.0 or true must never agree.
    same = identity_digest(stored) == identity_digest(current)
    assert (route_differences(stored, current) == ()) == same
    assert route_differences(stored, stored) == ()


def provenance(
    revision: str = KIND_REVISIONS["total"],
    *,
    provider: str = "qwen",
    model: str = "qwen35-2b",
    **extra: Any,
) -> VerificationProvenance:
    return VerificationProvenance.model_validate(
        {
            "independence_scope": "trust_all",
            "verifier_provider_id": provider,
            "verifier_model_id": model,
            "planner_provider_id": "qwen",
            "planner_model_id": "qwen35-2b",
            "evidence_source": VerificationEvidenceSource.LIVE_SERVICE,
            "prompt_revision": revision,
            "prompt_sha256": "d" * 64,
            "source_sha256": "e" * 64,
            "candidate_sha256": "f" * 64,
            **extra,
        }
    )


# Test-only planner language tags of distinct language sets (317(2)): English, a regional English
# tag (same primary subtag), Vietnamese, a script-tagged Chinese, a mixed German-English prompt and
# a string that is not a tag at all (it names no language and is never admitted).
ADMISSION_TAGS: tuple[tuple[str, ...], ...] = (
    ("en",),
    ("en-GB",),
    ("vi",),
    ("zh-Hans",),
    ("de", "en"),
    ("not a tag",),
)
# Written out, not computed with the code under test.
EXPECTED_LANGUAGE_SET: dict[tuple[str, ...], frozenset[str]] = {
    ("en",): frozenset({"en"}),
    ("en-GB",): frozenset({"en"}),
    ("vi",): frozenset({"vi"}),
    ("zh-Hans",): frozenset({"zh"}),
    ("de", "en"): frozenset({"de", "en"}),
    ("not a tag",): frozenset(),
}
ADMISSION_SIGNATURES = sorted({*EXPECTED_LANGUAGE_SET.values()} - {frozenset()}, key=sorted)


@given(
    provider=st.sampled_from(["qwen", "gemini"]),
    model=st.sampled_from(["qwen35-2b", "qwen35-9b"]),
    revision=st.sampled_from(sorted({*KIND_REVISIONS.values(), "OBSERVATION_VERIFY_V09"})),
    escalated=st.booleans(),
    maximum=st.integers(0, 12),
    qualified=st.sets(st.sampled_from(["total", "relative"])),
    readings=st.lists(
        st.tuples(
            st.sampled_from(["total", "relative", "removal"]),
            st.one_of(st.none(), st.booleans(), st.integers(-2, 14), st.just(3.0)),
            st.sampled_from(ADMISSION_TAGS),
        ),
        max_size=4,
    ),
    route_kind=st.sampled_from(["vlm", "claude", "sam", "agreement"]),
    language_sets=st.sets(st.sampled_from(ADMISSION_SIGNATURES)),
)
# An otherwise admitted call, without and with an escalation (rarely drawn together).
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["total"], False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[0])], "vlm", {frozenset({"en"})},
)  # fmt: skip
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["total"], True, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[0])], "vlm", {frozenset({"en"})},
)  # fmt: skip
# Only the prompt revision is wrong: a V05 call, and a V06 call read as a total.
@example(
    "qwen", "qwen35-2b", "OBSERVATION_VERIFY_V09", False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[0])], "vlm", {frozenset({"en"})},
)  # fmt: skip
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["relative"], False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[0])], "vlm", {frozenset({"en"})},
)  # fmt: skip
# ATK-LANG: only the reading's language set is outside the report's (an English-only report
# never admits a Chinese reading), a regional tag of the measured language is admitted, and only
# the route kind is not this build's reader.
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["total"], False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[3])], "vlm", {frozenset({"en"})},
)  # fmt: skip
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["total"], False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[1])], "vlm", {frozenset({"en"})},
)  # fmt: skip
@example(
    "qwen", "qwen35-2b", KIND_REVISIONS["total"], False, 5, {"total"},
    [("total", 3, ADMISSION_TAGS[0])], "sam", set(ADMISSION_SIGNATURES),
)  # fmt: skip
def test_admits_is_exactly_the_qualified_allowlist(
    provider: str,
    model: str,
    revision: str,
    escalated: bool,
    maximum: int,
    qualified: set[CountKind],
    readings: list[tuple[str, Any, tuple[str, ...]]],
    route_kind: CountRouteKind,
    language_sets: set[frozenset[str]],
) -> None:
    route = QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind=route_kind,
        provider_id="qwen",
        model_id="qwen35-2b",
        kinds=tuple(
            QualifiedKind(kind=kind, prompt_revision=KIND_REVISIONS[kind], max_count=maximum)
            for kind in sorted(qualified)
        ),
        language_sets=frozenset(language_sets),
    )
    call = provenance(revision, provider=provider, model=model)
    if escalated:
        # Test-only forged in-memory label: validation allows it only on live Claude.
        call = call.model_copy(update={"escalation": object()})
    # Test-only: drawn kinds and totals include invalid ones the admission must refuse.
    offered = [
        CountReading(kind, observed, "", (), tags)  # type: ignore[arg-type]
        for kind, observed, tags in readings
    ]
    expected = (
        bool(readings)
        and (provider, model, escalated, route_kind) == ("qwen", "qwen35-2b", False, "vlm")
        and all(
            kind in qualified
            and KIND_REVISIONS[kind] == revision
            and type(observed) is int
            and 1 <= observed <= maximum
            and EXPECTED_LANGUAGE_SET[tags] in language_sets
            for kind, observed, tags in readings
        )
    )
    assert route.admits(call, offered) is expected


def test_admission_refuses_an_untyped_reading_and_an_untagged_reading() -> None:
    # Pre-mortem ATK-ID: a bare (kind, total) tuple is not a CountReading; a reading with no
    # language tag, or a string that is no tag, names no language and never attests, even with
    # every set.
    route = qualified_route("qwen", "qwen35-2b", language_sets=frozenset(ADMISSION_SIGNATURES))
    call = provenance()
    assert route.admits(call, [CountReading("total", 3, "", (), ("en",))])
    assert not route.admits(call, [("total", 3)])  # type: ignore[list-item]
    assert not route.admits(call, [CountReading("total", 3, "", (), ("not a tag",))])
    assert not route.admits(call, [CountReading("total", 3, "", (), ())])
    assert not route.admits(call, [CountReading("total", 3, "three cups", ("cups",))])


READER_ROUTES: dict[str, dict[str, Any]] = {
    "vlm": {"route_kind": "vlm", "provider_id": "qwen", "model_id": "qwen35-2b"},
    "claude": {"route_kind": "claude", "provider_id": "claude-api", "model_id": "claude-reader"},
    "agreement": {
        "route_kind": "agreement",
        "provider_id": "agreement",
        "model_id": "equal_typed_total_v1",
        "agreement_members": ("claude", "vlm"),
        "member_readers": (
            ("vlm", "qwen", "qwen35-2b"),
            ("claude", "claude-api", "claude-reader"),
        ),
    },
}
# The counters each route reads through a verifier call, and the reader of each counter.
ROUTE_COUNTERS = {"vlm": {"vlm"}, "claude": {"claude"}, "agreement": {"vlm", "claude"}}
COUNTER_READERS = {"vlm": ("qwen", "qwen35-2b"), "claude": ("claude-api", "claude-reader")}


@pytest.mark.parametrize("route_name", sorted(READER_ROUTES))
@pytest.mark.parametrize("counter", ["vlm", "claude", "sam", "unknown"])
@pytest.mark.parametrize("kind", ["total", "relative", "unknown"])
@pytest.mark.parametrize("provider_ok", [True, False])
@pytest.mark.parametrize("model_ok", [True, False])
@pytest.mark.parametrize("revision_ok", [True, False])
@pytest.mark.parametrize("escalated", [False, True])
def test_reader_admits_is_exactly_the_qualified_reader_without_escalation(
    route_name: str,
    counter: str,
    kind: str,
    provider_ok: bool,
    model_ok: bool,
    revision_ok: bool,
    escalated: bool,
) -> None:
    # Decision 309 (opus 2c review F3): a call that carries an escalation label is never a
    # count reader, even when every other field is the qualified reader's.
    route = QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        kinds=tuple(
            QualifiedKind(kind=item, prompt_revision=KIND_REVISIONS[item], max_count=9)
            for item in ("total", "relative")
        ),
        language_sets=ENGLISH_SIGNATURES,
        **READER_ROUTES[route_name],
    )
    provider, model = COUNTER_READERS.get(counter, ("qwen", "qwen35-2b"))
    other_revision = next(
        value for value in ("OBSERVATION_VERIFY_V01", "OBSERVATION_VERIFY_V02")
        if value != KIND_REVISIONS.get(kind)
    )  # fmt: skip
    if not provider_ok:
        # The other allowlisted provider of the pair.
        provider = "claude-api" if provider == "qwen" else "qwen"
    call = provenance(
        KIND_REVISIONS.get(kind, KIND_REVISIONS["total"]) if revision_ok else other_revision,
        provider=provider,
        model=model if model_ok else "other-model",
        # The pinned SDK revision a Claude provenance must bind (verification_contracts).
        **({"verifier_runtime_revision": "anthropic-1.12.1"} if provider == "claude-api" else {}),
    )
    if escalated:
        # Test-only forged in-memory label: validation allows it only on live Claude.
        call = call.model_copy(update={"escalation": object()})
    expected = (
        counter in ROUTE_COUNTERS[route_name]
        and provider_ok
        and model_ok
        and revision_ok
        and kind in KIND_REVISIONS
        and not escalated
    )
    assert route.reader_admits(counter, call, kind) is expected


# --- the hash-bound report (classes 3, 4, 12) ---------------------------------------------------


def passing_report(root: Path, cases: int = 1) -> tuple[RuntimeSettings, CountQualificationReport]:
    count_set, truth = registered(root, [cups_case(index) for index in range(cases)])
    settings = pinned(count_set)
    return settings, qualify(root, settings, count_set, ScriptedVerifier(truth))


def test_a_report_is_written_atomically_once_and_reads_back_bound(project_tmp: Path) -> None:
    _settings, report = passing_report(project_tmp)
    target = project_tmp / REPORT
    digest = write_report(report, target)
    assert digest == report_digest(report)
    data = target.read_bytes()
    assert data.endswith(b"\n") and b"\r\n" not in data
    assert load_report(target, expected_sha256=digest) == report
    with pytest.raises(CountQualificationError, match="already exists"):
        write_report(report, target)
    assert target.read_bytes() == data
    assert sorted(path.name for path in target.parent.iterdir()) == [target.name]


def test_a_concurrent_writer_never_overwrites_a_report(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings, report = passing_report(project_tmp)
    target = project_tmp / REPORT
    fsync = qualification_module.os.fsync

    def race(descriptor: int) -> None:
        # Test-only: another writer publishes the same path between staging and publication.
        fsync(descriptor)
        target.write_bytes(b"other")

    monkeypatch.setattr(qualification_module.os, "fsync", race)
    with pytest.raises(CountQualificationError, match="already exists"):
        write_report(report, target)
    assert target.read_bytes() == b"other"
    assert sorted(path.name for path in target.parent.iterdir()) == [target.name]


def _rebound(target: Path, mutate: Any) -> str:
    """Apply ``mutate`` to the stored document; return the digest an attacker would bind."""

    document = json.loads(target.read_text(encoding="utf-8"))
    mutate(document)
    target.write_text(json.dumps(document), encoding="utf-8")
    return identity_digest(document)


def _flip(document: dict[str, Any], row: int, flag: str) -> None:
    document["rows"][row][flag] = not document["rows"][row][flag]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: _flip(d, 0, "attested"), "flags differ"),
        (lambda d: _flip(d, 0, "false_attestation"), "flags differ"),
        (lambda d: d["rows"][0]["count"].update(observed=2), "flags differ|invalid"),
        (lambda d: d["summary"].update(false_attestations=1), "summary differs"),
        (lambda d: d["summary"]["kinds"][0].update(max_count=999), "summary differs"),
        (lambda d: d["summary"].update(false_attestation_upper_bound=0.0), "summary differs"),
        (lambda d: d.update(passed=False), "verdict differs"),
        (lambda d: d["rows"].pop(), "no exclusions"),
        (lambda d: d["rows"].reverse(), "is not the set's claim"),
        (lambda d: d["count_set"]["cases"][0].update(candidate_count=4), "set_sha256 differs|miss"),
        (lambda d: d["route"]["vlm"]["vision"].update(context_size=1), "route_sha256 differs"),
        (lambda d: d["route"].update(kind="sam"), "route_sha256 differs|kind"),
        (lambda d: d["thresholds"].update(min_cases=0), "greater than or equal"),
        (lambda d: d.update(schema_version="count-verifier-qualification/3"), "schema_version"),
        # A /2 route read as /1 (no kind allowed) and a /2 route without its kind.
        (lambda d: d.update(schema_version="count-verifier-qualification/1"), "kind"),
        (lambda d: d["route"].pop("kind"), "route_sha256 differs|kind"),
        (lambda d: d.update(extra=True), "Extra inputs"),
    ],
)
def test_an_altered_report_is_refused_even_when_rebound(
    project_tmp: Path, mutate: Any, message: str
) -> None:
    _settings, report = passing_report(project_tmp)
    target = project_tmp / REPORT
    digest = write_report(report, target)
    rebound = _rebound(target, mutate)
    with pytest.raises(CountQualificationError, match="digest differs"):
        load_report(target, expected_sha256=digest)
    with pytest.raises(CountQualificationError, match=message):
        load_report(target, expected_sha256=rebound)


def test_every_single_row_flag_flip_is_refused(project_tmp: Path) -> None:
    # Exhaustive over this report's rows and flags (pre-mortem property 3: never promotes).
    _settings, report = passing_report(project_tmp)
    target = project_tmp / REPORT
    write_report(report, target)
    original = target.read_text(encoding="utf-8")
    for row in range(len(report.rows)):
        for flag in ("attested", "false_attestation", "exact", "unverifiable"):
            target.write_text(original, encoding="utf-8")
            rebound = _rebound(target, lambda d, r=row, f=flag: _flip(d, r, f))
            with pytest.raises(CountQualificationError, match="flags differ"):
                load_report(target, expected_sha256=rebound)


@pytest.mark.parametrize(
    "text", ['{"passed": true, "passed": false}', '{"passed": NaN}', "[" * 200 + "]" * 200]
)
def test_a_report_must_be_strict_bounded_json(project_tmp: Path, text: str) -> None:
    target = project_tmp / REPORT
    target.parent.mkdir(parents=True)
    target.write_text(text, encoding="utf-8")
    with pytest.raises(CountQualificationError, match="not strict JSON"):
        load_report(target, expected_sha256="a" * 64)


@pytest.mark.parametrize(
    ("pattern", "replacement", "where"),
    [
        (r'"latency_seconds": [0-9.e+-]+', '"latency_seconds": 1e999', r"rows\.0\.latency_seconds"),
        (r'"claim": "2 cups"', r'"claim": "\ud800 cups"', r"rows\.0\.claim"),
        (r'"count_set": \{', r'"count_set": {"\udfff": 1, ', r"count_set\.\\udfff"),
    ],
)
def test_a_non_finite_number_or_lone_surrogate_is_refused_by_field_at_load(
    project_tmp: Path, pattern: str, replacement: str, where: str
) -> None:
    # Decimal overflow parses as infinity and a lone surrogate escape as unencodable text;
    # both are refused as project errors naming the field, before any digest.
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    target = project_tmp / REPORT
    text = target.read_text(encoding="utf-8")
    edited = re.sub(pattern, lambda _match: replacement, text, count=1)
    assert edited != text
    target.write_text(edited, encoding="utf-8")
    with pytest.raises(CountQualificationError, match=rf"not strict JSON.* at {where}$"):
        load_report(target, expected_sha256="a" * 64)
    with pytest.raises(ConfigurationError, match=rf"not strict JSON.* at {where}$"):
        resolve_runtime_settings(bound, project_tmp)


DEFECT_TEXT = st.lists(st.sampled_from(["a", "é", "\ud800", "\udfff", "."]), max_size=3).map(
    "".join
)
DEFECT_TREE = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(-3, 3), st.floats(), DEFECT_TEXT),
    lambda children: st.one_of(
        st.lists(children, max_size=3), st.dictionaries(DEFECT_TEXT, children, max_size=3)
    ),
    max_leaves=8,
)


@given(tree=DEFECT_TREE)
@example(tree={"a": [1.0, {"\ud800": 1}]})
@example(tree=[float("inf")])
def test_a_json_defect_is_found_exactly_when_the_canonical_digest_cannot_encode(
    tree: Any,
) -> None:
    found = qualification_module._json_defect(tree)
    try:
        identity_digest(tree)
    except ValueError:  # UnicodeEncodeError is a ValueError
        assert found is not None
        found.encode("utf-8")  # the named path itself is printable
    else:
        assert found is None


def _longest_row(answered: bool) -> dict[str, Any]:
    # Every field at its longest value; the texts counted per row are left empty.
    count = {
        "form": max((item.value for item in CountBound), key=len),
        "requested": 999,
        "observed": 999,
        "typed": False,
        "direction": max((item.value for item in CountDirection), key=len),
        "delta": -999,
        "source": 999,
        "change": -999,
        "merged_change": -999,
    }
    assert set(count) == set(CountObservation.model_fields)
    row = {
        "case_id": "",
        "index": 15,
        "language": "",
        "claim": "",
        "noun_quote": "",
        "kind": "relative",
        "expected_total": 999,
        "true_total": 999,
        "source_total": 999,
        "candidate_sha256": "f" * 64,
        "outcome": "answered" if answered else "call_failed",
        "error_code": None if answered else "e" * 64,
        "prompt_sha256": "d" * 64 if answered else None,
        "status": max((item.value for item in RequirementStatus), key=len) if answered else None,
        "count": count if answered else None,
        "attested": False,
        "false_attestation": False,
        "exact": False,
        "unverifiable": False,
        "latency_seconds": 1.7976931348623157e308,
    }
    # The sam route's reading at its longest (an upper bound: a sam row has no prompt digest).
    sam_count = {"status": "provenance_mismatch", "count": 999, "response_sha256": "c" * 64}
    assert set(sam_count) == set(SamCountReading.model_fields)
    sam = {
        "concept_sha256": "b" * 64,
        "concept_source": "vlm_english_v1",
        "phrase": "x" * 64,
        "concept_refusal": "sam_concept_phrase_refused",
        "candidate": sam_count,
        "source": sam_count,
    }
    assert set(sam) == set(SamTrialReading.model_fields)
    row["sam"] = sam
    # The agreement route's two member readings at their longest (an upper bound: a row
    # holds either ``sam`` or ``agreement``, never both).
    member = {
        "kind": max(("vlm", "claude", "sam"), key=len),
        "outcome": row["outcome"],
        "error_code": row["error_code"],
        "prompt_sha256": "a" * 64,
        "status": row["status"],
        "count": row["count"],
        "latency_seconds": row["latency_seconds"],
        "sam": sam,
    }
    assert set(member) == set(MemberReading.model_fields)
    row["agreement"] = {"members": [member, member]}
    assert set(row["agreement"]) == set(AgreementReading.model_fields)
    # Decision 325: the accepted counts a claim of an ambiguous case held at.
    row["accepted"] = {"source": 999, "candidate": 999}
    assert set(row["accepted"]) == set(AcceptedMatch.model_fields)
    openai_count = {
        "request_id": f"{'x' * 64}.15",
        "claim_sha256": "1" * 64,
        "original_sha256": None,
        "trial_registration_sha256": "2" * 64,
        "request_sha256": "3" * 64,
        "response_sha256": "4" * 64,
        "reservation_sha256": "5" * 64,
        "variant_sha256": "6" * 64,
        "source_receipt": "7" * 64,
        "candidate_receipt": "8" * 64,
    }
    assert set(openai_count) == set(OpenAIEditCountEvidence.model_fields)
    proof = OpenAIEditCountEvidence.model_validate(openai_count)
    row["openai_count"] = proof.model_dump(mode="json")
    assert set(row) == set(TrialRow.model_fields)
    return row


@pytest.mark.parametrize("answered", [True, False])
def test_the_row_byte_bound_covers_the_longest_row(answered: bool) -> None:
    text = qualification_module._report_text
    row = _longest_row(answered)
    with_proof = len(text({"rows": [row]}).encode("utf-8"))
    row.pop("openai_count")
    one = len(text({"rows": [row]}).encode("utf-8"))
    two = len(text({"rows": [row, row]}).encode("utf-8"))
    assert two - one <= qualification_module.ROW_FIXED_BYTES
    assert with_proof - one <= qualification_module.OPENAI_PROOF_ROW_BYTES


def test_a_real_report_fits_its_set_bound(project_tmp: Path) -> None:
    _settings, report = passing_report(project_tmp, cases=2)
    target = project_tmp / REPORT
    write_report(report, target)
    document = report.model_dump(mode="json")
    bound = report_bytes_bound(document["count_set"], report.count_set.trials())
    assert target.stat().st_size <= bound
    route = len(qualification_module._report_text({"route": document["route"]}).encode())
    assert route <= qualification_module.MAX_ROUTE_BYTES


@pytest.mark.parametrize("extra", ["é", "ééé", "日本語"])
@pytest.mark.parametrize("field", ["claim", "case_id", "language", "entity"])
def test_the_report_bound_grows_by_each_text_bytes_once_per_place_it_is_written(
    field: str, extra: str
) -> None:
    # CVQ N1: a text is bounded where the report writes it, exactly (UTF-8 bytes, not
    # characters, and no more): once in the embedded set, plus once per row that repeats it
    # (the claim, the case id and the language; the entity is in no row).
    document = registered_example()
    count_set = CountVerifierSet.model_validate(document)
    trials = count_set.trials()
    base = report_bytes_bound(document, trials)
    case = document["cases"][0]
    owner = case["case_id"]
    in_case = [item for item in trials if item.case_id == owner]
    assert len(in_case) > 1
    grown = extra.encode("utf-8")
    if field == "claim":
        victim = in_case[0]
        case["claims"] = [
            item | {"text": item["text"] + extra} if item["text"] == victim.claim else item
            for item in case["claims"]
        ]
        edited = [
            replace(item, claim=item.claim + extra) if item is victim else item for item in trials
        ]
        places = 2
    elif field == "entity":
        case["entity"] += extra
        edited = list(trials)
        places = 1
    else:
        case[field] += extra
        edited = [
            replace(item, **{field: getattr(item, field) + extra})
            if item.case_id == owner
            else item
            for item in trials
        ]
        places = 1 + len(in_case)
    assert report_bytes_bound(document, edited) - base == places * len(grown)


def test_a_set_whose_report_could_exceed_the_bound_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = registered_example()
    count_set = CountVerifierSet.model_validate(document)
    bound = report_bytes_bound(count_set.model_dump(mode="json"), count_set.trials())
    monkeypatch.setattr(qualification_module, "MAX_REPORT_BYTES", bound)
    assert CountVerifierSet.model_validate(document) == count_set
    monkeypatch.setattr(qualification_module, "MAX_REPORT_BYTES", bound - 1)
    with pytest.raises(ValidationError, match=r"over the .*-byte report bound"):
        CountVerifierSet.model_validate(document)


def test_an_oversized_route_is_refused_before_any_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    settings = pinned(count_set)
    monkeypatch.setattr(qualification_module, "MAX_ROUTE_BYTES", 64)
    verifier = ScriptedVerifier(truth)
    with pytest.raises(CountQualificationError, match="route identity exceeds 64 bytes"):
        qualify(project_tmp, settings, count_set, verifier)
    assert verifier.calls == []


def test_write_report_never_publishes_an_unloadable_report(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings, report = passing_report(project_tmp)
    monkeypatch.setattr(qualification_module, "MAX_REPORT_BYTES", 1024)
    target = project_tmp / REPORT
    with pytest.raises(CountQualificationError, match="exceeds the size bound"):
        write_report(report, target)
    assert not target.parent.exists() or list(target.parent.iterdir()) == []


# --- the gate: load, composition and use (classes 2, 3, 10) -------------------------------------


def test_count_verified_loads_with_a_bound_passing_report_of_the_route(
    project_tmp: Path,
) -> None:
    settings, report = passing_report(project_tmp)
    resolved = resolve_runtime_settings(bind(settings, project_tmp, report), project_tmp)
    chosen = candidate_settings_from_runtime(resolved).count_qualification
    assert chosen == QualifiedCountRoute(
        report_sha256=report_digest(report),
        route_sha256=report.route_sha256,
        route_kind="vlm",
        provider_id="local",
        model_id="qwen35-2b",
        kinds=(
            QualifiedKind("total", KIND_REVISIONS["total"], 3),
            QualifiedKind("relative", KIND_REVISIONS["relative"], 3),
        ),
        # The cups claims: spaced digits ("3 cups") and English words ("add 1 more cups").
        language_sets=ENGLISH_SIGNATURES,
    )


def _drift(settings: RuntimeSettings, **vision: Any) -> RuntimeSettings:
    # Test-only: an unvalidated copy stands for a redeployed verifier.
    assert settings.vision is not None
    return settings.model_copy(update={"vision": settings.vision.model_copy(update=vision)})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s, r: _block(s, report_sha256="c" * 64), "digest differs"),
        (lambda s, r: _block(s, report_path="runs/count/absent.json"), "report path is refused"),
        (lambda s, r: _block(s, set_sha256="c" * 64), "another set"),
        (lambda s, r: _block(s, set_sha256=UNREGISTERED_SHA256), "not registered"),
        (lambda s, r: _block(s, min_cases=2), "thresholds differ"),
        (lambda s, r: _block(s, max_false_attestations=1), "thresholds differ"),
        (lambda s, r: _block(s, confidence=0.99), "thresholds differ"),
        (lambda s, r: _drift(s, context_size=s.vision.context_size + 1), "vision.context_size"),
        (lambda s, r: _drift(s, gguf_sha256="f" * 64), "vision.gguf_sha256"),
        (lambda s, r: _drift(s, runtime_os="other"), "vision.runtime_os"),
        (
            lambda s, r: _drift(s, sampling_seed=(s.vision.sampling_seed or 0) + 1),
            "request_parameters.seed",
        ),
    ],
)
def test_count_verified_is_refused_at_load_by_name(
    project_tmp: Path, change: Any, message: str
) -> None:
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    with pytest.raises(ConfigurationError, match=message):
        resolve_runtime_settings(change(bound, report), project_tmp)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("server_gpu_layers", 0),
        ("server_split_mode", "row"),
        ("server_strategy", "sharded"),
        ("server_tensor_split", (0.5, 0.5)),
        ("server_main_gpu", 1),
    ],
)
def test_a_report_of_another_compute_path_is_refused(
    project_tmp: Path, name: str, value: Any
) -> None:
    # Decision 309 (review F4): offload, split, strategy and device selection are in the
    # route, so a report qualified on one compute path never carries over to another.
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    assert getattr(bound.vision, name) != value
    with pytest.raises(CountQualificationError, match=rf"route: vlm\.vision\.{name}$"):
        verified_route(_drift(bound, **{name: value}), ProjectPaths(project_tmp))


@pytest.mark.parametrize("gpu_ids", [(1,), (0, 1)])
def test_a_report_of_another_vlm_device_is_refused(project_tmp: Path, gpu_ids: Any) -> None:
    # B3: the llama.cpp devices are views of ``vision.resources.gpu_ids``, so a report
    # qualified on one device set never carries over to another through the resources block.
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    assert bound.vision is not None and bound.vision.resources is not None
    moved = bound.vision.resources.model_copy(
        update={
            "device": "cuda",
            "gpu_ids": gpu_ids,
            "gpu_vram_budget_bytes": dict.fromkeys(gpu_ids, 3 << 30),
        }
    )
    assert bound.vision.server_gpu_devices != tuple(f"CUDA{gpu}" for gpu in gpu_ids)
    with pytest.raises(
        CountQualificationError, match=r"route: vlm\.vision\.server_(device|gpu_devices)\b"
    ):
        verified_route(_drift(bound, resources=moved), ProjectPaths(project_tmp))


def _block(settings: RuntimeSettings, **changes: Any) -> RuntimeSettings:
    block = settings.count_verification.qualification  # type: ignore[union-attr]
    assert block is not None
    return with_block(
        settings,
        qualification=block.model_dump(mode="python")
        | {"report_path": block.report_path}
        | changes,
    )


def test_a_changed_prompt_rendering_refuses_the_report(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    real = qualification_module.observation_prompt

    def edited(request: Any, images: Any = None) -> Any:
        # Test-only: one changed character of the rendered prompt.
        return real(request, images)._replace(prompt_sha256="0" * 64)

    monkeypatch.setattr(qualification_module, "observation_prompt", edited)
    with pytest.raises(CountQualificationError, match=r"prompts\.relative\.prompt_sha256"):
        verified_route(bound, ProjectPaths(project_tmp))


def test_a_failed_report_bound_by_its_digest_is_refused(project_tmp: Path) -> None:
    count_set, truth = registered(project_tmp, [cups_case(0)])
    settings = pinned(count_set)
    report = qualify(
        project_tmp, settings, count_set, ScriptedVerifier(truth, lies={"case-000.0": 2})
    )
    assert not report.passed
    with pytest.raises(ConfigurationError, match="verdict is failed"):
        resolve_runtime_settings(bind(settings, project_tmp, report), project_tmp)


def test_a_report_outside_runs_is_refused_even_when_its_digest_matches(
    project_tmp: Path,
) -> None:
    settings, report = passing_report(project_tmp)
    bound = bind(settings, project_tmp, report)
    elsewhere = project_tmp / "data" / "report.json"
    shutil.copyfile(project_tmp / REPORT, elsewhere)
    with pytest.raises(ValidationError, match="pattern"):
        _block(bound, report_path="data/report.json")
    # Test-only: an unvalidated copy reaches the resolver itself.
    block = bound.count_verification.qualification  # type: ignore[union-attr]
    assert block is not None
    forged = block.model_copy(update={"report_path": "data/report.json"})
    with pytest.raises(CountQualificationError, match="report path is refused"):
        verified_route(_with_forged(bound, qualification=forged), ProjectPaths(project_tmp))


def _with_forged(settings: RuntimeSettings, **changes: Any) -> RuntimeSettings:
    # Test-only: an unvalidated copy of the count_verification block.
    block = settings.count_verification
    assert block is not None
    return settings.model_copy(update={"count_verification": block.model_copy(update=changes)})


@pytest.mark.parametrize(
    "path",
    [
        "runs\\count\\report.json",
        "C:/runs/count/report.json",
        "/runs/count/report.json",
        "runs/../runs/count/report.json",
        "runs/./count/report.json",
        "runs/.report.json",
        "data/report.json",
        "runs",
    ],
)
def test_the_report_binding_is_a_posix_path_under_runs_on_windows_and_linux(path: str) -> None:
    block = {**LENIENT, "set_sha256": "c" * 64, "report_sha256": "a" * 64}
    with pytest.raises(ValidationError, match="pattern"):
        CountVerifierQualificationSettings.model_validate(block | {"report_path": path})
    assert CountVerifierQualificationSettings.model_validate(block | {"report_path": REPORT})


def test_a_literal_use_attest_without_validation_is_refused_at_load(
    project_tmp: Path,
) -> None:
    # model_copy bypasses the validator; the resolver checks the binding itself.
    forged = _with_forged(dev(), use="attest")
    with pytest.raises(ConfigurationError, match="requires a bound qualification report"):
        resolve_runtime_settings(forged, project_tmp)


def test_composition_reverifies_the_report_after_load(project_tmp: Path) -> None:
    # A report replaced between load and composition is refused (time of use).
    settings, report = passing_report(project_tmp)
    resolved = resolve_runtime_settings(bind(settings, project_tmp, report), project_tmp)
    target = project_tmp / REPORT
    text = target.read_text(encoding="utf-8")
    # Whitespace keeps the canonical digest; a changed verdict does not.
    target.write_text(text + " ", encoding="utf-8")
    assert candidate_settings_from_runtime(resolved).count_qualification is not None
    target.write_text(text.replace('"passed": true', '"passed": false'), encoding="utf-8")
    with pytest.raises(ValueError, match="count_verified qualification is refused"):
        candidate_settings_from_runtime(resolved)


def test_the_coordinator_settings_hold_a_qualification_exactly_for_count_verified() -> None:
    base = coordinator_settings("sdxl")
    with pytest.raises(ValueError, match="requires a verified count qualification"):
        replace(base, automatic_count_pass="count_verified")
    with pytest.raises(ValueError, match="and only it"):
        replace(
            base,
            automatic_count_pass="completed_unverified_only",
            count_qualification=suite_route(),
        )
    with pytest.raises(TypeError, match="count qualification is invalid"):
        replace(base, automatic_count_pass="count_verified", count_qualification=object())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("qualification", "attests"),
    [
        (lambda: suite_route(), True),
        (lambda: suite_route(max_count=2), True),
        (lambda: suite_route(max_count=1), False),
        (lambda: suite_route(kinds=("relative",)), False),
        (lambda: qualified_route("qwen", "qwen35-9b"), False),
    ],
)
async def test_an_attested_total_must_lie_inside_the_qualification_at_use(
    project_tmp: Path, qualification: Any, attests: bool
) -> None:
    from image_correction.language_fields import CountReading as FieldCountReading

    # The suite's typed match "2 apples" read at V04 (decision 295 F4) with each qualification.
    store, final = await attestation_run(
        project_tmp,
        "qual-use",
        counted_result(
            "j", model_reading=FieldCountReading("total", 2, None, "single", False, "apples")
        ),
        qualification=qualification(),
        readings={"q1": FieldCountReading("total", 2, None, "single", False, "apples")},
    )
    if attests:
        assert final.state is CorrectionJobState.COMPLETED
        assert FINAL_COUNT_VERIFIER_ATTESTED in disposition(store, final.job_id)["reason_codes"]
    else:
        assert_g17(store, final)


# --- configuration (brief item 4) ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"min_cases": 0}, "greater than or equal"),
        ({"min_cases": True}, "valid integer"),
        ({"max_false_attestations": -1}, "greater than or equal"),
        ({"max_false_attestations": 1.0}, "valid integer"),
        ({"min_attested_positive_rate": 0.0}, "greater than"),
        ({"min_attested_positive_rate": True}, "valid number"),
        ({"min_attested_positive_rate": "0.8"}, "valid number"),
        ({"min_attested_positive_rate": float("nan")}, "finite"),
        ({"confidence": 0.0}, "greater than"),
        ({"confidence": 1.0}, "less than"),
        ({"confidence": "0.95"}, "valid number"),
        ({"confidence": float("nan")}, "finite"),
        ({"set_sha256": "C" * 64}, "pattern"),
        ({"report_path": REPORT}, "go together"),
        ({"report_sha256": "a" * 64}, "go together"),
        ({"max_false_attestation_rate": 0.0}, "Extra inputs"),
    ],
)
def test_threshold_settings_are_validated(change: dict[str, Any], message: str) -> None:
    block = {
        "set_sha256": "c" * 64,
        "report_path": None,
        "min_cases": 60,
        "max_false_attestations": 1,
        "min_attested_positive_rate": 0.8,
        "confidence": 0.95,
    }
    with pytest.raises(ValidationError, match=message):
        CountVerifierQualificationSettings.model_validate(block | change)


def test_a_missing_min_attested_positive_rate_is_refused() -> None:
    # Decision 315: no hidden default for a gate threshold; a profile without it is refused.
    block = {
        "set_sha256": "c" * 64,
        "report_path": None,
        "min_cases": 60,
        "max_false_attestations": 1,
        "confidence": 0.95,
    }
    with pytest.raises(ValidationError, match="min_attested_positive_rate"):
        CountVerifierQualificationSettings.model_validate(block)
    with pytest.raises(ValidationError, match="min_attested_positive_rate"):
        Thresholds.model_validate({"min_cases": 1, "max_false_attestations": 0, "confidence": 0.9})


def test_a_non_default_threshold_override_reaches_the_runner_and_the_report(
    project_tmp: Path,
) -> None:
    count_set, truth = registered(project_tmp, [cups_case(index) for index in range(2)])
    override = {
        "min_cases": 2,
        "max_false_attestations": 3,
        "min_attested_positive_rate": 0.5,
        "confidence": 0.99,
    }
    report = qualify(project_tmp, pinned(count_set, **override), count_set, ScriptedVerifier(truth))
    assert report.thresholds.model_dump() == override
    assert math.isclose(
        report.summary.false_attestation_upper_bound,
        clopper_pearson_upper(0, report.summary.negatives, 0.99),
    )


def test_a_report_binding_requires_use_attest_and_use_attest_requires_one() -> None:
    block = {**LENIENT, "set_sha256": "c" * 64, "report_path": REPORT, "report_sha256": "a" * 64}
    with pytest.raises(ValidationError, match="use attest requires the qualification report"):
        with_block(dev(), qualification=block)
    with pytest.raises(ValidationError, match="use attest requires the qualification report"):
        with_block(dev(), use="attest")


def _blocks(value: Any) -> list[Any]:
    if isinstance(value, dict):
        block = value.get("count_verification")
        found = [block["qualification"]] if isinstance(block, dict) else []
        return found + [item for child in value.values() for item in _blocks(child)]
    if isinstance(value, list):
        return [item for child in value for item in _blocks(child)]
    return []


@pytest.mark.parametrize(
    "profile",
    [
        "configs/services/correction.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    ],
)
def test_the_profile_examples_declare_the_decision_308b_thresholds(profile: str) -> None:
    document = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    (block,) = _blocks(document)
    parsed = CountVerifierQualificationSettings.model_validate(block)
    assert (
        parsed.min_cases,
        parsed.max_false_attestations,
        parsed.min_attested_positive_rate,
        parsed.confidence,
    ) == (60, 1, 0.8, 0.95)
    assert (parsed.set_sha256, parsed.report_path) == (UNREGISTERED_SHA256, None)


def test_no_tracked_profile_attests_counts() -> None:
    enabled = re.compile(r"^\s*use:\s*[\"']?attest\b", re.MULTILINE)
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        assert not enabled.search(path.read_text(encoding="utf-8")), path


# --- the runner script (exit 0 passed, 1 failed, 2 refused) -------------------------------------


def _script_project(root: Path, count_set: CountVerifierSet) -> None:
    # The fork-harness pattern: tracked configs and prompts copied into the test project.
    copy_tracked_tree(ROOT, root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    document = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    document["count_verification"]["qualification"] = {
        "set_sha256": set_digest(count_set),
        "report_path": None,
        **LENIENT,
    }
    (root / "configs/qual.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    (root / "data/set.json").write_text(count_set.model_dump_json(), encoding="utf-8")


class Transport:
    closed = False

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("lies", "code", "status"), [({}, 0, "passed"), ({"case-000.0": 2}, 1, "failed")]
)
def test_the_script_runs_the_registered_set_and_prints_the_bound_digest(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    lies: dict[str, int],
    code: int,
    status: str,
) -> None:
    import image_correction.visual_composition as composition

    count_set, truth = registered(project_tmp, [cups_case(0)])
    _script_project(project_tmp, count_set)
    transport = Transport()
    # Labelled double: the scripted verifier stands for the configured Qwen route.
    monkeypatch.setattr(
        composition,
        "qwen_visual_verifier_from_settings",
        lambda _resolved: (ScriptedVerifier(truth, lies=lies), transport),
    )
    preflight_gate_passes(monkeypatch, script)
    argv = ["--project-root", str(project_tmp), "run", "--config", "configs/qual.yaml"]
    argv += ["--set", "data/set.json", "--output", REPORT, "--concurrency", "2", "--confirm-live"]
    argv += ["--preflight-profile", DOUBLE_PROFILE]
    # R-256: a route other than the profile's is refused before any call or file.
    assert script.main([*argv, "--route", "sam"]) == 2
    assert "not the configured count_verification.route vlm" in capsys.readouterr().err
    assert not (project_tmp / REPORT).exists() and not transport.closed
    argv += ["--route", "vlm"]
    assert script.main(argv) == code
    printed = json.loads(capsys.readouterr().out)
    stored = json.loads((project_tmp / REPORT).read_text(encoding="utf-8"))
    assert printed["status"] == status and printed["report_path"] == REPORT
    assert printed["report_sha256"] == identity_digest(stored)
    assert (printed["images"], printed["trials"]) == (1, 5)
    assert stored["schema_version"] == "count-verifier-qualification/2"
    assert stored["route"]["kind"] == "vlm"
    assert transport.closed
    # A second run never overwrites the evidence.
    assert script.main(argv) == 2
    assert "already exists" in capsys.readouterr().err


def test_the_script_refuses_without_confirmation_or_an_unregistered_set(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--project-root", str(project_tmp), "run", "--config", "configs/qual.yaml"]
    argv += ["--set", "data/set.json", "--output", REPORT, "--concurrency", "1", "--route", "vlm"]
    argv += ["--preflight-profile", DOUBLE_PROFILE]
    assert script.main(argv) == 2
    assert "--confirm-live" in capsys.readouterr().err
    assert script.main(["--project-root", str(ROOT), "digest", "--set", EXAMPLE_SET]) == 2
    assert "not registered" in json.loads(capsys.readouterr().err)["error"]


def test_the_script_digest_is_the_profile_pin(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set, _truth = registered(project_tmp, [cups_case(0), cups_case(1)])
    (project_tmp / "data/set.json").write_text(
        count_set.model_dump_json(indent=2), encoding="utf-8"
    )
    # ``digest`` reads the claim grammars' tables from the project root it is given.
    copy_tracked_tree(ROOT, project_tmp, "configs/languages")
    assert (
        script.main(["--project-root", str(project_tmp), "digest", "--set", "data/set.json"]) == 0
    )
    assert json.loads(capsys.readouterr().out) == {
        "set_id": "test-set",
        "set_sha256": set_digest(count_set),
        "cases": 2,
        "trials": 10,
    }


def test_the_project_root_is_accepted_before_or_after_the_subcommand(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set, _truth = registered(project_tmp, [cups_case(0)])
    (project_tmp / "data/set.json").write_text(count_set.model_dump_json(), encoding="utf-8")
    copy_tracked_tree(ROOT, project_tmp, "configs/languages")
    root = str(project_tmp)
    for argv in (
        ["--project-root", root, "digest", "--set", "data/set.json"],
        ["digest", "--project-root", root, "--set", "data/set.json"],
        ["digest", "--set", "data/set.json", "--project-root", root],
    ):
        assert script.main(argv) == 0
        assert json.loads(capsys.readouterr().out)["set_sha256"] == set_digest(count_set)
    with pytest.raises(SystemExit) as stopped:
        script.main(["digest", "--set", "data/set.json"])
    assert stopped.value.code == 2
    assert "--project-root" in capsys.readouterr().err


def test_the_script_refuses_a_set_with_unencodable_text_by_field(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    count_set, _truth = registered(project_tmp, [cups_case(0)])
    text = count_set.model_dump_json().replace('"2 cups"', r'"\ud800 cups"', 1)
    (project_tmp / "data/set.json").write_text(text, encoding="utf-8")
    assert (
        script.main(["--project-root", str(project_tmp), "digest", "--set", "data/set.json"]) == 2
    )
    assert json.loads(capsys.readouterr().err)["error"].endswith("at cases.0.claims.0.text")


def test_bound_settings_helper_binds_a_real_report(project_tmp: Path) -> None:
    # The shared helper other suites use writes a real, loadable binding.
    settings = bound_settings(dev(), project_tmp)
    assert verified_route(settings, ProjectPaths(project_tmp)).kinds[0].max_count == 3
