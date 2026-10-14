"""R3-COUNT-ROUTES: the production ``sam`` reader and the ``agreement`` route attest a
correction job's final count (R-256, R-073; design 4, 4a, 5; the concept copy guard).

Fail-closed allowlist invariant: under route ``sam`` a result passes F4 only when every COUNT
row was read by the qualified SAM identity on this job's retained candidate, from a concept
of the row's one entity read in its claim's language set (verbatim for exactly ``{en}``,
otherwise the qualified translator's phrase that the copy guard accepts), as a clean count
the application's reading judges SATISFIED inside the qualified kinds. Under ``agreement``
both members must read every row so, with equal observed counts. Anything else keeps G17.

CPU only: SAM, the concept VLM and the Claude counter are labelled doubles; nothing here is
live evidence.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import ENGLISH_SIGNATURES
from test_automatic_coordinator import automatic_settings
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_claude_count_attestation import (
    CANDIDATE_PNG,
    CANDIDATE_SHA256,
    CLAUDE,
    SOURCE_PNG,
    assert_passed,
    counter,
    decodable,
    reasons,
    stored_source,
)
from test_correction_pipeline import image_payload
from test_count_attestation import SERVICE, assert_g17, count_plan, counted_result
from test_sam_count_route import ScriptedConcepts, ScriptedSam, runtime, sam_document

from image_correction.candidate_coordinator import CandidateCoordinator, CandidateExecutionContext
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.count_qualification import (
    SAM_KIND_REVISIONS,
    QualifiedCountRoute,
    QualifiedKind,
    QualifiedSam,
    sam_count_identity,
)
from image_correction.count_route_reading import (
    COUNT_ROUTE_CALL_FAILED,
    AgreementCountRouteReader,
    ClaudeCountRouteReader,
    CountRouteRow,
    SamCountRouteReader,
    SamRouteReading,
)
from image_correction.editor_contracts import ImageRole
from image_correction.sam_count_route import SAM_COUNT_RULE

__all__ = ["stored_source"]  # the fixture, imported for this module's tests

TRANSLATOR = "d" * 64
IDENTITY = sam_count_identity(runtime(sam_document()))


def sam_route(**changes: Any) -> QualifiedCountRoute:
    """A test-only verified ``sam`` qualification (both kinds, English claim language sets)."""

    qualified = QualifiedCountRoute(
        report_sha256="a" * 64,
        route_sha256="b" * 64,
        route_kind="sam",
        provider_id="sam",
        model_id=SAM_COUNT_RULE,
        kinds=tuple(
            QualifiedKind(kind, SAM_KIND_REVISIONS[kind], 32) for kind in SAM_KIND_REVISIONS
        ),
        language_sets=ENGLISH_SIGNATURES,
        sam=QualifiedSam(IDENTITY, TRANSLATOR, 1),
    )
    return replace(qualified, **changes)


def agreement_route(**changes: Any) -> QualifiedCountRoute:
    fields: dict[str, Any] = {
        "route_kind": "agreement",
        "provider_id": "agreement",
        "model_id": "equal_typed_total_v1",
        "member_readers": (("claude", *CLAUDE),),
        "agreement_members": ("claude", "sam"),
    }
    return sam_route(**(fields | changes))


def sam_reader(
    candidate: int = 2,
    *,
    phrase: str = "apples",
    identity: Any = IDENTITY,
    copy_max_distance: int | None = 1,
    fail: bool = False,
) -> tuple[SamCountRouteReader, ScriptedSam, ScriptedConcepts]:
    """The production reader over labelled SAM and concept-VLM doubles."""

    double = ScriptedSam(identity, {CANDIDATE_SHA256: {phrase: candidate}}, fail=fail)
    concepts = ScriptedConcepts({"apples": phrase})

    @contextmanager
    def client() -> Iterator[Any]:
        yield concepts

    reader = SamCountRouteReader(
        identity=identity,
        translator_sha256=TRANSLATOR,
        executor=double,
        concept_client=client,
        timeout_seconds=30.0,
        concept_timeout_seconds=30.0,
        copy_max_distance=copy_max_distance,
    )
    return reader, double, concepts


async def run_route(
    project_tmp: Path,
    job_id: str,
    reader: Any,
    qualification: QualifiedCountRoute,
    result: CorrectionPipelineResult | None = None,
) -> tuple[Any, Any]:
    """One automatic job with ``reader`` as the configured count route's reader."""

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=lambda service: json.dumps(
            {"service": service, "support_request": {"reviewed_plan": {"plan": count_plan()}}}
        ).encode(),
        candidate_review_mode="automatic",
    )
    chosen = result or decodable(counted_result("j"))

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(chosen, ctx.job_id)

    settings = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=qualification,
        count_route=qualification.route_kind,
        relative_count_method="unverified",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=settings,
        count_reader=reader,
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


