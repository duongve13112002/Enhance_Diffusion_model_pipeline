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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import ENGLISH_SIGNATURES, with_english_request
from test_automatic_coordinator import automatic_settings
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_claude_count_attestation import (
    CANDIDATE_PNG,
    CANDIDATE_SHA256,
    CLAUDE,
    SOURCE_PNG,
    assert_passed,
    claude_route,
    counter,
    decodable,
    reasons,
    stored_source,
)
from test_correction_pipeline import image_payload
from test_count_attestation import SERVICE, assert_g17, count_plan, counted_result
from test_relative_count_method import APPLES, BASIS, apples, relative_result, stored_evidence
from test_sam_count_route import ScriptedConcepts, ScriptedSam, runtime, sam_document

from image_correction.candidate_coordinator import CandidateCoordinator, CandidateExecutionContext
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.count_observation import CountBound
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
    CountRouteReading,
    CountRouteReadings,
    CountRouteRow,
    SamCountRouteReader,
    SamRouteReading,
)
from image_correction.count_source import SAM_CROSS_CHECK
from image_correction.editor_contracts import ImageRole
from image_correction.language_fields import CountReading
from image_correction.sam_count_route import SAM_COUNT_RULE
from tests.support.field_readings import observe_count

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
        sam=QualifiedSam(IDENTITY, TRANSLATOR, frozenset({"en"})),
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
    source: dict[str, int] | None = None,
    phrase: str = "apples",
    identity: Any = IDENTITY,
    copy_max_distance: int | None = 1,
    fail: bool = False,
) -> tuple[SamCountRouteReader, ScriptedSam, ScriptedConcepts]:
    """The production reader over labelled SAM and concept-VLM doubles."""

    truth = {CANDIDATE_SHA256: {phrase: candidate}}
    truth.update({sha: {phrase: count} for sha, count in (source or {}).items()})
    double = ScriptedSam(identity, truth, fail=fail)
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
        verbatim_languages=frozenset({"en"}),
    )
    return reader, double, concepts


