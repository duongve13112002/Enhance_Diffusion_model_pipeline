"""Decisions 304 and 305.3 (R-253, R-073): the configured relative COUNT method.

Method B (``sam_cross_check``, the production default) lets a relative COUNT row ("add two
more cups") pass only when an independent SAM count M of its one bound entity equals the
verifier's typed SOURCE count, M >= 1, and the candidate count is M + k. Method A
(``unverified``) adds no call and never passes it. CPU only: every SAM executor and VLM
transport here is a labelled double, and no model, GPU or provider is used.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from count_qualification_doubles import bound_settings, with_english_carrier
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from test_automatic_config import AUTOMATIC_PROFILES, ROOT
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_count_attestation import V06, assert_g17, count_plan, counted_result

import image_correction.correction_review_operator as operator_module
from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.automatic_review import AUTOMATIC_REVIEWER_ID
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    CandidateCoordinator,
    CandidateCoordinatorSettings,
    CandidateExecutionContext,
    candidate_settings_from_runtime,
)
from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.correction_jobs import CorrectionJobState
from image_correction.count_observation import (
    CountBound,
    cross_check_attests,
)
from image_correction.count_reading_carrier import CountReadingCarrier
from image_correction.count_removal import CountBinding
from image_correction.count_source import (
    COUNT_SOURCE_SCHEMA,
    SAM_CROSS_CHECK,
    UNVERIFIED,
    ConceptBasis,
    CountSourceRecord,
    count_source_references,
    folded,
    plan_relative_targets,
    relative_targets,
    reusable,
    run_count_sources,
    stored_count_source,
    stored_records,
)
from image_correction.count_source_counter import source_concept_basis
from image_correction.language_fields import CountReading
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.observation_verify import ObservationVerifyError
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    decode_reviewed_execution_authorization,
    runtime_config_sha256,
)
from image_correction.sam3_contracts import (
    SamCandidate,
    SamProvenance,
    SamQueryResult,
    SamResponse,
)
from image_correction.sam_count_route import concepts_for, verbatim_concept
from image_correction.support_assembly import SupportAssemblyEvidence
from image_correction.visual_composition import _count_fields
from image_correction.visual_verifier import (
    VerificationCountSource,
    VerificationRequirementInput,
    VisualVerificationRequest,
    shown_requirement_text,
)
from tests.support.count_model_context import (  # noqa: F401
    explicit_count_models,
    model_readings,
)
from tests.support.count_wire import typed_count_fields
from tests.support.field_readings import (
    application_change,
    fielded_binding,
    fielded_ledger,
    observe_count,
    relative_attested,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay
from tests.unit.test_automatic_mint import automatic_fixture, routes_of
from tests.unit.test_count_relative import (
    ADD_MORE,
    ADDED_TWO,
    CUPS,
    REMOVE,
    assemble_source,
    edit_request,
    source_reply,
)
from tests.unit.test_count_removal import count_plan as audit_count_plan
from tests.unit.test_count_removal import t1_ledger
from tests.unit.test_observation_verify import _observation_settings
from tests.unit.test_reviewed_fork import ROUTE, SAM, _planned_parent
from tests.unit.test_support_preview_operator import SamDouble
from tests.unit.test_visual_verifier import RecordingTransport, verifier

SERVICE = "route0"
DIGEST = "d" * 64
SOURCE = "e" * 64
SIDE = 8
APPLES = "add two more apples"
CPU_SAM = SamProvenance.model_validate(SAM.model_dump() | {"device": "cpu", "dtype": "float32"})


EN = frozenset({"en"})
TRANSLATOR = "9" * 64
# The planner states each claim's language (``language_fields: required``).
BASIS = ConceptBasis(TRANSLATOR, tags_required=True, verbatim_languages=EN)


class ConceptUse:
    """Labelled converter double: ``concepts_for`` over a scripted concept client (G2j).

    It is the real conversion (verbatim for exactly English, else one ``SAM_CONCEPT_EN_V01``
    call through the client double), so a record it builds carries the real provenance.
    """

    def __init__(self, replies: dict[str, Any] | None = None, *, job_id: str = "job-1") -> None:
        from contextlib import contextmanager

        from tests.unit.test_sam_count_route import ScriptedConcepts

        self.client = ScriptedConcepts(replies or {})
        self.job_id = job_id
        client = self.client

        @contextmanager
        def owned() -> Any:
            yield client

        self.factory = owned

    def __call__(self, keys: Any) -> Any:
        return concepts_for(
            keys,
            job_id=self.job_id,
            concept_client=self.factory,
            vlm_identity_sha256=TRANSLATOR,
            owner_run_id="count-source-concept.test",
            timeout_seconds=30.0,
            verbatim_languages=EN,
        )


def record(**changes: Any) -> CountSourceRecord:
    """A test-only stored SAM source count (counted, M = 3) of requirement q1.

    It holds the verbatim English concept of its entity text (the claim is read in English)
    unless the test passes its own ``concept`` (``None``: a record without one).
    """

    values: dict[str, Any] = {
        "schema_version": COUNT_SOURCE_SCHEMA,
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "requirement_id": "q1",
        "entity_text": "cups",
        "sam_provenance": SAM,
        "sam_response_sha256": DIGEST,
        "status": "counted",
        "count": 3,
        "reused": False,
        "elapsed_seconds": 0.5,
    } | changes
    if "concept" not in changes:
        values["concept"] = verbatim_concept(
            job_id=values["job_id"],
            entity=values["entity_text"],
            languages=EN,
            verbatim_languages=EN,
        )
    return CountSourceRecord.model_validate(values)


# --- configuration (decision 304) ------------------------------------------------------------


def _dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


TRACKED = sorted(
    {
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/external-sglang-qwen-image-2-1.example.yaml",
        "configs/external-vllm-omni-flux2-klein-9b.example.yaml",
        "configs/external-vllm-omni-flux2-klein.example.yaml",
        "configs/r1-c06-three-route-evaluation.example.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
        "configs/r1-private-flux-evaluation.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
        "configs/services/correction.example.yaml",
        *AUTOMATIC_PROFILES,
    }
)


@pytest.mark.parametrize("path", TRACKED)
def test_every_tracked_profile_declares_method_b(path: str) -> None:
    # Pre-mortem 4.2: production and example profiles keep the certain default.
    resolved = load_runtime_settings(path, ROOT)
    block = resolved.settings.count_verification
    assert block is not None
    assert (block.relative_count.method, block.relative_count.source_counter) == (
        "cross_check",
        "sam",
    )
    assert block.sam is not None and block.sam.max_count == 127
    assert candidate_settings_from_runtime(resolved).relative_count_method == SAM_CROSS_CHECK


def test_every_profile_declaring_a_method_is_checked() -> None:
    # Git-ignored ``*.local.yaml`` measurement variants may choose method A (decision 304).
    declared = {
        path.relative_to(ROOT).as_posix()
        for path in tracked_configs(ROOT, "*.yaml")
        if not path.name.endswith(".local.yaml")
        and not is_partial_overlay(path.relative_to(ROOT).as_posix())
        and "method: cross_check" in path.read_text(encoding="utf-8")
    }
    assert declared == set(TRACKED)


def test_the_method_is_required_never_a_hidden_default() -> None:
    # Pre-mortem 4.1: a profile without the key is refused, not given a source default.
    payload = _dev_payload()
    del payload["count_verification"]["relative_count"]
    with pytest.raises(ValidationError, match="relative_count"):
        RuntimeSettings.model_validate(payload)
    payload = _dev_payload()
    del payload["count_verification"]["relative_count"]["source_counter"]
    with pytest.raises(ValidationError, match="source_counter belongs exactly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "value",
    [
        {"method": ""},
        {"method": "sam_cross_check"},
        {"method": "SAM_CROSS_CHECK"},
        {"method": None},
        {"method": True},
        {"method": "unverified", "source_counter": "sam"},
        # ``gemini`` is a valid source counter since decision 555 (1A part A); only another
        # spelling of it is unknown here (the inconsistent ``gemini`` choices are refused in
        # test_vlm_gaps_1a_count).
        {"method": "cross_check", "source_counter": "GEMINI"},
        {"method": "cross_check", "source_counter": "vlm"},
    ],
)
def test_an_unknown_method_is_refused_by_the_config(value: Any) -> None:
    # The last row (ATK-QUANT-06, decision 317(3)): the source counter equals the route.
    payload = _dev_payload()
    payload["count_verification"]["relative_count"] = value
    with pytest.raises(ValidationError, match="relative_count"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", [UNVERIFIED, SAM_CROSS_CHECK])
def test_a_method_override_reaches_the_coordinator(value: str) -> None:
    payload = _dev_payload()
    if value == UNVERIFIED:
        payload["count_verification"]["relative_count"] = {"method": "unverified"}
        del payload["count_verification"]["sam"]
        payload["count_verification"]["local_vlm"] = None  # decision 659: no local call remains
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )
    assert candidate_settings_from_runtime(resolved).relative_count_method == value


@pytest.mark.parametrize("value", ["", "always", "SAM_CROSS_CHECK", None])
def test_the_coordinator_refuses_an_unknown_method(value: Any) -> None:
    with pytest.raises(ValueError, match="relative count method is invalid"):
        automatic_settings(SERVICE, relative_count_method=value)


def test_the_coordinator_method_has_no_default() -> None:
    # Since 347b63ee the method is required: a coordinator built without the runtime mapping
    # is refused rather than given a hidden default; the source counter defaults to none.
    fields = CandidateCoordinatorSettings.__dataclass_fields__
    assert fields["relative_count_method"].default is dataclasses.MISSING
    # G9b: the count route and the editor-placed enforcement are profile values too.
    assert fields["count_route"].default is dataclasses.MISSING
    assert fields["editor_placed_count"].default is dataclasses.MISSING
    assert fields["source_counter"].default is None


# --- the cross-check (decision 304, pre-mortem 2.x) -------------------------------------------


VALUES = st.one_of(st.none(), st.booleans(), st.integers(-3, 12), st.just(COUNT_VALUE_MAX))


@given(reference=VALUES, source=VALUES, observed=VALUES, change=VALUES)
def test_property_b_passes_only_when_both_counts_agree_and_c_is_m_plus_k(
    reference: Any, source: Any, observed: Any, change: Any
) -> None:
    attests = cross_check_attests(reference, source, observed, change)
    typed = all(type(value) is int for value in (reference, source, observed, change))
    expected = (
        typed
        and reference == source >= 1
        and change != 0
        and 1 <= source + change <= COUNT_VALUE_MAX
        and observed == source + change
    )
    assert attests is expected


TEXTS = (
    ADD_MORE,
    "add three more cups",
    "add 2 more cups",
    "remove one of the cups",
    "add a couple more cups",
    "add a few more cups",
    "add several more cups",
    "add more cups",
    "add two more mugs",
)
SMALL = st.one_of(st.none(), st.integers(0, 8))


@given(
    text=st.sampled_from(TEXTS),
    requested=SMALL,
    observed=SMALL,
    source=SMALL,
    reference=SMALL,
    merged=st.sampled_from((None, -2)),
)
def test_property_method_a_never_passes_and_b_needs_the_sam_m(
    text: str,
    requested: int | None,
    observed: int | None,
    source: int | None,
    reference: int | None,
    merged: int | None,
) -> None:
    # Pre-mortem 2.5: method A never passes, whatever the reading and the reference.
    observation = observe_count(
        text, CountBound.RELATIVE, requested, observed, CUPS, source, reading=ADDED_TWO
    )
    binding = CountBinding(CUPS, True, merged_change=merged, fields=True, reading=ADDED_TWO)
    assert relative_attested(UNVERIFIED, text, observation, binding, reference) is False
    passed = relative_attested(SAM_CROSS_CHECK, text, observation, binding, reference)
    if passed:
        change = application_change(text, CUPS, reading=ADDED_TWO)
        assert merged is None and change is not None and observation.typed
        assert reference == observation.source and reference is not None and reference >= 1
        assert observation.observed == reference + change


@pytest.mark.parametrize(
    ("case", "text", "source", "observed", "reference", "passes", "reading"),
    [
        ("agree", ADD_MORE, 3, 5, 3, True, ADDED_TWO),
        # Pre-mortem 2.1: the verifier and SAM disagree on M.
        ("sam_says_four", ADD_MORE, 3, 5, 4, False, ADDED_TWO),
        ("verifier_says_four", ADD_MORE, 4, 6, 3, False, ADDED_TWO),
        # Pre-mortem 2.6: C = M + k exactly; M - k, M + k - 1 and M + k + 1 refuse.
        ("c_is_m_plus_k_minus_one", ADD_MORE, 3, 4, 3, False, ADDED_TWO),
        ("c_is_m_plus_k_plus_one", ADD_MORE, 3, 6, 3, False, ADDED_TWO),
        ("c_is_m_minus_k", ADD_MORE, 3, 1, 3, False, ADDED_TWO),
        # Pre-mortem 2.3: SAM found none; M = 0 never attests "more".
        ("sam_found_none", ADD_MORE, 0, 2, 0, False, ADDED_TWO),
        ("no_reference", ADD_MORE, 3, 5, None, False, ADDED_TWO),
        # Pre-mortem 2.2: no typed k.
        ("a_couple", "add a couple more cups", 3, 5, 3, False, None),
        ("a_few", "add a few more cups", 3, 5, 3, False, None),
        ("several", "add several more cups", 3, 5, 3, False, None),
        ("more", "add more cups", 3, 4, 3, False, None),
        ("another_entity", "add two more mugs", 3, 5, 3, False, None),
    ],
)
def test_a_relative_reading_attests_only_the_typed_cross_checked_target(
    case: str,
    text: str,
    source: int,
    observed: int,
    reference: int | None,
    passes: bool,
    reading: CountReading | None,
) -> None:
    observation = observe_count(
        text, CountBound.RELATIVE, 2, observed, CUPS, source, reading=reading
    )
    binding = CountBinding(CUPS, True, fields=True, reading=reading)
    assert relative_attested(SAM_CROSS_CHECK, text, observation, binding, reference) is passes, case
    assert relative_attested(UNVERIFIED, text, observation, binding, reference) is False


def test_a_total_or_missing_reading_never_attests_a_relative_count() -> None:
    total = observe_count(
        "5 cups",
        CountBound.EXACT,
        5,
        5,
        CUPS,
        reading=CountReading("total", 5, None, "single", False, "cups"),
    )
    assert total.typed
    binding = CountBinding(CUPS, True, fields=True, reading=ADDED_TWO)
    assert relative_attested(SAM_CROSS_CHECK, ADD_MORE, total, binding, 3) is False
    assert relative_attested(SAM_CROSS_CHECK, ADD_MORE, None, binding, 3) is False


# --- the stored record ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"count": 0},
        {"count": None},
        {"status": "not_detected", "count": 1},
        {"status": "over_limit"},
        {"status": "sam_failed", "count": None},
        {"status": "sam_failed", "count": None, "sam_provenance": None},
        {"status": "sam_unavailable", "count": None, "sam_provenance": None},
        {"status": "provenance_mismatch", "count": None, "sam_response_sha256": None},
        {"sam_provenance": None},
        {"sam_response_sha256": None},
        {"status": "review_required", "count": None, "reused": True},
        {"entity_text": "   "},
        {"entity_text": ""},
        {"elapsed_seconds": float("inf")},
        {"elapsed_seconds": float("nan")},
        {"elapsed_seconds": -0.1},
        {"elapsed_seconds": "1.0"},
        {"count": True},
        {"count": COUNT_VALUE_MAX + 1},
        {"reused": 1},
        {"schema_version": "count-source-v2"},
        {"job_id": "Job 1"},
        {"source_sha256": "E" * 64},
        {"status": "counted_by_vlm"},
        {"extra": 1},
    ],
)
def test_a_count_record_is_closed_and_coherent(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        record(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"status": "not_detected", "count": 0},
        {"status": "not_detected", "count": 0, "reused": True},
        {"status": "over_limit", "count": None},
        {"status": "resource_limited", "count": None},
        {"status": "provenance_mismatch", "count": None, "sam_provenance": None},
        {
            "status": "sam_failed",
            "count": None,
            "sam_provenance": None,
            "sam_response_sha256": None,
        },
    ],
)
def test_every_coherent_outcome_is_a_record(changes: dict[str, Any]) -> None:
    assert record(**changes).status == changes.get("status", "counted")


# --- the SAM source count ---------------------------------------------------------------------


def _candidate(query_id: str, index: int, candidate_id: str | None = None) -> SamCandidate:
    image = Image.new("L", (SIDE, SIDE), 0)
    image.putpixel((index % SIDE, (index // SIDE) % SIDE), 255)
    mask = validate_mask_png(encode_binary_mask(image), width=SIDE, height=SIDE)
    return SamCandidate(
        candidate_id=candidate_id or f"c-{index}",
        query_id=query_id,
        score=0.9,
        box=mask.box,
        area_pixels=mask.area_pixels,
        mask_png_base64=base64.b64encode(mask.png).decode(),
        mask_sha256=mask.sha256,
    )


class ScriptedSam:
    """Labelled SAM executor double: answers each query from a scripted outcome."""

    def __init__(
        self,
        *outcomes: tuple[str, int],
        provenance: SamProvenance = SAM,
        fail: bool = False,
        duplicate: bool = False,
        reply: Any = None,
        on_call: Any = None,
    ) -> None:
        self.outcomes = outcomes
        self.provenance = provenance
        self.fail = fail
        self.duplicate = duplicate
        self.reply = reply
        self.on_call = on_call
        self.requests: list[Any] = []
        self.timeouts: list[float] = []

    def segment(self, work_item: Any, *, timeout_seconds: float) -> Any:
        self.requests.append(work_item.request)
        self.timeouts.append(timeout_seconds)
        if self.on_call is not None:
            self.on_call()
        if self.fail:
            raise RuntimeError("labelled injected SAM failure")
        if self.reply is not None:
            return self.reply(work_item.request)
        results = []
        for query, (status, count) in zip(work_item.request.queries, self.outcomes, strict=True):
            candidates = tuple(
                _candidate(query.query_id, index, "c-0" if self.duplicate else None)
                for index in range(count)
            )
            results.append(
                SamQueryResult(query_id=query.query_id, status=status, candidates=candidates)
            )
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(results),
            provenance=self.provenance,
        )


class Clock:
    """Labelled monotonic clock double."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def count(
    executor: Any,
    targets: tuple[tuple[str, str], ...] = (("q1", "cups"),),
    *,
    clock: Clock | None = None,
    **changes: Any,
) -> tuple[CountSourceRecord, ...]:
    clock = clock or Clock()
    values: dict[str, Any] = {
        "targets": targets,
        "job_id": "job-1",
        "request_digest": "f" * 64,
        "source_image_id": "source-1",
        "source_sha256": SOURCE,
        "source_bytes": b"labelled-source",
        "width": SIDE,
        "height": SIDE,
        "expected_provenance": SAM,
        "executor": executor,
        "max_plural_candidates": 4,
        "timeout_seconds": 30.0,
        "deadline_monotonic": clock.now + 60.0,
        "languages": EN,
        "basis": BASIS,
        "convert": ConceptUse(),
        "monotonic": clock,
    }
    return run_count_sources(**(values | changes))