# --- route sam -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_clean_sam_count_of_the_concept_attests_the_total(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # "2 apples" reads in every spaced grammar: the concept converts, and the English copy
    # "apples" keeps its non-zero count (a claim that may be English).
    reader, sam, concepts = sam_reader()
    store, final = await run_route(project_tmp, "sam-total", reader, sam_route())
    assert_passed(store, final)
    assert len(concepts.calls) == 1 and len(sam.requests) == 1
    (request,) = sam.requests
    assert request.image_sha256 == CANDIDATE_SHA256
    assert [query.text for query in request.queries] == ["apples"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "changes", "qualified"),
    [
        ("over_count", {"candidate": 3}, {}),
        ("zero", {"candidate": 0}, {}),
        ("over_limit", {"candidate": 40}, {}),
        ("sam_failed", {"fail": True}, {}),
        ("other_translator", {}, {"sam": QualifiedSam(IDENTITY, "c" * 64, 1)}),
        (
            "other_identity",
            {},
            {"sam": QualifiedSam(replace(IDENTITY, max_count=16), TRANSLATOR, 1)},
        ),
        ("no_sam_identity", {}, {"sam": None}),
        ("unmeasured_language", {}, {"language_sets": frozenset({frozenset({"en"})})}),
        ("total_max", {}, {"kinds": (QualifiedKind("total", SAM_KIND_REVISIONS["total"], 1),)}),
    ],
)
async def test_every_unclean_or_unbound_sam_reading_keeps_g17(
    project_tmp: Path,
    stored_source: dict[str, Any],
    name: str,
    changes: dict[str, Any],
    qualified: dict[str, Any],
) -> None:
    reader, _sam, _concepts = sam_reader(**changes)
    store, final = await run_route(project_tmp, f"sam-{name}", reader, sam_route(**qualified))
    assert_g17(store, final)
    if name == "sam_failed":
        assert COUNT_ROUTE_CALL_FAILED in reasons(store, final)


def _row(entity: str, text: str) -> CountRouteRow:
    return CountRouteRow(
        requirement_id="q1", kind="total", text=text, entity=entity, source_total=None
    )


@pytest.mark.parametrize(
    ("entity", "text", "phrase", "refused"),
    [
        ("apples", "2 apples", "apples", None),
        ("pommes", "2 pommes", "apples", None),
        # A French change cannot be English: an untranslated copy is refused before SAM.
        ("tasses", "supprime 4 tasses", "tassels", "sam_concept_untranslated"),
        ("huevos", "añade 2 huevos más", "huevos", "sam_concept_untranslated"),
    ],
)
def test_the_production_reader_applies_the_copy_guard_before_sam(
    entity: str, text: str, phrase: str, refused: str | None
) -> None:
    source = image_payload("source", ImageRole.SOURCE, SOURCE_PNG)
    candidate = image_payload("candidate", ImageRole.CANDIDATE, CANDIDATE_PNG)
    double = ScriptedSam(
        IDENTITY,
        {candidate.descriptor.sha256: {phrase: 2}, source.descriptor.sha256: {phrase: 4}},
    )
    concepts = ScriptedConcepts({entity: phrase})

    @contextmanager
    def client() -> Iterator[Any]:
        yield concepts

    reader = SamCountRouteReader(
        identity=IDENTITY,
        translator_sha256=TRANSLATOR,
        executor=double,
        concept_client=client,
        timeout_seconds=30.0,
        concept_timeout_seconds=30.0,
        copy_max_distance=1,
    )
    row = _row(entity, text)
    if "supprime" in text or "añade" in text:
        row = replace(row, kind="relative", source_total=4)
    readings = asyncio.run(
        reader.read(
            job_id="job-1",
            service_id=SERVICE,
            rows=(row,),
            source=source,
            candidate=candidate,
            planner_provider_id="qwen",
            planner_model_id="planner",
            allow_cloud=False,
        )
    )
    (reading,) = readings.readings
    assert isinstance(reading, SamRouteReading)
    assert reading.concept.refusal == refused
    if refused is None:
        assert reading.candidate is not None and reading.candidate.count == 2
    else:
        assert double.requests == [] and reading.candidate is None