async def run_route(
    project_tmp: Path,
    job_id: str,
    reader: Any,
    qualification: QualifiedCountRoute,
    result: CorrectionPipelineResult | None = None,
    count_route: str | None = None,
    support_request: dict[str, Any] | None = None,
    method: str = "unverified",
    languages: tuple[str, ...] = ("en",),
    *,
    readings: dict[str, CountReading],
) -> tuple[Any, Any]:
    """One automatic job with ``reader`` as the configured count route's reader.

    ``languages`` are the planner tags the stored authorization carries (the plan is English).
    """

    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=lambda service: json.dumps(
            {
                "service": service,
                "support_request": with_english_request(
                    support_request or {"reviewed_plan": {"plan": count_plan()}},
                    languages,
                    readings=readings,
                ),
            }
        ).encode(),
        candidate_review_mode="automatic",
    )
    chosen = result or decodable(
        counted_result("j", model_reading=CountReading("total", 2, None, "single", False, "apples"))
    )

    def execute(ctx: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(chosen, ctx.job_id)

    settings = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=qualification,
        count_route=count_route or qualification.route_kind,
        relative_count_method=method,
        # A stored SAM source count serves only with its English-concept record (G2j).
        source_concept_basis=BASIS,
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
    # The plan is tagged English, so the concept is the entity text itself: no translator call.
    reader, sam, concepts = sam_reader()
    store, final = await run_route(
        project_tmp,
        "sam-total",
        reader,
        sam_route(),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_passed(store, final)
    assert len(concepts.calls) == 0 and len(sam.requests) == 1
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
        (
            "other_identity",
            {},
            {"sam": QualifiedSam(replace(IDENTITY, max_count=16), TRANSLATOR, frozenset({"en"}))},
        ),
        ("no_sam_identity", {}, {"sam": None}),
        # The qualification measured German only; the stored reading's planner tag is English.
        ("unmeasured_language", {}, {"language_sets": frozenset({frozenset({"de"})})}),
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
    store, final = await run_route(
        project_tmp,
        f"sam-{name}",
        reader,
        sam_route(**qualified),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    if name == "sam_failed":
        assert COUNT_ROUTE_CALL_FAILED in reasons(store, final)


FRENCH = {"languages": ("fr",), "language_sets": frozenset({frozenset({"fr"})})}


@pytest.mark.asyncio
async def test_a_converted_concept_attests_only_under_the_qualified_translator(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    # A French-tagged plan converts the concept (the translator is bound), so the control with
    # the qualified translator attests and the one with another translator keeps G17.
    for translator, attests in ((TRANSLATOR, True), ("c" * 64, False)):
        reader, _sam, concepts = sam_reader(phrase="fruit")
        languages = FRENCH["languages"]
        qualification = sam_route(
            sam=QualifiedSam(IDENTITY, translator, frozenset({"en"})),
            language_sets=FRENCH["language_sets"],
        )
        store, final = await run_route(
            project_tmp,
            f"sam-conv-{attests}",
            reader,
            qualification,
            languages=languages,
            readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
        )
        if attests:
            assert_passed(store, final)
            assert len(concepts.calls) == 1
        else:
            assert_g17(store, final)


def _row(entity: str, text: str, languages: tuple[str, ...] = ("en",)) -> CountRouteRow:
    return CountRouteRow(
        requirement_id="q1",
        kind="total",
        text=text,
        entity=entity,
        source_total=None,
        languages=languages,
    )


@pytest.mark.parametrize(
    ("entity", "text", "tag", "phrase", "refused"),
    [
        ("apples", "2 apples", "en", "apples", None),
        # The planner tagged this prompt French, so the concept is converted, not copied.
        ("pommes", "2 pommes", "fr", "apples", None),
        # The model decides the conversion, regardless of spelling similarity.
        ("tasses", "supprime 4 tasses", "fr", "tassels", None),
        ("huevos", "añade 2 huevos más", "es", "huevos", None),
    ],
)
def test_the_production_reader_executes_the_bound_model_concept(
    entity: str, text: str, tag: str, phrase: str, refused: str | None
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
        verbatim_languages=frozenset({"en"}),
    )
    row = _row(entity, text, (tag,))
    if refused is not None:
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
    # Test-only: the planner's checked reading of the French claim (remove four).
    planner_reading = CountReading("removed", 4, None, "single", True, "tasses")
    row = CountRouteRow(
        requirement_id="q1",
        kind="relative",
        text=text,
        entity="tasses",
        source_total=7,
        languages=("fr",),
        reading=planner_reading,
    )
    concept = english_concept(
        job_id="job-1",
        entity="tasses",
        languages=frozenset({"fr"}),
        client=ScriptedConcepts({"tasses": phrase}),
        vlm_identity_sha256=TRANSLATOR,
        owner_run_id="run-1",
        timeout_seconds=30.0,
        # a reader that skipped the guard
        verbatim_languages=frozenset({"en"}),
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
        readings={"q1": planner_reading},
        languages=("fr",),
    )
    reading = SamRouteReading(row, IDENTITY, concept, counted("c" * 64, 3), counted("e" * 64, 7))
    return plan, reading


@pytest.mark.parametrize(
    "phrase",
    [
        "tasses",
        "tassels",
        "cups",
    ],
)
def test_f4_keeps_bound_model_concepts_without_a_spelling_veto(
    phrase: str,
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
        sam_route(sam=QualifiedSam(IDENTITY, TRANSLATOR, frozenset({"en"}))),
    )
    assert found is not None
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
    store, final = await run_route(
        project_tmp,
        "agree",
        reader,
        agreement_route(),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_passed(store, final)
    assert len(claude.requests) == 1
    # Both counters read the same wrong total: no attestation (the claim needs 2).
    sam_wrong, _, _ = sam_reader(3)
    reader = AgreementCountRouteReader((ClaudeCountRouteReader(counter(observed=3)), sam_wrong))
    store, final = await run_route(
        project_tmp,
        "agree-wrong",
        reader,
        agreement_route(),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("claude_count", "sam_count", "qualified"),
    [
        (2, 3, {}),  # SAM disagrees
        (3, 2, {}),  # Claude disagrees
        (2, 0, {}),  # SAM sees none
        (2, 2, {"member_readers": (("claude", "claude-api", "claude-other"),)}),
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
    store, final = await run_route(
        project_tmp,
        "agree-case",
        reader,
        agreement_route(**qualified),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)


@dataclass
class ForgingAgreement:
    """A test-only agreement reader whose Claude member claims ``observed`` on every row.

    The reading's check keeps its SATISFIED status and its request and provenance binding,
    but its count is replaced after validation (the contract itself refuses a satisfied
    count that does not match), the way a forged or mis-judging reader would hand it over.
    """

    inner: AgreementCountRouteReader
    observed: int
    source: int | None = None  # a relative row's SOURCE count M, forged the same way

    @property
    def route_kind(self) -> str:
        return "agreement"

    async def read(self, **arguments: Any) -> CountRouteReadings:
        readings = await self.inner.read(**arguments)
        changed: list[Any] = []
        for item in readings.readings:
            if isinstance(item, CountRouteReading):
                count = observe_count(
                    item.row.text,
                    CountBound.EXACT if self.source is None else CountBound.RELATIVE,
                    2,
                    self.observed,
                    (item.row.entity,),
                    self.source,
                    reading=item.row.reading,
                )
                check = item.report.payload.checks[0].model_copy(update={"count": count})
                payload = item.report.payload.model_copy(update={"checks": (check,)})
                item = replace(item, report=item.report.model_copy(update={"payload": payload}))
            changed.append(item)
        return CountRouteReadings(tuple(changed), readings.refusal)


@pytest.mark.asyncio
@pytest.mark.parametrize("members", [("sam", "claude"), ("claude", "sam")])
@pytest.mark.parametrize(("claude_count", "attests"), [(2, True), (3, False), (1, False)])
async def test_an_agreement_needs_equal_observed_counts_of_two_satisfied_members(
    project_tmp: Path,
    stored_source: dict[str, Any],
    members: tuple[str, str],
    claude_count: int,
    attests: bool,
) -> None:
    # Opus 2c review F2. Both members' checks say SATISFIED, but the Claude member's count
    # reads ``claude_count`` where SAM counted 2: only the equality of the members' counts
    # refuses it. Whichever member is first, the other is checked by equality alone.
    sam_member, _sam, _concepts = sam_reader(2)
    inner = AgreementCountRouteReader((ClaudeCountRouteReader(counter()), sam_member))
    reader = ForgingAgreement(inner, claude_count)
    store, final = await run_route(
        project_tmp,
        f"agree-equal-{'-'.join(members)}-{claude_count}",
        reader,
        agreement_route(agreement_members=members),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    if attests:
        assert_passed(store, final)
    else:
        assert_g17(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize("claude_source", [3, 4])
async def test_an_agreement_on_a_relative_row_needs_equal_source_counts(
    project_tmp: Path, stored_source: dict[str, Any], claude_source: int
) -> None:
    # Opus 2c review F2, sibling form: a relative row's SOURCE counts must agree too. Both
    # members read 5 after "add two more" and say SATISFIED; SAM, the first member, reads
    # M = 3 (the stored count), the Claude member's forged reading reads ``claude_source``.
    # Only the equality of the SOURCE counts refuses 4 (the typed readings cannot, since the
    # change is not checked against the second member's M).
    result = decodable(relative_result(source=3, observed=5))
    visual = result.visual_report
    assert visual is not None
    source_sha = visual.provenance.source_sha256
    job_id = f"agree-relative-{claude_source}"
    request = {
        "reviewed_plan": {
            "plan": count_plan(text=APPLES),
            "provenance": {"source_sha256": source_sha},
        },
        "evidence": stored_evidence(apples(job_id, result)),
    }
    sam_member, _sam, _concepts = sam_reader(5, source={source_sha: 3})
    inner = AgreementCountRouteReader(
        (sam_member, ClaudeCountRouteReader(counter(source=3, observed=5)))
    )
    store, final = await run_route(
        project_tmp,
        job_id,
        ForgingAgreement(inner, 5, claude_source),
        agreement_route(agreement_members=("sam", "claude")),
        result,
        support_request=request,
        method=SAM_CROSS_CHECK,
        readings={"q1": CountReading("added", 2, None, "single", False, "apples")},
    )
    if claude_source == 3:
        assert_passed(store, final)
    else:
        assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_member_refusal_stops_the_agreement(
    project_tmp: Path, stored_source: dict[str, Any]
) -> None:
    stored_source["allow_cloud"] = False
    sam_member, sam, _concepts = sam_reader(2)
    reader = AgreementCountRouteReader((ClaudeCountRouteReader(counter()), sam_member))
    store, final = await run_route(
        project_tmp,
        "agree-no-cloud",
        reader,
        agreement_route(),
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    # The Claude member refused first: SAM is never asked.
    assert sam.requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route_name", ["sam", "agreement"])
async def test_a_report_of_another_route_kind_never_attests(
    project_tmp: Path, route_name: str
) -> None:
    # ATK-AUTH-06 (R-256): the suite's vlm qualification under a configured sam or agreement
    # route (reader composed) is not that route's attestation: G17, and no SAM request.
    from test_count_attestation import suite_route

    reader, sam, _concepts = sam_reader()
    composed = reader if route_name == "sam" else AgreementCountRouteReader((reader,))
    store, final = await run_route(
        project_tmp,
        f"kind-{route_name}",
        composed,
        suite_route(),
        count_route=route_name,
        readings={"q1": CountReading("total", 2, None, "single", False, "apples")},
    )
    assert_g17(store, final)
    assert sam.requests == []


@pytest.mark.parametrize(
    ("route_name", "qualification"),
    [("claude", claude_route()), ("sam", sam_route()), ("agreement", agreement_route())],
)
def test_every_attesting_reader_route_needs_its_reader_at_startup(
    project_tmp: Path, route_name: str, qualification: QualifiedCountRoute
) -> None:
    # Opus 2c review F4: a sam or agreement attest without its reader would silently never
    # attest; it is a setup error at construction, as it is for claude.
    store = job_store(project_tmp)
    routes = (route(SERVICE, lambda _ctx: None, lambda: None),)
    attest = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=qualification,
        count_route=route_name,
    )
    with pytest.raises(ValueError, match=f"count route {route_name} attests with a route reader"):
        CandidateCoordinator(store=store, routes=routes, settings=attest)
    # With its reader it composes; qualify_only (no attest) needs none.
    readers = {
        "claude": ClaudeCountRouteReader(counter()),  # type: ignore[arg-type]
        "sam": sam_reader()[0],
        "agreement": AgreementCountRouteReader((sam_reader()[0],)),
    }
    CandidateCoordinator(
        store=store, routes=routes, settings=attest, count_reader=readers[route_name]
    )
    qualify_only = automatic_settings(SERVICE, count_route=route_name)
    CandidateCoordinator(store=store, routes=routes, settings=qualify_only)


def test_an_agreement_reader_takes_one_or_two_distinct_non_vlm_members() -> None:
    reader, _sam, _concepts = sam_reader()
    for members in ((), (reader, reader), (reader, reader, reader)):
        with pytest.raises(ValueError, match="distinct non-vlm"):
            AgreementCountRouteReader(members)