def outcome(item: CountSourceRecord) -> tuple[str, int | None]:
    return item.status, item.count


def test_one_batched_request_counts_every_target() -> None:
    sam = ScriptedSam(("detected", 3), ("not_detected", 0))
    records = count(sam, (("q1", "cups"), ("q2", "saucers")))
    assert [outcome(item) for item in records] == [("counted", 3), ("not_detected", 0)]
    (request,) = sam.requests
    assert request.request_id == "count-source-" + "f" * 24
    assert [(query.query_id, query.text) for query in request.queries] == [
        ("count-source-0", "cups"),
        ("count-source-1", "saucers"),
    ]
    # The configured cap plus one, so one extra detection proves an over-cap.
    assert {(query.selection, query.max_candidates) for query in request.queries} == {("all", 5)}
    assert request.image_sha256 == SOURCE and request.timeout_seconds == 30.0
    for item in records:
        assert item.sam_provenance == SAM and item.sam_response_sha256 is not None
        assert item.reused is False and item.job_id == "job-1"


@pytest.mark.parametrize(
    ("scripted", "expected"),
    [
        (("detected", 4), ("counted", 4)),
        (("detected", 5), ("over_limit", None)),
        (("review_required", 2), ("review_required", None)),
        (("resource_limited", 0), ("resource_limited", None)),
        (("not_detected", 0), ("not_detected", 0)),
    ],
)
def test_every_sam_outcome_is_recorded_and_only_a_clean_detection_counts(
    scripted: tuple[str, int], expected: tuple[str, int | None]
) -> None:
    (item,) = count(ScriptedSam(scripted))
    assert outcome(item) == expected
    assert item.sam_provenance == SAM


