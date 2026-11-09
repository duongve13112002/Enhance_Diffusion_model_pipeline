"""R3-COUNT-ROUTES slice 2b: the ``claude`` count route attests a correction job's final count
(R-256, R-073; decisions 309, 318(1), 321).

Fail-closed allowlist invariant: under route ``claude`` a result passes F4 only when every
COUNT row of its stored plan (a total, or a method-B relative row, each bound to exactly one
ENTITY) was read by its own labelled call in the qualified request shape of this job, editor
route, retained candidate and verified source; every reading attests the application-read
total, and the bound ``claude`` qualification admits it. Anything else keeps G17, naming the
route's closed reason when the route refused. No call is made for a result the route could
not attest, a row shape the qualification never measured, a job that forbids the cloud, or a
job whose count calls left cannot read every row.

CPU only: the Claude counter is a labelled double answering through ``ScriptedVerifier``; no
HTTP connection, no credential, no paid call. Nothing here is live evidence.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.language_fields import CountReading
from count_qualification_doubles import (
    ENGLISH_SIGNATURES,
    ScriptedVerifier,
    png,
    suite_route,
    with_english_request,
)
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_correction_pipeline import SOURCE_BYTES, image_payload
from test_count_attestation import (
    PEARS,
    SERVICE,
    assert_g17,
    count_plan,
    counted_result,
    removal_result,
    t2_evidence,
    t2_plan,
)
from test_relative_count_method import APPLES, BASIS, apples, relative_result, stored_evidence

from image_correction import count_route_reading
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    CandidateCoordinator,
    CandidateExecutionContext,
)
from image_correction.claude_count_route import (
    ClaudeCountBudgetRefusedError,
    ClaudeCountSetupRefusedError,
)
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.count_qualification import (
    KIND_REVISIONS,
    QualifiedCountRoute,
    QualifiedKind,
)
from image_correction.count_route_reading import (
    COUNT_ROUTE_CALL_FAILED,
    COUNT_ROUTE_CLAUDE_BUDGET_REFUSED,
    COUNT_ROUTE_CLOUD_FORBIDDEN,
    COUNT_ROUTE_ROW_UNMEASURED,
    ClaudeCountRouteReader,
    CountRouteReadings,
    route_request_id,
    stored_route_inputs,
)
from image_correction.count_source import SAM_CROSS_CHECK
from image_correction.editor_contracts import ImageRole
from image_correction.visual_verifier import VisualVerificationRequest

CLAUDE = ("claude-api", "claude-haiku-5-5")
# Test-only decodable images: the observation prompt reads each image header, which the
# suite's placeholder bytes do not have.
SOURCE_PNG = png(10, (4, 3))
# The stand-in job's stored original prompt (its digest is what a pinned job manifest holds).
JOB_PROMPT = "add two more white mugs on the table"
CANDIDATE_PNG = png(200, (4, 3))
CANDIDATE_SHA256 = hashlib.sha256(CANDIDATE_PNG).hexdigest()


def decodable(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    """``result`` with the decodable PNGs as its retained candidate and verified source."""

    editor, decision, visual = result.editor_result, result.final_decision, result.visual_report
    assert editor is not None and editor.provenance is not None
    assert decision is not None and visual is not None
    candidate = image_payload("candidate-1", ImageRole.CANDIDATE, CANDIDATE_PNG)
    provenance = type(visual.provenance).model_validate(
        visual.provenance.model_dump(exclude={"relation"})
        | {
            "candidate_sha256": CANDIDATE_SHA256,
            "source_sha256": hashlib.sha256(SOURCE_PNG).hexdigest(),
        }
    )
    raw = editor.provenance.model_copy(
        update={
            "raw_candidate_sha256": CANDIDATE_SHA256,
            "raw_candidate_byte_count": len(CANDIDATE_PNG),
        }
    )
    return result.model_copy(
        update={
            "editor_result": editor.model_copy(update={"candidate": candidate, "provenance": raw}),
            "final_decision": decision.model_copy(
                update={"candidate_retained_sha256": CANDIDATE_SHA256}
            ),
            "visual_report": visual.model_copy(update={"provenance": provenance}),
        }
    )


def claude_route(*, max_count: int = 999) -> QualifiedCountRoute:
    """A test-only verified ``claude`` qualification (both kinds, English claims)."""

    return QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind="claude",
        provider_id=CLAUDE[0],
        model_id=CLAUDE[1],
        kinds=tuple(
            QualifiedKind(kind, KIND_REVISIONS[kind], max_count) for kind in KIND_REVISIONS
        ),
        language_sets=ENGLISH_SIGNATURES,
    )


@dataclass
class Counter:
    """A labelled double of ``ClaudeCountReader``: the scripted verifier answers each call.

    ``spent`` stands for the ledger's count attempts of each job (``attempts_per_call``
    per call, decision 321(2)); ``refuse_from`` makes every call from that index on raise
    ``refusal`` (a ledger refusal by default; no reading).
    """

    verifier: ScriptedVerifier
    max_calls_per_job: int = 2
    attempts_per_call: int = 1
    refuse_from: int | None = None
    refusal: Callable[[], BaseException] = lambda: ClaudeCountBudgetRefusedError("job_calls")
    spent: dict[str, int] = field(default_factory=dict)
    requests: list[VisualVerificationRequest] = field(default_factory=list)

    def calls_spent(self, job_id: str) -> int:
        return self.spent.get(job_id, 0)

    async def verify_for_job(
        self,
        request: VisualVerificationRequest,
        *,
        job_id: str,
        deadline_monotonic: float | None = None,
    ) -> Any:
        if self.refuse_from is not None and len(self.requests) >= self.refuse_from:
            raise self.refusal()
        self.requests.append(request)
        self.spent[job_id] = self.spent.get(job_id, 0) + self.attempts_per_call
        return await self.verifier.verify_live(request, deadline_monotonic=deadline_monotonic)


def counter(source: int = 2, observed: int = 2, **changes: Any) -> Counter:
    """A Claude-identity counter whose candidate holds ``observed`` (SOURCE ``source``)."""

    verifier = ScriptedVerifier(
        {CANDIDATE_SHA256: (source, observed)},
        *CLAUDE,
        provenance={"verifier_runtime_revision": CLAUDE_RUNTIME_REVISION},
        **changes,
    )
    return Counter(verifier)


@dataclass
class Tampering:
    """A test-only reader that alters the real reader's readings (a forged or swapped one)."""

    inner: ClaudeCountRouteReader
    change: Callable[[CountRouteReadings], CountRouteReadings]

    @property
    def route_kind(self) -> str:
        return "claude"

    async def read(self, **arguments: Any) -> CountRouteReadings:
        return self.change(await self.inner.read(**arguments))