def _french_reading(phrase: str) -> tuple[Any, SamRouteReading]:
    """A relative French row (7 -> 3) read with a concept made without the copy guard."""

    from types import SimpleNamespace

    from image_correction.sam_count_route import SamImageCount, english_concept

    text = "supprime 4 tasses"
    row = CountRouteRow(
        requirement_id="q1", kind="relative", text=text, entity="tasses", source_total=7
    )
    concept = english_concept(
        job_id="job-1",
        entity="tasses",
        languages=frozenset({"fr"}),
        client=ScriptedConcepts({"tasses": phrase}),
        vlm_identity_sha256=TRANSLATOR,
        owner_run_id="run-1",
        timeout_seconds=30.0,
        copy_max_distance=None,  # a reader that skipped the guard
    )

    def counted(image: str, count: int) -> SamImageCount:
        return SamImageCount(
            schema_version="sam-count-v1",
            rule=SAM_COUNT_RULE,
            image_sha256=image,
            phrase=phrase,
            status="counted",
            count=count,
            sam_response_sha256="f" * 64,
        )

    plan = SimpleNamespace(
        decision_candidate_sha256="c" * 64,
        visual=SimpleNamespace(provenance=SimpleNamespace(source_sha256="e" * 64)),
        relatives={"q1": text},
        texts={},
        bound={"q1": ("tasses",)},
        references={"q1": 7},
    )
    reading = SamRouteReading(row, IDENTITY, concept, counted("c" * 64, 3), counted("e" * 64, 7))
    return plan, reading


@pytest.mark.parametrize(
    ("phrase", "guard", "attests"),
    [
        ("tasses", 1, False),  # an untranslated copy: F4 re-applies the guard
        ("tassels", 1, False),
        ("tasses", None, True),  # a route qualified before the guard reads it as before
        ("cups", 1, True),
    ],
)
def test_f4_re_applies_the_copy_guard_to_a_sam_reading(
    phrase: str, guard: int | None, attests: bool
) -> None:
    from types import SimpleNamespace

    from image_correction.count_route_reading import CountRouteReadings

    plan, reading = _french_reading(phrase)
    coordinator = SimpleNamespace(_row_bound=CandidateCoordinator._row_bound)
    found = CandidateCoordinator._sam_observations(
        coordinator,  # type: ignore[arg-type]
        plan,  # type: ignore[arg-type]
        "job-1",
        CountRouteReadings((reading,)),
        sam_route(sam=QualifiedSam(IDENTITY, TRANSLATOR, guard)),
    )
    assert (found is not None) is attests
    if found is not None:
        assert (found["q1"].observed, found["q1"].source) == (3, 7)


# --- route agreement (sam + claude) ----------------------------------------------------------


@pytest.mark.asyncio
async def test_sam_and_claude_agreeing_attest_and_a_disagreement_keeps_g17(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    sam_agrees, _sam, _concepts = sam_reader(2)
    claude = counter(observed=2)
    reader = AgreementCountRouteReader((ClaudeCountRouteReader(claude), sam_agrees))
    store, final = await run_route(project_tmp, "agree", reader, agreement_route())
    assert_passed(store, final)
    assert len(claude.requests) == 1
    # Both counters read the same wrong total: no attestation (the claim needs 2).
    sam_wrong, _, _ = sam_reader(3)
    reader = AgreementCountRouteReader((ClaudeCountRouteReader(counter(observed=3)), sam_wrong))
    store, final = await run_route(project_tmp, "agree-wrong", reader, agreement_route())
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claude_count", "sam_count", "qualified"),
    [
        (2, 3, {}),  # SAM disagrees
        (3, 2, {}),  # Claude disagrees
        (2, 0, {}),  # SAM sees none
        (2, 2, {"member_readers": (("claude", "claude-api", "claude-other"),)}),
        (2, 2, {"sam": QualifiedSam(IDENTITY, "c" * 64, 1)}),
        (2, 2, {"agreement_members": ("claude",)}),
    ],
)
async def test_an_agreement_needs_both_qualified_members_to_read_the_total(
    project_tmp: Path,
    stored_source: dict[str, Any],
    claude_count: int,
    sam_count: int,
    qualified: dict[str, Any],
) -> None:
    sam_member, _sam, _concepts = sam_reader(sam_count)
    reader = AgreementCountRouteReader(
        (ClaudeCountRouteReader(counter(observed=claude_count)), sam_member)
    )
    store, final = await run_route(project_tmp, "agree-case", reader, agreement_route(**qualified))
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_member_refusal_stops_the_agreement(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    stored_source["allow_cloud"] = False
    sam_member, sam, _concepts = sam_reader(2)
    reader = AgreementCountRouteReader((ClaudeCountRouteReader(counter()), sam_member))
    store, final = await run_route(project_tmp, "agree-no-cloud", reader, agreement_route())
    assert_g17(store, final)
    # The Claude member refused first: SAM is never asked.
    assert sam.requests == []


def test_an_agreement_reader_takes_one_or_two_distinct_non_vlm_members() -> None:
    reader, _sam, _concepts = sam_reader()
    for members in ((), (reader, reader), (reader, reader, reader)):
        with pytest.raises(ValueError, match="distinct non-vlm"):
            AgreementCountRouteReader(members)