def test_the_protocol_cap_bounds_the_query_and_a_cap_detection_counts() -> None:
    sam = ScriptedSam(("detected", 128))
    (item,) = count(sam, max_plural_candidates=128)
    assert sam.requests[0].queries[0].max_candidates == 128
    assert outcome(item) == ("counted", 128)


def test_duplicate_candidate_ids_are_doubt() -> None:
    (item,) = count(ScriptedSam(("detected", 2), duplicate=True))
    assert outcome(item) == ("review_required", None)


def _reply(change: dict[str, Any]) -> Any:
    def build(request: Any) -> Any:
        values: dict[str, Any] = {
            "request_id": request.request_id,
            "image_id": request.image_id,
            "results": (
                SamQueryResult(
                    query_id="count-source-0",
                    status="detected",
                    candidates=(_candidate("count-source-0", 0),),
                ),
            ),
            "provenance": SAM,
        }
        values |= change
        if "not_a_response" in change:
            return {"request_id": request.request_id}
        return SamResponse(**values)

    return build


@pytest.mark.parametrize(
    "change",
    [
        {"request_id": "count-source-other"},
        {"image_id": "source-2"},
        {"results": (SamQueryResult(query_id="count-source-9", status="not_detected"),)},
        {"results": ()},
        {"not_a_response": True},
    ],
)
def test_a_response_bound_to_another_request_is_a_failed_count(change: dict[str, Any]) -> None:
    (item,) = count(ScriptedSam(reply=_reply(change)))
    assert outcome(item) == ("sam_failed", None)
    assert item.sam_provenance is None and item.sam_response_sha256 is None


def test_a_raising_or_late_call_is_a_failed_count() -> None:
    (failed,) = count(ScriptedSam(fail=True))
    assert outcome(failed) == ("sam_failed", None)
    clock = Clock()

    def late() -> None:
        clock.now += 61.0

    (item,) = count(ScriptedSam(("detected", 3), on_call=late), clock=clock)
    assert outcome(item) == ("sam_failed", None) and item.elapsed_seconds == 61.0


def test_another_sam_build_is_a_provenance_mismatch() -> None:
    # Pre-mortem 1.4: another device or precision never counts for the pinned SAM.
    (item,) = count(ScriptedSam(("detected", 3), provenance=CPU_SAM))
    assert outcome(item) == ("provenance_mismatch", None)
    assert item.sam_provenance is None and item.sam_response_sha256 is not None


@pytest.mark.parametrize(
    "changes",
    [
        {"expected_provenance": None},
        {"executor": None},
        {"deadline_monotonic": 100.0},
        {"timeout_seconds": 0.0},
    ],
)
def test_no_pinned_sam_or_no_time_left_is_unavailable_without_a_call(
    changes: dict[str, Any],
) -> None:
    sam = ScriptedSam(("detected", 3))
    if changes.get("executor", sam) is None:
        (item,) = count(None, **{k: v for k, v in changes.items() if k != "executor"})
    else:
        (item,) = count(sam, **changes)
    assert outcome(item) == ("sam_unavailable", None)
    assert sam.requests == []