@pytest.fixture
def stored_source(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Stand in for the job's stored REQUEST and SOURCE_IMAGE (``stored_route_inputs`` has
    its own store test below); ``allow_cloud`` is the stored policy, ``jobs`` the reads."""

    state: dict[str, Any] = {"allow_cloud": True, "jobs": []}

    def stored(_store: Any, job_id: str, source_sha256: str) -> tuple[Any, bool, str]:
        source = image_payload("source-image", ImageRole.SOURCE, SOURCE_PNG)
        assert source.descriptor.sha256 == source_sha256
        state["jobs"].append(job_id)
        return source, state["allow_cloud"], hashlib.sha256(JOB_PROMPT.encode()).hexdigest()

    monkeypatch.setattr(count_route_reading, "stored_route_inputs", stored)
    return state


async def run_claude(
    project_tmp: Path,
    job_id: str,
    result: CorrectionPipelineResult,
    reader: Any,
    *,
    readings: dict[str, CountReading],
    plan: dict[str, Any] | None = None,
    support_request: dict[str, Any] | None = None,
    qualification: QualifiedCountRoute | None = None,
    method: str = "unverified",
) -> tuple[Any, Any]:
    request = with_english_request(
        support_request or {"reviewed_plan": {"plan": plan or count_plan()}},
        ("en",),
        readings=readings,
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=lambda service: json.dumps(
            {"service": service, "support_request": request}
        ).encode(),
        candidate_review_mode="automatic",
    )

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, ctx.job_id)

    chosen = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=qualification or claude_route(),
        count_route="claude",
        relative_count_method=method,
        # A stored SAM source count serves only with its English-concept record (G2j).
        source_concept_basis=BASIS,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=chosen,
        count_reader=reader if isinstance(reader, Tampering) else ClaudeCountRouteReader(reader),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


def reasons(store: Any, final: Any) -> list[str]:
    return list(disposition(store, final.job_id)["reason_codes"])


def assert_passed(store: Any, final: Any) -> None:
    assert final.state is CorrectionJobState.COMPLETED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record["reason_codes"]


# --- the positive paths --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_labelled_reading_per_row_attests_the_total(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    double = counter()
    result = decodable(
        counted_result("j", model_reading=CountReading("total", 2, None, "single", False, "apples"))
    )
    store, final = await run_claude(
        project_tmp,
        "claude-total",
        result,
        double,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_passed(store, final)
    (sent,) = double.requests
    # The qualified shape: one COUNT row, its stored text, the one bound entity, no reference.
    (row,) = sent.requirements
    assert (row.count_text, tuple(row.count_entities), row.count_source) == (
        "2 apples",
        ("apples",),
        False,
    )
    assert sent.count_source_references == () and sent.allow_cloud is True
    assert sent.request_id == route_request_id("claude-total", SERVICE, CANDIDATE_SHA256, "q1")
    assert sent.candidate.descriptor.role is ImageRole.CANDIDATE
    visual = result.visual_report
    assert visual is not None
    # The job's own planner (only the provenance relation reads it, never the prompt).
    assert (sent.planner_provider_id, sent.planner_model_id) == (
        visual.provenance.planner_provider_id,
        visual.provenance.planner_model_id,
    )
    assert double.spent == {"claude-total": 1} and stored_source["jobs"] == ["claude-total"]


@pytest.mark.asyncio
async def test_two_count_rows_need_two_readings_in_plan_order(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    double = counter()
    plan = count_plan(extra_requirements=PEARS)
    store, final = await run_claude(
        project_tmp,
        "claude-two",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q9": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    assert_passed(store, final)
    assert double.verifier.calls == ["2 apples", "2 pears"]


@pytest.mark.asyncio
async def test_a_method_b_relative_row_reads_with_the_stored_sam_count(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    job_id = "claude-relative"
    result = decodable(relative_result())
    visual = result.visual_report
    assert visual is not None
    request = {
        "reviewed_plan": {
            "plan": count_plan(text=APPLES),
            "provenance": {"source_sha256": visual.provenance.source_sha256},
        },
        "evidence": stored_evidence(apples(job_id, result)),
    }
    double = counter(source=3, observed=5)
    store, final = await run_claude(
        project_tmp,
        job_id,
        result,
        double,
        support_request=request,
        method=SAM_CROSS_CHECK,
        readings={"q1": CountReading("added", 2, None, "single", False, "apples")},
    )
    assert_passed(store, final)
    (sent,) = double.requests
    assert sent.requirements[0].count_source is True
    # The stored method-B SAM M travels out of band, as the qualification measured it.
    assert [item.count for item in sent.count_source_references] == [3]


# --- refusals: G17 with the route's closed reason --------------------------------------------


@pytest.mark.asyncio
async def test_a_false_reading_keeps_g17(project_tmp: Path, stored_source: dict[str, Any]) -> None:
    double = counter(observed=3)
    store, final = await run_claude(
        project_tmp,
        "claude-false",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert FINAL_COUNT_VERIFIER_ATTESTED not in reasons(store, final)


@pytest.mark.asyncio
async def test_too_few_job_calls_left_refuse_before_any_call(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # A partial reading can never attest, so it would only spend budget.
    double = counter()
    double.max_calls_per_job = 1
    plan = count_plan(extra_requirements=PEARS)
    store, final = await run_claude(
        project_tmp,
        "claude-cap",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q9": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    assert_g17(store, final)
    assert COUNT_ROUTE_CLAUDE_BUDGET_REFUSED in reasons(store, final)
    assert double.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("attempts", "rows", "called"), [(2, 2, 0), (2, 1, 1), (1, 2, 2)])
async def test_the_job_pre_check_weighs_each_call_by_its_attempts(
    project_tmp: Path, stored_source: dict[str, Any], attempts: int, rows: int, called: int
) -> None:
    # Decision 321(2): with sdk_max_retries 1 a call reserves 2 of the job's 2 attempts, so
    # two rows cannot both be read and none is; one row still is.
    double = counter()
    double.attempts_per_call = attempts
    plan = count_plan(extra_requirements=PEARS) if rows == 2 else count_plan()
    store, final = await run_claude(
        project_tmp,
        f"claude-weigh-{attempts}-{rows}",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            **(
                {"q9": CountReading("total", 2, None, "single", False, "pears")}
                if rows == 2
                else {}
            ),
        },
    )
    assert len(double.requests) == called
    if called == 0:
        assert_g17(store, final)
        assert COUNT_ROUTE_CLAUDE_BUDGET_REFUSED in reasons(store, final)
    else:
        assert COUNT_ROUTE_CLAUDE_BUDGET_REFUSED not in reasons(store, final)


@pytest.mark.asyncio
async def test_a_setup_refusal_mid_job_is_a_failed_call_never_a_reading(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # Review F1 / N2: a setup stop (credential, client) is a system failure, never a reading.
    double = counter()
    double.refuse_from = 0
    double.refusal = ClaudeCountSetupRefusedError
    store, final = await run_claude(
        project_tmp,
        "claude-setup",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert COUNT_ROUTE_CALL_FAILED in reasons(store, final)
    assert double.requests == []


@pytest.mark.asyncio
async def test_a_ledger_refusal_mid_job_stops_the_reading(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    double = counter()
    double.refuse_from = 1
    plan = count_plan(extra_requirements=PEARS)
    store, final = await run_claude(
        project_tmp,
        "claude-mid",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q9": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    assert_g17(store, final)
    assert COUNT_ROUTE_CLAUDE_BUDGET_REFUSED in reasons(store, final)
    assert len(double.requests) == 1


@pytest.mark.asyncio
async def test_a_job_that_forbids_the_cloud_makes_no_call(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    stored_source["allow_cloud"] = False
    double = counter()
    store, final = await run_claude(
        project_tmp,
        "claude-local",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert COUNT_ROUTE_CLOUD_FORBIDDEN in reasons(store, final)
    assert double.requests == []


@pytest.mark.asyncio
async def test_a_failed_call_keeps_g17_with_its_reason(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    double = counter(
        fail={
            count_route_reading.route_request_id(
                "claude-failed", SERVICE, CANDIDATE_SHA256, "q1"
            ): "visual_json_invalid"
        }
    )
    store, final = await run_claude(
        project_tmp,
        "claude-failed",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert COUNT_ROUTE_CALL_FAILED in reasons(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["t2_removal", "two_entities"])
async def test_a_row_shape_never_measured_makes_no_call(
    project_tmp: Path, stored_source: dict[str, Any], shape: str
) -> None:
    # Decision 309 scope: the qualification measured one COUNT row of one entity, so a T2
    # removal or a row bound to several entities is never read (nor attested) by claude.
    double = counter()
    if shape == "t2_removal":
        scope_reading = CountReading("removed", 1, None, "single", False, "cups")
        result = decodable(removal_result())
        request = {"reviewed_plan": {"plan": t2_plan()}, "evidence": t2_evidence()}
    else:
        table = {"id": "q5", "kind": "entity", "text": "a table", "depends_on": []}
        scope_reading = CountReading("total", 2, None, "single", False, "apples")
        # Both quotes occur in the count text, so the quote binding passes and only the row shape
        # (two bound entities) is what refuses.
        text = "2 apples on a table"
        plan = count_plan(text=text, depends_on=("q5", "q0"), extra_requirements=(table,))
        result = decodable(
            counted_result(
                "j",
                text=text,
                entities=("a table", "apples"),
                model_reading=CountReading("total", 2, None, "single", False, "apples"),
            )
        )
        request = {"reviewed_plan": {"plan": plan}}
    store, final = await run_claude(
        project_tmp,
        f"claude-{shape}",
        result,
        double,
        support_request=request,
        readings={"q1": scope_reading},
    )
    assert_g17(store, final)
    assert double.requests == []
    assert COUNT_ROUTE_ROW_UNMEASURED in reasons(store, final)


@pytest.mark.asyncio
async def test_another_route_kinds_qualification_makes_no_call(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # ATK-AUTH-06: the suite's vlm qualification is not the claude route's attestation.
    double = counter()
    store, final = await run_claude(
        project_tmp,
        "claude-kind",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        qualification=suite_route(),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert double.requests == [] and stored_source["jobs"] == []


@pytest.mark.asyncio
async def test_a_reading_above_the_qualified_maximum_keeps_g17(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    double = counter()
    store, final = await run_claude(
        project_tmp,
        "claude-max",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        double,
        qualification=claude_route(max_count=1),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert len(double.requests) == 1


def _first(readings: CountRouteReadings, **report: Any) -> CountRouteReadings:
    """The readings with the first report's provenance changed (re-validated)."""

    first = readings.readings[0]
    provenance = type(first.report.provenance).model_validate(
        first.report.provenance.model_dump(exclude={"relation"}) | report
    )
    changed = first.report.model_copy(update={"provenance": provenance})
    return CountRouteReadings((replace(first, report=changed), *readings.readings[1:]))