def test_the_call_never_outlives_the_job_deadline() -> None:
    sam = ScriptedSam(("detected", 3))
    count(sam, deadline_monotonic=100.0 + 7.5)
    assert sam.requests[0].timeout_seconds == 7.5 and sam.timeouts == [7.5]


@pytest.mark.parametrize("cap", [0, -1, True])
def test_an_invalid_cap_is_a_setup_error(cap: Any) -> None:
    with pytest.raises(ValueError, match="plural candidate cap"):
        count(ScriptedSam(("detected", 3)), max_plural_candidates=cap)


def test_no_target_makes_no_call_and_too_many_targets_refuse() -> None:
    sam = ScriptedSam()
    assert count(sam, ()) == () and sam.requests == []
    targets = tuple((f"q{index}", "cups") for index in range(65))
    with pytest.raises(ValueError, match="too many relative COUNT"):
        count(sam, targets)


# --- key reuse (decision 305.3) ---------------------------------------------------------------


def test_an_equal_key_reuses_the_earlier_count_without_a_call() -> None:
    sam = ScriptedSam(("detected", 9))
    earlier = record(job_id="job-1", entity_text="CUPS")
    (item,) = count(sam, prior=(earlier, record(requirement_id="q2")))
    assert sam.requests == []
    assert (item.reused, item.count, item.sam_response_sha256) == (True, 3, DIGEST)
    assert item.elapsed_seconds == 0.0
    missed = record(status="not_detected", count=0)
    (again,) = count(sam, prior=(missed,))
    assert (again.reused, again.status) == (True, "not_detected")


@pytest.mark.parametrize(
    ("name", "earlier"),
    [
        ("another_job", {"job_id": "job-2"}),
        ("another_source", {"source_sha256": "a" * 64}),
        ("another_requirement", {"requirement_id": "q2"}),
        # Pre-mortem 2.4: a narrower entity is not the same count.
        ("narrower_entity", {"entity_text": "red cups"}),
        ("singular_entity", {"entity_text": "cup"}),
        # Pre-mortem 1.4: another device or precision of SAM.
        ("another_sam_build", {"sam_provenance": CPU_SAM}),
        (
            "a_failure",
            {
                "status": "sam_failed",
                "count": None,
                "sam_provenance": None,
                "sam_response_sha256": None,
            },
        ),
        ("an_over_cap", {"status": "over_limit", "count": None}),
    ],
)
def test_any_other_key_asks_sam_again(name: str, earlier: dict[str, Any]) -> None:
    sam = ScriptedSam(("detected", 2))
    (item,) = count(sam, prior=(record(**earlier),))
    assert len(sam.requests) == 1, name
    assert (item.reused, item.count) == (False, 2), name


def test_two_disagreeing_earlier_counts_ask_sam_again() -> None:
    sam = ScriptedSam(("detected", 2))
    (item,) = count(sam, prior=(record(count=3), record(count=4)))
    assert len(sam.requests) == 1 and (item.reused, item.count) == (False, 2)
    (agreed,) = count(sam, prior=(record(count=3), record(count=3)))
    assert (agreed.reused, agreed.count) == (True, 3) and len(sam.requests) == 1


def test_only_the_unanswered_targets_are_asked() -> None:
    sam = ScriptedSam(("detected", 2))
    records = count(sam, (("q1", "cups"), ("q2", "saucers")), prior=(record(),))
    assert [(item.requirement_id, item.reused, item.count) for item in records] == [
        ("q1", True, 3),
        ("q2", False, 2),
    ]
    assert [query.text for query in sam.requests[0].queries] == ["saucers"]


KEY = st.fixed_dictionaries(
    {
        "job_id": st.sampled_from(("job-1", "job-2")),
        "source_sha256": st.sampled_from((SOURCE, "a" * 64)),
        "requirement_id": st.sampled_from(("q1", "q2")),
        # The third text is fullwidth "CUPS", which NFKC folds to "cups".
        "entity_text": st.sampled_from(
            ("cups", "Cups", "\uff23\uff35\uff30\uff33", "red cups", "cup")
        ),
    }
)


@given(
    stored=KEY,
    asked=KEY,
    provenance=st.sampled_from((SAM, CPU_SAM, None)),
    status=st.sampled_from(("counted", "not_detected", "over_limit")),
)
def test_property_a_record_is_reused_only_for_its_whole_key(
    stored: dict[str, str], asked: dict[str, str], provenance: Any, status: str
) -> None:
    # Pre-mortem 1.3: every key part must be equal (the entity text after NFKC casefold).
    count_value = {"counted": 3, "not_detected": 0, "over_limit": None}[status]
    earlier = record(**stored, status=status, count=count_value)
    expected = (
        provenance == SAM
        and status != "over_limit"
        and all(stored[key] == asked[key] for key in ("job_id", "source_sha256", "requirement_id"))
        and folded(stored["entity_text"]) == folded(asked["entity_text"])
    )
    assert (
        reusable(earlier, provenance=provenance, languages=EN, verbatim_languages=EN, **asked)
        is expected
    )


# --- F1: the verification lift ----------------------------------------------------------------


RELATIVE_ROW = (("q1", ADD_MORE, True, True, RequirementKind.COUNT),)


def relative_reply(**fields: Any) -> dict[str, Any]:
    return source_reply(requirement=ADD_MORE, counted=5) | (
        {"r0": typed_count_fields(source_reply(requirement=ADD_MORE, counted=5)["r0"] | fields)}
    )


def lifted(reply: dict[str, Any], references: Any, **changes: Any) -> str:
    (check,) = assemble_source(
        reply,
        requirements=RELATIVE_ROW,
        count_source_references=references,
        count_readings={"q1": CountReading("added", 2, None, "single", False, "cups")},
        **changes,
    )["checks"]
    return str(check["status"])


def test_the_sam_count_lifts_only_an_agreeing_typed_relative_row() -> None:
    assert lifted(relative_reply(), {"q1": 3}) == "satisfied"
    # F-A4-1 baseline: without a reference the row stays unverifiable.
    assert lifted(relative_reply(), None) == "unverifiable"
    assert lifted(relative_reply(), {}) == "unverifiable"
    # Pre-mortem 2.1 and 2.6.
    assert lifted(relative_reply(), {"q1": 4}) == "unverifiable"
    # Decision 940: the application compares the count with M + change, so a miss is violated.
    assert lifted(relative_reply(counted=4), {"q1": 3}) == "violated"
    assert lifted(relative_reply(counted=6), {"q1": 3}) == "violated"
    assert lifted(relative_reply(source_counted="unknown"), {"q1": 3}) == "unverifiable"
    # Pre-mortem 2.3: SAM M = 0 never lifts.
    assert lifted(relative_reply(source_counted=0, counted=2), {"q1": 0}) == "unverifiable"


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"counted": 2}, "violated"),
        ({"count_status": "cannot count"}, "unverifiable"),
        ({"source_count_status": "cannot count"}, "unverifiable"),
    ],
)
def test_a_lift_never_turns_a_refusal_into_a_pass(fields: dict[str, Any], status: str) -> None:
    assert lifted(relative_reply(**fields), {"q1": 3}) == status


@pytest.mark.parametrize(
    ("rows", "references", "changes", "reading"),
    [
        (RELATIVE_ROW, {"q9": 3}, {}, CountReading("added", 2, None, "single", False, "cups")),
        # A T2 removal row keeps its own stored-selection check.
        (
            (("q1", REMOVE, True, True, RequirementKind.ATTRIBUTE),),
            {"q1": 3},
            {},
            CountReading("removed", 1, None, "single", False, "cups"),
        ),
        # A merged removal member reads the plan's summed change, never a SAM M.
        (
            RELATIVE_ROW,
            {"q1": 3},
            {"count_merged_changes": {"q1": -3}},
            CountReading("added", 2, None, "single", False, "cups"),
        ),
        (
            RELATIVE_ROW,
            {"q1": 3},
            {"count_sources": frozenset()},
            CountReading("added", 2, None, "single", False, "cups"),
        ),
    ],
)
def test_a_reference_for_anything_but_a_relative_count_row_is_refused(
    rows: Any, references: dict[str, int], changes: dict[str, Any], reading: CountReading
) -> None:
    reply = relative_reply() if rows is RELATIVE_ROW else source_reply()
    with pytest.raises(ObservationVerifyError):
        assemble_source(
            reply,
            requirements=rows,
            count_source_references=references,
            count_readings={"q1": reading},
            **changes,
        )


def relative_input(**changes: Any) -> VerificationRequirementInput:
    values: dict[str, Any] = {
        "requirement_id": "q1",
        "kind": RequirementKind.COUNT,
        "text": ADD_MORE,
        "mandatory": True,
        **_count_fields(
            {
                "q1": fielded_binding(
                    CountBinding(CUPS, True, fields=True, reading=ADDED_TWO), ADD_MORE
                )
            },
            {"q1": ADD_MORE},
            "q1",
            ADD_MORE,
        ),
    }
    return VerificationRequirementInput(**(values | changes))


def with_references(request: VisualVerificationRequest, *pairs: tuple[str, int]) -> Any:
    values = {name: getattr(request, name) for name in VisualVerificationRequest.model_fields}
    references = tuple(
        VerificationCountSource(requirement_id=key, count=value) for key, value in pairs
    )
    return VisualVerificationRequest(**(values | {"count_source_references": references}))


def test_the_request_names_a_reference_once_and_only_for_a_relative_row() -> None:
    base = edit_request(relative_input())
    assert with_references(base, ("q1", 3)).count_source_references[0].count == 3
    t2 = edit_request(
        relative_input(kind=RequirementKind.ATTRIBUTE, text=REMOVE, count_text=REMOVE)
    )
    # A merged removal member is a T2 row; the input contract refuses it on a COUNT row.
    with pytest.raises(ValidationError, match="count_merged_change"):
        relative_input(count_merged_change=-3)
    for request, pairs in (
        (base, (("q1", 3), ("q1", 3))),
        (base, (("q9", 3),)),
        (t2, (("q1", 3),)),
    ):
        with pytest.raises(ValidationError, match="SAM source count"):
            with_references(request, *pairs)
    with pytest.raises(ValidationError):
        VerificationCountSource(requirement_id="q1", count=0)


def test_an_empty_reference_list_stays_off_the_wire() -> None:
    request = edit_request(relative_input())
    assert "count_source_references" not in request.model_dump()
    assert "count_source_references" in with_references(request, ("q1", 3)).model_dump()


async def _live(request: VisualVerificationRequest) -> tuple[Any, Any]:
    reply = relative_reply()
    reply["r0"]["requirement"] = shown_requirement_text(request.requirements[0])
    reply["p0"] = {
        "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
        "evidence": "Identity and background are unchanged.",
        "answer": "yes - still the same",
    }
    transport = RecordingTransport(json.dumps(reply))
    report = await verifier(transport, settings=_observation_settings()).verify_live(request)
    (call,) = transport.calls
    return report, call


@pytest.mark.asyncio
async def test_the_reference_is_out_of_band_and_lifts_the_live_row() -> None:
    plain = edit_request(relative_input())
    referenced = with_references(plain, ("q1", 3))
    plain_report, plain_call = await _live(plain)
    report, call = await _live(referenced)
    # The prompt bytes are identical: the verifier never sees the SAM count.
    assert (call.system_text, call.user_text) == (plain_call.system_text, plain_call.user_text)
    assert call.response_schema == plain_call.response_schema
    assert plain_report.payload.checks[0].status is RequirementStatus.UNVERIFIABLE
    (check,) = report.payload.checks
    assert check.status is RequirementStatus.SATISFIED
    assert check.count is not None and (check.count.source, check.count.observed) == (3, 5)


# --- F4: the final count ------------------------------------------------------------------------


def stored_evidence(*records: CountSourceRecord, **changes: Any) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "reviewed_by": AUTOMATIC_REVIEWER_ID,
        "source_sha256": records[0].source_sha256 if records else SOURCE,
        "count_sources": [item.model_dump(mode="json") for item in records],
        "count_languages": ["en"],
    }
    return evidence | changes


def relative_result(*, source: int = 3, observed: int = 5, provenance: Any = None) -> Any:
    reading = observe_count(
        APPLES,
        CountBound.RELATIVE,
        2,
        observed,
        ("apples",),
        source,
        reading=CountReading("added", 2, None, "single", False, "apples"),
    )
    return counted_result(
        "j", count=reading, provenance=V06 if provenance is None else provenance, model_reading=None
    )


def visual_source(result: Any) -> str:
    return str(result.visual_report.provenance.source_sha256)