def _request(readings: CountRouteReadings, **request: Any) -> CountRouteReadings:
    first = readings.readings[0]
    return CountRouteReadings(
        (replace(first, request=first.request.model_copy(update=request)), *readings.readings[1:])
    )


TAMPERED: dict[str, Callable[[CountRouteReadings], CountRouteReadings]] = {
    "other_candidate": lambda r: _first(r, candidate_sha256="f" * 64),
    "other_source": lambda r: _first(r, source_sha256="f" * 64),
    "other_prompt": lambda r: _first(r, prompt_sha256="f" * 64),
    "replayed": lambda r: _first(r, evidence_source="reviewed_replay", replay_reviewed=True),
    "other_model": lambda r: _first(r, verifier_model_id="claude-other"),
    "other_request_id": lambda r: _request(r, request_id="count-route.other"),
    "other_text": lambda r: CountRouteReadings(
        (replace(r.readings[0], row=replace(r.readings[0].row, text="3 apples")),)
    ),
    "duplicated": lambda r: CountRouteReadings((*r.readings, *r.readings)),
    "dropped": lambda r: CountRouteReadings(r.readings[1:]),
    "refusal_with_readings": lambda r: CountRouteReadings(
        r.readings, COUNT_ROUTE_CLAUDE_BUDGET_REFUSED
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(TAMPERED))
async def test_a_reading_not_bound_to_this_row_and_candidate_keeps_g17(
    project_tmp: Path, stored_source: dict[str, Any], name: str
) -> None:
    # Identity/binding class: every reading must be this row's own call on this candidate.
    double = counter()
    reader = Tampering(ClaudeCountRouteReader(double), TAMPERED[name])  # type: ignore[arg-type]
    plan = count_plan(extra_requirements=PEARS)
    store, final = await run_claude(
        project_tmp,
        f"claude-tamper-{name}",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        reader,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q9": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    assert_g17(store, final)
    assert FINAL_COUNT_VERIFIER_ATTESTED not in reasons(store, final)


@pytest.mark.asyncio
async def test_the_untampered_double_attests(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # The control of the tampering cases: the identity change passes them through unchanged.
    reader = Tampering(ClaudeCountRouteReader(counter()), lambda r: r)  # type: ignore[arg-type]
    plan = count_plan(extra_requirements=PEARS)
    store, final = await run_claude(
        project_tmp,
        "claude-tamper-none",
        decodable(
            counted_result(
                "j", model_reading=CountReading("total", 2, None, "single", False, "apples")
            )
        ),
        reader,
        plan=plan,
        readings={
            "q1": CountReading("total", 2, None, "single", False, "apples"),
            "q9": CountReading("total", 2, None, "single", False, "pears"),
        },
    )
    assert_passed(store, final)


# --- composition -----------------------------------------------------------------------------


def test_an_attesting_claude_route_needs_its_reader_and_a_reader_its_route(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    routes = (route(SERVICE, lambda _ctx: None, lambda: None),)
    attest = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=claude_route(),
        count_route="claude",
    )
    with pytest.raises(ValueError, match="attests with a route reader"):
        CandidateCoordinator(store=store, routes=routes, settings=attest)
    vlm = automatic_settings(SERVICE, count_route="vlm")
    reader = ClaudeCountRouteReader(counter())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="count route reader"):
        CandidateCoordinator(store=store, routes=routes, settings=vlm, count_reader=reader)
    # qualify_only loads without a reader: nothing reads, nothing attests.
    qualify_only = automatic_settings(SERVICE, count_route="claude")
    CandidateCoordinator(store=store, routes=routes, settings=qualify_only)


@pytest.mark.asyncio
async def test_the_reader_refuses_an_empty_row_list() -> None:
    reader = ClaudeCountRouteReader(counter())  # type: ignore[arg-type]
    source = image_payload("source-image", ImageRole.SOURCE, SOURCE_BYTES)
    readings = await reader.read(
        job_id="j",
        service_id=SERVICE,
        rows=(),
        source=source,
        candidate=source,
        planner_provider_id="qwen",
        planner_model_id="qwen3.5-2b",
        allow_cloud=True,
    )
    assert readings == CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)


def test_a_refusal_reason_is_closed() -> None:
    with pytest.raises(ValueError, match="refusal reason"):
        CountRouteReadings((), "count_route_something_else")


def test_route_request_ids_differ_per_job_route_candidate_and_row() -> None:
    parts = ("job", "route0", "a" * 64, "q1")
    ids = {route_request_id(*parts)}
    for index in range(4):
        changed = list(parts)
        changed[index] = changed[index] + "x"
        ids.add(route_request_id(*changed))
    assert len(ids) == 5 and all(item.startswith("count-route.") for item in ids)


# --- the stored inputs ------------------------------------------------------------------------


def _store_with_request(
    store: Any, job_id: str, *, allow_cloud: bool, sources: Sequence[bytes]
) -> tuple[Any, str, Any]:
    from test_correction_runtime import png_bytes, request

    from image_correction.contracts import CorrectionPolicy

    job = queue_candidate(store, job_id, SERVICE)
    stored = request(png_bytes()).model_copy(
        update={"policy": CorrectionPolicy(max_extra_vlm_calls=0, allow_cloud=allow_cloud)}
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        stored.model_dump_json().encode(),
    )
    for data in sources:
        store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", data)
    return store, job.job_id, stored


@pytest.mark.parametrize("allow_cloud", [False, True])
def test_stored_inputs_read_the_jobs_source_and_cloud_policy(
    project_tmp: Path, allow_cloud: bool
) -> None:
    from test_correction_runtime import png_bytes

    store, job_id, stored = _store_with_request(
        job_store(project_tmp), "stored-inputs", allow_cloud=allow_cloud, sources=(png_bytes(),)
    )
    source, allowed, prompt_sha256 = stored_route_inputs(store, job_id, stored.source_sha256)
    assert allowed is allow_cloud
    assert prompt_sha256 == hashlib.sha256(stored.original_prompt.encode("utf-8")).hexdigest()
    assert source.data == png_bytes() and source.descriptor.role is ImageRole.SOURCE
    assert (source.descriptor.image_id, source.descriptor.size) == (
        stored.source_image_id,
        stored.source_size,
    )


def test_stored_inputs_refuse_another_or_an_ambiguous_source(project_tmp: Path) -> None:
    from test_correction_runtime import png_bytes

    store = job_store(project_tmp)
    _, job_id, stored = _store_with_request(
        store, "two-sources", allow_cloud=True, sources=(png_bytes(), SOURCE_BYTES)
    )
    with pytest.raises(ValueError, match="uniquely stored"):
        stored_route_inputs(store, job_id, stored.source_sha256)
    _, other_id, other_stored = _store_with_request(
        store, "one-source", allow_cloud=True, sources=(png_bytes(),)
    )
    assert other_stored.source_sha256 != "f" * 64
    with pytest.raises(ValueError, match="uniquely stored"):
        stored_route_inputs(store, other_id, "f" * 64)


# --- production composition -------------------------------------------------------------------


def _resolved(route_kind: str, use: str | None) -> Any:
    from types import SimpleNamespace

    block = SimpleNamespace(route=route_kind, use=use)
    return SimpleNamespace(settings=SimpleNamespace(count_verification=block))


@pytest.mark.parametrize(
    ("route_kind", "use"), [("vlm", "attest"), ("claude", "qualify_only"), ("none", None)]
)
def test_production_builds_no_reader_unless_claude_attests(
    monkeypatch: pytest.MonkeyPatch, route_kind: str, use: str | None
) -> None:
    from image_correction import claude_count_route, correction_production

    def never(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("no Claude counter may be composed")

    monkeypatch.setattr(claude_count_route, "claude_count_reader_from_settings", never)
    assert correction_production._count_route_reader(_resolved(route_kind, use)) is None


def test_production_composes_the_claude_reader_or_refuses_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import claude_count_route, correction_production
    from image_correction.correction_production import CorrectionProductionError

    built: list[Any] = []

    def compose(resolved: Any, *, job_id_of: Callable[[Any], str]) -> Any:
        built.append(job_id_of)
        return counter()

    monkeypatch.setattr(claude_count_route, "claude_count_reader_from_settings", compose)
    reader = correction_production._count_route_reader(_resolved("claude", "attest"))
    assert isinstance(reader, ClaudeCountRouteReader) and reader.route_kind == "claude"
    # Production readings name their job; the request-to-job mapping is never a guess.
    with pytest.raises(CorrectionProductionError, match="name their job"):
        built[0](object())

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("the claude count route needs policy.allow_cloud")

    monkeypatch.setattr(claude_count_route, "claude_count_reader_from_settings", refuse)
    with pytest.raises(CorrectionProductionError, match="claude count route is not composable"):
        correction_production._count_route_reader(_resolved("claude", "attest"))


def test_stored_inputs_refuse_a_request_naming_another_source(project_tmp: Path) -> None:
    # The stored image hashes to the asked digest, but the job's request names another
    # source: the reading would compare an image the job never submitted.
    store = job_store(project_tmp)
    _, job_id, stored = _store_with_request(
        store, "swapped-source", allow_cloud=True, sources=(SOURCE_PNG,)
    )
    assert stored.source_sha256 != hashlib.sha256(SOURCE_PNG).hexdigest()
    with pytest.raises(ValueError, match="names another source"):
        stored_route_inputs(store, job_id, hashlib.sha256(SOURCE_PNG).hexdigest())