async def run_b(
    project_tmp: Path,
    job_id: str,
    result: Any,
    evidence: Any,
    *,
    method: str = SAM_CROSS_CHECK,
    plan_source: str | None = None,
    plan: dict[str, Any] | None = None,
) -> tuple[Any, Any]:
    """The count-attestation run with the relative method and a provenance-bound plan."""

    chosen_plan = plan or count_plan(text=APPLES)
    request = {
        "reviewed_plan": {
            "plan": chosen_plan,
            "provenance": {"source_sha256": plan_source or visual_source(result)},
        },
        "evidence": with_english_carrier(
            evidence,
            chosen_plan,
            ("en",),
            readings={"q1": CountReading("added", 2, None, "single", False, "apples")},
        ),
    }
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

    def execute(ctx: CandidateExecutionContext) -> Any:
        return _with_job(result, ctx.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=automatic_settings(
            SERVICE,
            automatic_count_pass="count_verified",
            relative_count_method=method,
            source_concept_basis=BASIS,
        ),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


def apples(job_id: str, result: Any, **changes: Any) -> CountSourceRecord:
    return record(
        **(
            {"job_id": job_id, "source_sha256": visual_source(result), "entity_text": "apples"}
            | changes
        )
    )


@pytest.mark.asyncio
# The third entity is fullwidth "APPLES", which NFKC folds to "apples".
@pytest.mark.parametrize("entity", ["apples", "Apples", "\uff21\uff30\uff30\uff2c\uff25\uff33"])
async def test_method_b_attests_the_cross_checked_relative_count(
    project_tmp: Path, entity: str
) -> None:
    result = relative_result()
    job_id = "f4-b-pass"
    evidence = stored_evidence(apples(job_id, result, entity_text=entity))
    store, final = await run_b(project_tmp, job_id, result, evidence)
    assert final.state is CorrectionJobState.COMPLETED
    record_ = disposition(store, final.job_id)
    assert record_["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record_["reason_codes"]


def _doubt(name: str, job_id: str) -> tuple[Any, Any, dict[str, Any]]:
    result = relative_result()
    good = apples(job_id, result)
    other_source = "a" * 64
    doubts: dict[str, tuple[Any, Any, dict[str, Any]]] = {
        # Pre-mortem 2.5: method A never attests, even with a matching stored count.
        "method_a": (result, stored_evidence(good), {"method": UNVERIFIED}),
        "no_record": (result, stored_evidence(), {}),
        "no_evidence": (result, None, {}),
        # Pre-mortem 2.1: SAM and the verifier disagree on M.
        "sam_disagrees": (result, stored_evidence(apples(job_id, result, count=4)), {}),
        # Pre-mortem 2.6: C is M + k - 1 or M + k + 1.
        "c_short": (relative_result(observed=4), stored_evidence(good), {}),
        "c_over": (relative_result(observed=6), stored_evidence(good), {}),
        "another_job": (result, stored_evidence(apples("f4-other", result)), {}),
        "another_source": (
            result,
            stored_evidence(apples(job_id, result, source_sha256=other_source)),
            {},
        ),
        # The reviewed source differs from the one the verifier compared.
        "plan_source_differs": (
            result,
            stored_evidence(apples(job_id, result, source_sha256=other_source)),
            {"plan_source": other_source},
        ),
        "a_persons_evidence": (result, stored_evidence(good, reviewed_by="operator-1"), {}),
        "evidence_source_differs": (
            result,
            stored_evidence(good, source_sha256=other_source),
            {},
        ),
        # Only a call that asked the SOURCE count carries a relative reading.
        "v04_call": (
            relative_result(provenance={"prompt_revision": "OBSERVATION_VERIFY_V12"}),
            stored_evidence(good),
            {},
        ),
        "two_records": (
            result,
            stored_evidence(good, apples(job_id, result, count=4)),
            {},
        ),
        # Pre-mortem 2.3: SAM found none.
        "sam_found_none": (
            relative_result(source=0, observed=2),
            stored_evidence(apples(job_id, result, status="not_detected", count=0)),
            {},
        ),
        # Pre-mortem 2.4: the record counts a narrower entity.
        "narrower_entity": (
            result,
            stored_evidence(apples(job_id, result, entity_text="red apples")),
            {},
        ),
        "over_limit": (
            result,
            stored_evidence(apples(job_id, result, status="over_limit", count=None)),
            {},
        ),
        "malformed_record": (
            result,
            stored_evidence(good) | {"count_sources": [{"count": 3}]},
            {},
        ),
        "untyped_text": (
            counted_result(
                "j",
                count=observe_count(
                    "add a few more apples", CountBound.RELATIVE, 2, 5, ("apples",), 3
                ),
                provenance=V06,
                model_reading=None,
            ),
            stored_evidence(good),
            {"plan": count_plan(text="add a few more apples")},
        ),
    }
    return doubts[name]


DOUBTS = (
    "method_a",
    "no_record",
    "no_evidence",
    "sam_disagrees",
    "c_short",
    "c_over",
    "another_job",
    "another_source",
    "plan_source_differs",
    "a_persons_evidence",
    "evidence_source_differs",
    "v04_call",
    "two_records",
    "sam_found_none",
    "narrower_entity",
    "over_limit",
    "malformed_record",
    "untyped_text",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", DOUBTS)
async def test_any_doubt_keeps_the_relative_count_at_g17(project_tmp: Path, name: str) -> None:
    job_id = f"f4-b-{name.replace('_', '-')}"
    result, evidence, options = _doubt(name, job_id)
    store, final = await run_b(project_tmp, job_id, result, evidence, **options)
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_repeated_relative_count_id_keeps_g17(project_tmp: Path) -> None:
    # Fail-closed: a stored plan naming the relative COUNT id twice is structural doubt.
    plan = count_plan(
        text=APPLES,
        extra_requirements=({"id": "q1", "kind": "count", "text": APPLES, "depends_on": ["q0"]},),
    )
    result = relative_result()
    job_id = "f4-b-repeated-id"
    store, final = await run_b(
        project_tmp, job_id, result, stored_evidence(apples(job_id, result)), plan=plan
    )
    assert_g17(store, final)


def test_stored_records_refuse_a_malformed_set_and_a_persons_evidence() -> None:
    good = record()
    evidence = stored_evidence(good)
    assert stored_records(evidence) == (good,)
    assert stored_records({}) == ()
    for damaged in (None, [], {"count_sources": "x"}, {"count_sources": [{"count": 3}]}):
        assert stored_records(damaged) is None
    binding = CountBinding(CUPS, True)
    kwargs = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "automatic_reviewer_id": "automatic-mode",
        "method": SAM_CROSS_CHECK,
        "basis": BASIS,
    }
    assert stored_count_source(evidence, "q1", binding, **kwargs) == 3
    # Method A, or method B of another counter, never reads a SAM record.
    for method in (UNVERIFIED, "vlm_cross_check", "claude_cross_check"):
        assert stored_count_source(evidence, "q1", binding, **(kwargs | {"method": method})) is None
    person = stored_evidence(good, reviewed_by="operator-1")
    assert stored_count_source(person, "q1", binding, **kwargs) is None
    for other in (
        CountBinding(CUPS, False),
        CountBinding(("cups", "mugs"), True),
        CountBinding(CUPS, True, removed=1),
        CountBinding(CUPS, True, region_id="r1"),
        CountBinding(("mugs",), True),
    ):
        assert stored_count_source(evidence, "q1", other, **kwargs) is None


# --- references from a real plan --------------------------------------------------------------


REAL_PROMPT = "add two more cups, the red cup on the table"


def real_plan() -> Any:
    ledger = t1_ledger(REAL_PROMPT, "add two more cups")
    ledger = fielded_ledger(
        ledger, ("en",), readings={ledger.requirements[0].id: ADDED_TWO}, max_quote_characters=64
    )
    return audit_count_plan(ledger, REAL_PROMPT)


def test_references_come_only_from_bound_counted_records_under_method_b() -> None:
    plan = real_plan()
    readings = model_readings(plan)
    ((requirement_id, entity),) = plan_relative_targets(plan, readings)
    assert entity == "cups"
    # Without the carried readings no count states a change, so nothing is a relative target.
    assert plan_relative_targets(plan) == ()
    good = record(requirement_id=requirement_id)
    kwargs = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "plan": plan,
        "languages": ["en"],
        "basis": BASIS,
        "readings": readings,
    }
    assert count_source_references(SAM_CROSS_CHECK, (good,), **kwargs) == {requirement_id: 3}
    assert count_source_references(UNVERIFIED, (good,), **kwargs) == {}
    for doubt in (
        record(requirement_id=requirement_id, job_id="job-2"),
        record(requirement_id=requirement_id, source_sha256="a" * 64),
        record(requirement_id=requirement_id, entity_text="red cups"),
        record(requirement_id=requirement_id, status="not_detected", count=0),
    ):
        assert count_source_references(SAM_CROSS_CHECK, (doubt,), **kwargs) == {}
    twice = (good, record(requirement_id=requirement_id, count=4))
    assert count_source_references(SAM_CROSS_CHECK, twice, **kwargs) == {}


def test_a_vlm_or_claude_reference_reads_only_its_own_counter_identity() -> None:
    from test_count_source_counter import CLAUDE, VLM, counter_record

    from image_correction.count_source import (
        CLAUDE_CROSS_CHECK,
        VLM_CROSS_CHECK,
        SourceCounterIdentity,
    )

    plan = real_plan()
    readings = model_readings(plan)
    ((requirement_id, entity),) = plan_relative_targets(plan, readings)
    kwargs = {
        "job_id": "job-1",
        "source_sha256": SOURCE,
        "plan": plan,
        "languages": ["en"],
        "basis": BASIS,
        "readings": readings,
    }
    for method, identity in ((VLM_CROSS_CHECK, VLM), (CLAUDE_CROSS_CHECK, CLAUDE)):
        good = counter_record((requirement_id, entity), identity=identity, source_sha256=SOURCE)
        assert count_source_references(method, (good,), **kwargs, counter=identity) == {
            requirement_id: 2
        }
        # A record stored before the counter's picture was recorded is no reference.
        old = counter_record(
            (requirement_id, entity), identity=identity, source_sha256=SOURCE, pictured=False
        )
        assert count_source_references(method, (old,), **kwargs, counter=identity) == {}
        for other in (
            None,
            SourceCounterIdentity(identity.kind, "3" * 64),
            CLAUDE if identity is VLM else VLM,
        ):
            assert count_source_references(method, (good,), **kwargs, counter=other) == {}
        # A SAM method never reads a counter record, nor a counter method a SAM record.
        assert count_source_references(SAM_CROSS_CHECK, (good,), **kwargs) == {}
        sam = record(requirement_id=requirement_id)
        assert count_source_references(method, (sam,), **kwargs, counter=identity) == {}
        # F4 holds the same rule over the stored grant.
        evidence = stored_evidence(good)
        binding = CountBinding((entity,), True)
        stored = {
            "job_id": "job-1",
            "source_sha256": SOURCE,
            "automatic_reviewer_id": "automatic-mode",
            "method": method,
            "basis": BASIS,
        }
        assert (
            stored_count_source(evidence, requirement_id, binding, **stored, counter=identity) == 2
        )
        assert (
            stored_count_source(evidence, requirement_id, binding, **stored, counter=None) is None
        )


def test_only_a_single_entity_source_count_is_a_target() -> None:
    bindings = {
        "q1": CountBinding(CUPS, True),
        "q2": CountBinding(CUPS, False),
        "q3": CountBinding(("cups", "mugs"), True),
        "q4": CountBinding(CUPS, True, removed=1, region_id="r1"),
        "q5": CountBinding((" ",), True),
        "q6": CountBinding(("x" * 513,), True),
    }
    assert relative_targets(bindings) == (("q1", "cups"),)


# --- the automatic mint (method B spends SAM once, records reuse) -------------------------------


async def planned_b(project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The automatic mint harness with a qualified count verifier (method B active)."""

    from tests.unit import test_reviewed_fork as fork_module

    automatic_fixture(monkeypatch)
    inner = fork_module._resolved
    bound: dict[Path, RuntimeSettings] = {}

    def resolved(root: Path, language_fields: dict[str, Any] | None = None) -> Any:
        # R-073: count_verified with a bound report of a labelled double run (no live
        # verifier), written once per root so every resolution shares one config digest.
        if root not in bound:
            bound[root] = bound_settings(
                inner(root, language_fields=language_fields).settings, root
            )
        return resolve_runtime_settings(bound[root], root)

    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_resolved", resolved)
    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    return h


def _inject_target(monkeypatch: pytest.MonkeyPatch, requirement_id: str = "q-rel") -> None:
    # Labelled: the harness plan has no relative COUNT, so one target is injected.
    monkeypatch.setattr(
        operator_module,
        "plan_relative_targets",
        lambda _plan, _readings=None: ((requirement_id, "cups"),),
    )


def _mint(h: Any, sam: Any) -> Any:
    return operator_module.register_automatic_plan(
        h.composition, h.parent_id, evaluated_at=datetime.now(UTC), sam_executor=sam
    )


def _claim_read_in(monkeypatch: pytest.MonkeyPatch, tags: tuple[str, ...]) -> None:
    # Labelled: the harness ledger carries no language record (``language_fields`` off), so the
    # planner's tags of the claim are supplied as the real carrier type.
    monkeypatch.setattr(
        operator_module, "carrier_from_ledger", lambda _ledger: CountReadingCarrier((), tags)
    )


@pytest.mark.asyncio
async def test_method_b_stores_one_sam_count_in_the_hash_bound_grant(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    _claim_read_in(monkeypatch, ("en",))
    sam = SamDouble(count=1)
    try:
        result = _mint(h, sam)
        # One SAM preview call and one batched source-count call.
        assert sam.calls == 2
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert (item.requirement_id, item.entity_text, item.status, item.count) == (
            "q-rel",
            "cups",
            "counted",
            1,
        )
        assert (item.job_id, item.source_sha256, item.reused) == (
            h.parent_id,
            evidence.source_sha256,
            False,
        )
        # The record is in the stored bytes the grant digest covers.
        (artifact,) = routes_of(h)
        raw = json.loads(h.runtime.store.read_artifact(artifact.artifact_id))
        assert raw["support_request"]["evidence"]["count_sources"] == [item.model_dump(mode="json")]
        # A resumed mint reuses the grant and spends no further SAM call.
        again = _mint(h, sam)
        assert again.authorization_ids == result.authorization_ids and sam.calls == 2
        # Decision 305.3: a later count of the same job, source and entity reuses it.
        job = h.runtime.store.get_job(h.parent_id)
        reused = operator_module._relative_count_sources(
            h.composition,
            job,
            plan=stored.support_request.reviewed_plan.plan,
            plan_sha256=stored.support_request.reviewed_plan.provenance.plan_sha256,
            source_sha256=evidence.source_sha256,
            source_image_id=evidence.source_image_id,
            source_bytes=h.source,
            width=SIDE,
            height=SIDE,
            routes=(ROUTE,),
            sam_executor=sam,
            deadline_monotonic=1e12,
            tags=("en",),
            readings={},
        )
        assert [(entry.reused, entry.count) for entry in reused] == [(True, 1)]
        assert sam.calls == 2
    finally:
        await h.runtime.close()


class RecordingSam(SamDouble):
    """Labelled SAM double that keeps the text of every query it was asked."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts: list[list[str]] = []

    def segment(self, work_item: Any, *, timeout_seconds: float) -> Any:
        self.texts.append([query.text for query in work_item.request.queries])
        return super().segment(work_item, timeout_seconds=timeout_seconds)


def _concepts_in(monkeypatch: pytest.MonkeyPatch, replies: dict[str, Any]) -> ConceptUse:
    # Labelled: the translator client is a scripted double; the conversion itself is the real one.
    use = ConceptUse(replies, job_id="")
    monkeypatch.setattr(operator_module, "sam_concept_client", lambda _resolved: use.factory)
    return use


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tags",
    [("vi",), ("ru",), ("zh",), ("de",), ("vi", "en"), ("und",)],
    ids=["vi", "ru", "zh", "de", "mixed-vi-en", "und"],
)
async def test_method_b_asks_sam_in_english_whatever_the_claims_language(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, tags: tuple[str, ...]
) -> None:
    # G2j: the claim's tags are the planner's; a claim not read as exactly English is converted by
    # the same conversion the sam route uses, and SAM is asked the English phrase, never the claim.
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    _claim_read_in(monkeypatch, tags)
    use = _concepts_in(monkeypatch, {"cups": "mugs"})
    use.job_id = h.parent_id
    sam = RecordingSam(count=1)
    try:
        result = _mint(h, sam)
        assert sam.calls == 2 and sam.texts[-1] == ["mugs"]
        assert use.client.calls == [("cups", tuple(sorted(set(tags))))]
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert (item.status, item.count) == ("counted", 1)
        concept = item.concept
        assert concept is not None and concept.phrase == "mugs" and item.entity_text == "cups"
        # The provenance record the sam route writes: the model call, its prompt and its reply.
        basis = source_concept_basis(h.composition.resolved.settings)
        assert basis is not None
        assert concept.concept_source == "vlm_english_v1"
        assert concept.vlm_identity_sha256 == basis.translator_sha256
        assert concept.prompt_revision == "SAM_CONCEPT_EN_V02" and concept.response_sha256
        assert concept.languages == tuple(sorted(set(tags)))
        assert evidence.count_languages == tags
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replies", "refusal"),
    [
        ({"cups": None}, "sam_concept_unavailable"),
        ({"cups": "cup\u0000"}, "sam_concept_phrase_refused"),
    ],
)
async def test_method_b_with_no_accepted_english_concept_goes_to_review(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    replies: dict[str, Any],
    refusal: str,
) -> None:
    # No provenance record with a phrase means refused: SAM is never asked, the grant stores the
    # refusal and the form stays unverifiable (the job goes to review).
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    _claim_read_in(monkeypatch, ("vi",))
    use = _concepts_in(monkeypatch, replies)
    use.job_id = h.parent_id
    sam = RecordingSam(count=1)
    try:
        result = _mint(h, sam)
        assert sam.calls == 1
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert item.status == "concept_refused"
        assert item.count is None and item.sam_response_sha256 is None
        assert item.concept is not None and item.concept.phrase is None
        assert item.concept.refusal == refusal
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_method_b_with_no_translator_client_never_asks_sam_in_the_claims_language(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    _claim_read_in(monkeypatch, ("vi",))

    def unavailable(_resolved: Any) -> Any:
        raise RuntimeError("labelled injected translator start failure")

    monkeypatch.setattr(operator_module, "sam_concept_client", unavailable)
    sam = RecordingSam(count=1)
    try:
        result = _mint(h, sam)
        assert sam.calls == 1
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert item.status == "concept_refused" and item.concept is not None
        assert item.concept.refusal == "sam_concept_vlm_failed"
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_under_language_fields_off_an_untagged_english_claim_still_counts(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Open item 2 of G2i: ``off`` carries no tag, and its grammar reads English only, so an
    # untagged claim is its own concept (no model call), as before the concept record existed.
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    _claim_read_in(monkeypatch, ())
    use = _concepts_in(monkeypatch, {})
    use.job_id = h.parent_id
    sam = RecordingSam(count=1)
    try:
        result = _mint(h, sam)
        assert sam.calls == 2 and sam.texts[-1] == ["cups"] and use.client.calls == []
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert item.status == "counted" and item.concept is not None
        assert item.concept.concept_source == "verbatim_en" and item.concept.languages == ("en",)
        assert evidence.count_languages == ()
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_vlm_source_counter_stores_its_record_and_f1_reads_only_its_identity(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_count_source_counter import VLM, Client, vlm_counter

    from image_correction.count_source import VLM_CROSS_CHECK

    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    # Labelled: the harness profile binds method B with SAM; the method token is switched
    # to the vlm counter's so the operator dispatches to the composed counter.
    monkeypatch.setattr(operator_module, "relative_count_method", lambda _block: VLM_CROSS_CHECK)
    digest = hashlib.sha256(h.source).hexdigest()
    shown = ({"original_sha256": digest, "transfer_sha256": digest},)
    client = Client({"cups": 3}, shown=shown)
    sam = SamDouble(count=1)
    try:
        result = operator_module.register_automatic_plan(
            h.composition,
            h.parent_id,
            evaluated_at=datetime.now(UTC),
            sam_executor=sam,
            source_counter=vlm_counter(client),
        )
        # The SAM preview only: the SOURCE count is the vlm counter's one call.
        assert sam.calls == 1 and len(client.prompts) == 1
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        (item,) = evidence.count_sources
        assert (item.counter, item.counter_identity_sha256, item.status, item.count) == (
            "vlm",
            VLM.sha256,
            "counted",
            3,
        )
        assert item.source_sha256 == evidence.source_sha256 and item.sam_provenance is None
        # No counter composed for the method's kind records nothing.
        job = h.runtime.store.get_job(h.parent_id)
        common: dict[str, Any] = {
            "plan": stored.support_request.reviewed_plan.plan,
            "plan_sha256": stored.support_request.reviewed_plan.provenance.plan_sha256,
            "source_sha256": evidence.source_sha256,
            "source_image_id": evidence.source_image_id,
            "source_bytes": h.source,
            "width": SIDE,
            "height": SIDE,
            "routes": (ROUTE,),
            "sam_executor": sam,
            "deadline_monotonic": 1e12,
            "tags": ("en",),
            "readings": {},
        }
        assert operator_module._relative_count_sources(h.composition, job, **common) == ()
        # Decision 305.3: the same counter reuses the stored record with no call.
        source_image = operator_module.SourceImage(
            image_id=evidence.source_image_id,
            sha256=evidence.source_sha256,
            media_type="image/png",
            width=SIDE,
            height=SIDE,
            path=project_tmp / "unused.png",
            data=h.source,
        )
        reused = operator_module._relative_count_sources(
            h.composition,
            job,
            **common,
            source_counter=vlm_counter(client),
            source_image=source_image,
        )
        assert [(entry.reused, entry.count) for entry in reused] == [(True, 3)]
        assert len(client.prompts) == 1
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_method_a_and_an_unqualified_route_spend_no_sam_count(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pre-mortem 4.3: without ``count_verified`` no route can use the count, so none is spent.
    automatic_fixture(monkeypatch)
    from tests.unit.test_automatic_mint import planned

    h = await planned(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    sam = SamDouble(count=1)
    try:
        result = _mint(h, sam)
        assert sam.calls == 1
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        assert stored.support_request.evidence is not None
        assert stored.support_request.evidence.count_sources == ()
        (artifact,) = routes_of(h)
        raw = json.loads(h.runtime.store.read_artifact(artifact.artifact_id))
        assert "count_sources" not in raw["support_request"]["evidence"]
    finally:
        await h.runtime.close()


def test_a_count_without_validated_settings_is_refused_before_any_call() -> None:
    # Labelled double: a composition whose settings are not a validated runtime.
    composition: Any = type("Composition", (), {"resolved": object()})()
    sam = SamDouble(count=1)
    with pytest.raises(operator_module.OperatorReviewError, match="configuration"):
        operator_module._relative_count_sources(
            composition,
            None,
            plan=real_plan(),
            plan_sha256=DIGEST,
            source_sha256=SOURCE,
            source_image_id="source-1",
            source_bytes=b"labelled-source",
            width=SIDE,
            height=SIDE,
            routes=(ROUTE,),
            sam_executor=sam,
            deadline_monotonic=1e12,
            tags=("en",),
            readings=model_readings(real_plan()),
        )
    assert sam.calls == 0


@pytest.mark.asyncio
async def test_the_codec_refuses_an_empty_or_foreign_count_source_field(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned_b(project_tmp, project_root, monkeypatch)
    _inject_target(monkeypatch)
    try:
        _mint(h, SamDouble(count=1))
        (artifact,) = routes_of(h)
        original = json.loads(h.runtime.store.read_artifact(artifact.artifact_id))
        assert decode_reviewed_execution_authorization(json.dumps(original).encode())
        evidence = original["support_request"]["evidence"]
        damaged = [
            {**evidence, "count_sources": []},
            {**evidence, "count_sources": evidence["count_sources"] * 2},
            {
                **evidence,
                "count_sources": [evidence["count_sources"][0] | {"source_sha256": "a" * 64}],
            },
            {**evidence, "reviewed_by": "operator-1"},
        ]
        payloads = []
        for value in damaged:
            payload = json.loads(json.dumps(original))
            payload["support_request"]["evidence"] = value
            payloads.append(payload)
        legacy = json.loads(json.dumps(original))
        legacy["schema_version"] = "reviewed-execution-authorization-v1"
        legacy.pop("upgraded_from_version", None)
        payloads.append(legacy)
        for payload in payloads:
            with pytest.raises(ReviewedAuthorizationError) as refused:
                decode_reviewed_execution_authorization(json.dumps(payload).encode())
            cause = refused.value.__cause__
            assert cause is not None and "count source records" in str(cause)
    finally:
        await h.runtime.close()


def test_support_evidence_keeps_count_records_owned_and_automatic() -> None:
    base = SupportAssemblyEvidence(
        evidence_id="support-evidence-count",
        plan_sha256="a" * 64,
        source_image_id="source-1",
        source_sha256=SOURCE,
        config_sha256="b" * 64,
        policy_sha256="c" * 64,
        reviewed_by=AUTOMATIC_REVIEWER_ID,
        reviewed=True,
        frozen=True,
    )
    good = record(source_sha256=base.source_sha256)
    automatic = replace(base, reviewed_by=AUTOMATIC_REVIEWER_ID, count_sources=(good,))
    assert automatic.count_sources == (good,)
    for changes, message in (
        ({"count_sources": [good]}, "count source records are invalid"),
        ({"count_sources": (good, good)}, "each requirement once"),
        ({"count_sources": (good,), "reviewed_by": "operator-1"}, "count source records"),
        (
            {"count_sources": (record(source_sha256="a" * 64),)},
            "count source records are invalid",
        ),
        ({"count_sources": (good.model_dump(),)}, "count source records are invalid"),
    ):
        values = {"reviewed_by": AUTOMATIC_REVIEWER_ID} | changes
        with pytest.raises(ValueError, match=message):
            replace(base, **values)
    assert SupportAssemblyEvidence.__dataclass_fields__["count_sources"].default == ()


# The synthetic ledger builder registers explicit model fields by requirement ID.
pytestmark = pytest.mark.usefixtures("explicit_count_models")
