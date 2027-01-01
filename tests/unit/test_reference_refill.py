"""R3-REFVERIFY-B (decision 477): the reference refill after a verifier drop.

Pre-mortem ``.tmp/pm-state/premortem-refverify-b.md`` (decision 130); the map at the end of
``tasks/archive/closed-20261231/R3_REFVERIFY_B_TASK.md`` names the test of every probe. Doubles
only: the retrieval service is the JSON double of the GEN-RETRIEVAL tests, the VLM is a scripted
callable and the Claude client a labelled in-process fake over the real ledger. Nothing here is live
evidence.

Fail-closed invariant under test (an allowlist): an image is sent after a verifier drop only when
it is an approved ``dropped_by_keyword_limit`` extra of the SAME keyword (code-derived ``reserve``),
is not already sent or tried, was shown to the VLM under its own wire id and answered ``keep``;
every refill is one counted call with its own row; at most ``max_refills_per_concept`` are tried
per concept; a failed refill call stops refilling and sends nothing; a first-round failure sends
nothing; ``max_refills_per_concept = 0`` is the 286b behaviour byte for byte.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import EllipsisType
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from image_correction.claude_settings import CLAUDE_REFERENCE_VERIFY_ROLE
from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifierError,
    RefillResult,
    apply_reference_verdicts,
    is_verification_of,
    recorded_provider_id,
    verify_generation_references,
)
from image_correction.generation_references import (
    REFILL_NONE_AVAILABLE,
    GenerationReferenceBundle,
    GenerationReferenceError,
    GenerationRefillCandidate,
    build_generation_bundle,
)
from image_correction.merged_vlm_references import ConceptBinding, apply_concepts_to_bundle
from image_correction.requirement_ledger import RequirementLedger
from image_correction.route_a_evidence import RouteAPick
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.auto_reference_doubles import Ref
from tests.unit.claude_fixtures import FakeClient, message
from tests.unit.test_claude_merged_escalation import rows
from tests.unit.test_claude_reference_verifier import ORIGINAL_SHA, build, window_used
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    reply,
    with_settings,
)
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    Service,
    _client,
    _keyword_set,
    _retrieve,
    _tags,
    retrieval_settings,
)
from tests.unit.test_merged_vlm_references import _gen_result

PAIR = "entity:cat, entity:hat"
CAT_REQUIREMENT = "req_921d20a326350a35e2366f92"


@dataclass
class Scenario:
    bundle: GenerationReferenceBundle
    images: dict[str, bytes]
    ledger: RequirementLedger
    reserve: tuple[GenerationRefillCandidate, ...]

    def run(
        self,
        verifier: Any,
        *,
        refills: int = 1,
        reserve: Sequence[GenerationRefillCandidate] | EllipsisType = ...,
        remaining: Callable[[], float] = lambda: 60.0,
        cancelled: Callable[[], bool] = lambda: False,
        refusal: str | None = None,
        **changes: Any,
    ) -> ReferenceVerificationResult:
        from tests.support.generation_media import fixture_media_authority

        chosen_reserve = self.reserve if reserve is ... else reserve
        settings = with_settings(max_refills_per_concept=refills, **changes)
        return verify_generation_references(
            verifier,
            bundle=self.bundle,
            images=self.images,
            request_text=PAIR,
            ledger=self.ledger,
            ledger_trusted=True,
            bound_ledger_sha256=self.ledger.sha256,
            settings=settings,
            owner_run_id="job-1",
            remaining_seconds=remaining,
            cancelled=cancelled,
            reserve=chosen_reserve,
            refusal=refusal,
            allow_cloud=True,
            role_approved=settings.provider_id != "local" and refusal is None,
            media_authority=fixture_media_authority(
                "job-1",
                self.ledger.original_prompt_sha256,
                (
                    item.blob_id
                    for item in (
                        *self.bundle.references,
                        *(entry.reference for entry in chosen_reserve),
                    )
                ),
            ),
        )

    def is_verification(
        self, verified: GenerationReferenceBundle, *, refills: int = 1, **changes: Any
    ) -> bool:
        settings = with_settings(max_refills_per_concept=refills, **changes)
        return is_verification_of(
            self.bundle,
            verified,
            template_id=settings.template_id,
            reserve=self.reserve,
            max_refills=refills,
            provider_id=recorded_provider_id(settings),
        )


def scenario(
    refs: dict[str, list[Ref]] | None = None, *, per_keyword: int = 1, total: int = 6
) -> Scenario:
    """cat: cat-1 sent, cat-2 and cat-3 approved extras; hat: hat-1 sent (per keyword 1)."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    chosen = (
        {
            cat: [Ref("cat-1", raw=0.9), Ref("cat-2", raw=0.8), Ref("cat-3", raw=0.7)],
            hat: [Ref("hat-1", raw=0.85)],
        }
        if refs is None
        else refs
    )
    outcome = _retrieve(
        keyword_set,
        lambda: _client(Service(chosen)),
        config=retrieval_settings(
            per_keyword_max_references=per_keyword,
            total_reference_limit=total,
            reference_verification={
                **REFERENCE_VERIFICATION,
                "max_refills_per_concept": 2,
            },
        ),
    )
    images = dict(outcome.images)
    _, ledger = _tags(PAIR)
    return Scenario(outcome.bundle, images, ledger, tuple(outcome.reserve))


def sent(bundle: GenerationReferenceBundle) -> list[str]:
    return [item.record_id for item in bundle.references]


def outcomes(bundle: GenerationReferenceBundle) -> dict[str, str]:
    return {item.record_id: item.outcome for item in bundle.allocations}


def answers(*steps: dict[str, str]) -> Callable[[list[str], int], Any]:
    """Call ``n`` answers each id with ``steps[n]`` (default keep); past the last step: keep."""

    def answer(ids: list[str], call: int) -> Any:
        by_id = steps[call] if call < len(steps) else {}
        return reply([(i, by_id.get(i, "keep"), f"reason {i}") for i in ids])

    return answer


# ------------------------------------------------------------------------------ the refill


def test_a_dropped_reference_is_replaced_by_the_next_approved_extra_of_its_keyword() -> None:
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier)
    verified = result.bundle
    record = verified.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(case.bundle) == ["cat-1", "hat-1"]
    assert sent(verified) == ["hat-1", "cat-2"]
    assert [item.roster_index for item in verified.references] == [1, 2]
    assert outcomes(verified) == {
        "cat-1": "dropped_reference_conflict",
        "hat-1": "sent",
        "cat-2": "sent",
        "cat-3": "dropped_by_keyword_limit",
    }
    (row,) = record.refills
    assert (row.keyword_id, row.replaces_record_id, row.candidate_record_id) == (
        "G1",
        "cat-1",
        "cat-2",
    )
    assert (row.status, row.reference_id, row.verdict, row.call) == ("verified", "R3", "keep", 2)
    # One counted call per step, each with its own reply digest; the refill verdict is a row too.
    assert record.calls == len(verifier.calls) == len(record.reply_sha256s) == 2
    assert {item.reference_id: item.verdict for item in record.verdicts} == {
        "R1": "drop_conflict",
        "R2": "keep",
        "R3": "keep",
    }
    assert record.max_refills == 1 and record.provider_id is None
    assert case.is_verification(verified)


def four_asset_pool() -> Scenario:
    """refon: a pool of four approved cat assets (one sent, three reserve) and one hat asset."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    return scenario(
        {
            cat: [Ref(f"cat-{n}", raw=0.9 - n / 20) for n in range(1, 5)],
            hat: [Ref("hat-1", raw=0.85)],
        }
    )


def test_an_unknown_drop_in_a_pool_of_four_takes_the_next_approved_asset_refon() -> None:
    case = four_asset_pool()
    # The reserve is bounded by the profile: refill_reserve_per_keyword = max_refills_per_concept 2.
    assert [item.record_id for item in case.reserve] == ["cat-2", "cat-3"]
    verifier = ScriptedVerifier(answers({"R1": "unknown"}))
    result = case.run(verifier, refills=1)
    verified = result.bundle
    record = verified.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(verified) == ["hat-1", "cat-2"]
    assert outcomes(verified)["cat-1"] == "dropped_reference_unknown"
    # max_refills_per_concept 1 bounds the draw: the later assets are never tried.
    assert outcomes(verified)["cat-3"] == "dropped_by_keyword_limit"
    assert "cat-4" not in outcomes(verified)  # beyond the reserve bound: never an allocation
    (row,) = record.refills
    assert (row.replaces_record_id, row.candidate_record_id, row.status) == (
        "cat-1",
        "cat-2",
        "verified",
    )
    assert len(verifier.calls) == record.calls == 2
    assert case.is_verification(verified)


def test_the_refill_stops_at_max_refills_per_concept_and_never_raises_it_refon() -> None:
    case = four_asset_pool()
    verifier = ScriptedVerifier(answers({"R1": "unknown"}, {"R3": "unknown"}))
    result = case.run(verifier, refills=1)
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == ["hat-1"]
    assert record.max_refills == 1
    assert [row.candidate_record_id for row in record.refills] == ["cat-2"]
    assert len(verifier.calls) == 2  # no third call: the profile's refill limit is the cap
    none = case.run(ScriptedVerifier(answers({"R1": "unknown"})), refills=0)
    assert sent(none.bundle) == ["hat-1"] and none.bundle.reference_verification is not None
    assert none.bundle.reference_verification.refills == ()


def test_the_refill_makes_no_call_beyond_max_calls_per_job_refon() -> None:
    case = four_asset_pool()
    verifier = ScriptedVerifier(answers({"R1": "unknown"}))
    result = case.run(verifier, refills=2, max_calls_per_job=1)
    record = result.bundle.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(result.bundle) == ["hat-1"]
    assert len(verifier.calls) == record.calls == 1  # the call cap, not the pool, ended it
    assert record.refills == ()


def test_the_refill_call_shows_only_the_candidate_under_its_own_wire_id_and_bytes() -> None:
    # Attachment misalignment: the verdict must belong to the image the VLM saw.
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    case.run(verifier)
    first, second = verifier.calls
    assert [item.label for item in first["images"]] == ["R1", "R2"]
    assert [item.label for item in second["images"]] == ["R3"]
    (candidate,) = [item for item in case.reserve if item.record_id == "cat-2"]
    assert second["images"][0].sha256 == hashlib.sha256(candidate.read()).hexdigest()
    assert second["payload"]["images"][0]["keywords"] == ["cat"]


def test_a_candidate_dropped_again_stops_at_the_limit_and_sends_nothing() -> None:
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}, {"R3": "drop_off_concept"}))
    result = case.run(verifier, refills=1)
    verified = result.bundle
    record = verified.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(verified) == ["hat-1"]
    assert outcomes(verified)["cat-2"] == "dropped_reference_off_concept"
    assert outcomes(verified)["cat-3"] == "dropped_by_keyword_limit"  # never tried
    assert len(verifier.calls) == 2 and record.calls == 2
    assert [(row.status, row.verdict) for row in record.refills] == [
        ("verified", "drop_off_concept")
    ]
    assert case.is_verification(verified)


def test_with_two_refills_the_next_extra_is_tried_after_a_second_drop() -> None:
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}, {"R3": "drop_off_concept"}, {}))
    result = case.run(verifier, refills=2)
    verified = result.bundle
    record = verified.reference_verification
    assert record is not None and sent(verified) == ["hat-1", "cat-3"]
    assert [row.candidate_record_id for row in record.refills] == ["cat-2", "cat-3"]
    assert [row.reference_id for row in record.refills] == ["R3", "R4"]
    assert record.calls == len(verifier.calls) == len(record.reply_sha256s) == 3
    assert outcomes(verified) == {
        "cat-1": "dropped_reference_conflict",
        "hat-1": "sent",
        "cat-2": "dropped_reference_off_concept",
        "cat-3": "sent",
    }
    assert case.is_verification(verified, refills=2)


def test_a_limit_above_the_pool_is_bounded_by_the_pool_not_by_source() -> None:
    # Decision 315: the profile value has no source ceiling; the pool of approved extras bounds it.
    case = scenario()
    verifier = ScriptedVerifier(
        answers({"R1": "drop_conflict"}, {"R3": "drop_conflict"}, {"R4": "drop_conflict"})
    )
    result = case.run(verifier, refills=10**6)
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == ["hat-1"]
    assert [row.status for row in record.refills] == ["verified", "verified", "none_available"]
    assert record.refills[-1].drop_reason == REFILL_NONE_AVAILABLE
    assert len(verifier.calls) == 3


def test_no_candidate_is_recorded_and_no_call_is_made_for_it() -> None:
    case = scenario(per_keyword=3)  # every approved record is sent: no extra remains
    assert case.reserve == ()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier)
    record = result.bundle.reference_verification
    assert result.status == "verified" and record is not None
    assert [(row.status, row.candidate_record_id, row.call) for row in record.refills] == [
        ("none_available", None, None)
    ]
    assert len(verifier.calls) == 2 and record.calls == 2  # four references, two per call
    assert "cat-1" not in sent(result.bundle) and case.is_verification(result.bundle)


def test_a_candidate_of_another_concept_is_never_used() -> None:
    # The hat reference is dropped but only the cat keyword has approved extras.
    case = scenario()
    verifier = ScriptedVerifier(answers({"R2": "drop_off_concept"}))
    result = case.run(verifier)
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == ["cat-1"]
    assert [(row.keyword_id, row.replaces_record_id, row.status) for row in record.refills] == [
        ("G2", "hat-1", "none_available")
    ]
    assert outcomes(result.bundle)["cat-2"] == "dropped_by_keyword_limit"
    assert len(verifier.calls) == 1


def test_a_shared_reference_of_two_concepts_is_never_replaced() -> None:
    # The retrieval double cannot bind one asset to two keywords, so the shared case is cut from
    # the cat/hat bundle: cat-1 serves both concepts and hat-1 is gone.
    base = scenario()
    body = base.bundle.model_dump(mode="json", exclude={"sha256"})
    cat, hat = body["references"]
    cat["keyword_ids"] = ["G1", "G2"]
    cat["requirement_ids"] = [cat["requirement_ids"][0], hat["requirement_ids"][0]]
    body["references"] = [cat]
    body["allocations"][1] = {
        **body["allocations"][1],
        "record_id": "cat-1",
        "reference_asset_id": cat["reference_asset_id"],
        "blob_id": cat["blob_id"],
    }
    shared = Scenario(build_generation_bundle(body), base.images, base.ledger, base.reserve)
    assert [item.keyword_ids for item in shared.bundle.references] == [("G1", "G2")]
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = shared.run(verifier)
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == []
    assert all(row.status != "verified" for row in record.refills)
    assert len(verifier.calls) == 1  # no refill call: a shared reference belongs to no concept
    assert shared.is_verification(result.bundle)


def test_a_refill_never_makes_the_total_exceed_the_cap_or_the_keyword_limit() -> None:
    case = scenario(total=2)
    assert case.bundle.cap == 2 and len(case.bundle.references) == 2
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier)
    assert len(result.bundle.references) <= case.bundle.cap == 2
    per_keyword: dict[str, int] = {}
    for item in result.bundle.references:
        for keyword in item.keyword_ids:
            per_keyword[keyword] = per_keyword.get(keyword, 0) + 1
    assert max(per_keyword.values()) <= 1  # the keyword limit of this scenario


# ------------------------------------------------------------------------------ concept binding


def picked(
    pool: tuple[str, ...], gold: dict[str, str], binding: dict[str, tuple[str, ...]]
) -> Scenario:
    """The cat/hat scenario after the merged call and a route-A pick of the cat concept."""

    case = scenario()
    applied = apply_concepts_to_bundle(
        case.bundle,
        _gen_result(case.bundle, gold),
        rule_net={},
        binding=ConceptBinding(binding),
        route_a=(RouteAPick(CAT_REQUIREMENT, "route_cat", "c" * 64, pool),),
    )
    assert sent(applied) == ["cat-1", "hat-1"] and applied.route_a[0].bound == ("cat-1",)
    return Scenario(applied, case.images, case.ledger, case.reserve)


def test_a_refilled_record_joins_the_route_a_row_of_the_record_it_replaces() -> None:
    case = picked(("asset-cat-1", "asset-cat-2"), {"hat_c": "wanted"}, {"hat_c": ("hat-1",)})
    result = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"})))
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == ["hat-1", "cat-2"]
    assert [row.bound for row in result.bundle.route_a] == [("cat-1", "cat-2")]
    assert case.is_verification(result.bundle)


def test_a_refilled_record_joins_the_merged_row_and_the_route_a_row_of_its_concept() -> None:
    case = picked(
        ("asset-cat-1", "asset-cat-2"),
        {"route_cat": "wanted", "hat_c": "wanted"},
        {"route_cat": ("cat-1",), "hat_c": ("hat-1",)},
    )
    result = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"})))
    assert sent(result.bundle) == ["hat-1", "cat-2"]
    assert result.bundle.merged_concepts is not None
    owners = {row.concept_id: row.bound for row in result.bundle.merged_concepts.rows}
    assert owners == {"route_cat": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}
    assert [row.bound for row in result.bundle.route_a] == [("cat-1", "cat-2")]
    assert case.is_verification(result.bundle)


def test_a_candidate_outside_the_pick_pool_is_never_a_refill() -> None:
    case = picked(("asset-cat-1",), {"hat_c": "wanted"}, {"hat_c": ("hat-1",)})
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier)
    record = result.bundle.reference_verification
    assert record is not None and sent(result.bundle) == ["hat-1"]
    assert [row.status for row in record.refills] == ["none_available"]
    assert len(verifier.calls) == 1


# ------------------------------------------------------------------------------ N = 0 and digest


def test_zero_refills_is_the_old_behaviour_byte_for_byte() -> None:
    case = scenario()
    with_reserve = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"})), refills=0)
    without = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"})), refills=0, reserve=())
    assert with_reserve.bundle.sha256 == without.bundle.sha256
    assert sent(with_reserve.bundle) == ["hat-1"]
    record = with_reserve.bundle.reference_verification
    assert record is not None and record.refills == ()
    dumped = json.loads(record.model_dump_json())
    assert not {"provider_id", "max_refills", "refills"} & set(dumped)
    assert not {"provider_id", "max_refills", "refills"} & set(with_reserve.evidence)
    assert case.is_verification(with_reserve.bundle, refills=0)
    # The refill state is bound: the same bundle is not a verification under a different limit.
    assert not case.is_verification(with_reserve.bundle, refills=1)


def test_a_verification_without_a_drop_records_the_limit_but_no_refill_row() -> None:
    case = scenario()
    result = case.run(ScriptedVerifier())
    record = result.bundle.reference_verification
    assert record is not None and record.refills == () and record.max_refills == 1
    assert sent(result.bundle) == ["cat-1", "hat-1"] and case.is_verification(result.bundle)


def test_the_provider_is_recorded_only_when_it_is_not_local() -> None:
    case = scenario()
    claude = case.run(ScriptedVerifier(), provider_id="claude")
    local = case.run(ScriptedVerifier())
    assert claude.bundle.reference_verification is not None
    assert claude.bundle.reference_verification.provider_id == "claude"
    assert claude.evidence["provider_id"] == "claude" and "provider_id" not in local.evidence
    assert case.is_verification(claude.bundle, provider_id="claude")
    # Stale identity: the record of one provider is not the verification of the other.
    assert not case.is_verification(claude.bundle)
    assert not case.is_verification(local.bundle, provider_id="claude")


def test_a_verification_is_bound_to_the_recorded_refill_limit() -> None:
    case = scenario()
    verified = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"}))).bundle
    assert case.is_verification(verified, refills=1)
    # A different configured limit is a different verification, even with the same rows.
    assert not case.is_verification(verified, refills=2)
    assert not case.is_verification(verified, refills=0)


def test_a_verification_is_not_the_verification_of_a_bundle_without_the_same_reserve() -> None:
    case = scenario()
    verified = case.run(ScriptedVerifier(answers({"R1": "drop_conflict"}))).bundle
    assert case.is_verification(verified)
    other = Scenario(case.bundle, case.images, case.ledger, ())
    assert not other.is_verification(verified)
    assert not is_verification_of(
        case.bundle, verified, template_id="generation_reference_verify_v02", max_refills=1
    )


# ------------------------------------------------------------------------------ failures


def test_a_first_round_failure_makes_the_whole_verification_unavailable_without_a_refill() -> None:
    case = scenario()
    verifier = ScriptedVerifier(lambda _ids, _call: ReferenceVerifierError("timeout"))
    result = case.run(verifier)
    record = result.bundle.reference_verification
    assert result.status == "unavailable" and result.failure == "vlm_timeout"
    assert record is not None and record.refills == () and result.bundle.references == ()
    assert len(verifier.calls) == 1


def test_a_failed_refill_call_stops_refilling_keeps_the_first_round_and_sends_nothing() -> None:
    case = scenario()

    def answer(ids: list[str], call: int) -> Any:
        if call == 0:
            return reply([(i, "drop_conflict" if i == "R1" else "keep", "r") for i in ids])
        return ReferenceVerifierError("timeout")

    verifier = ScriptedVerifier(answer)
    result = case.run(verifier, refills=2)
    verified = result.bundle
    record = verified.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(verified) == ["hat-1"]
    assert outcomes(verified)["cat-2"] == "dropped_by_keyword_limit"
    assert outcomes(verified)["cat-3"] == "dropped_by_keyword_limit"
    assert len(verifier.calls) == 2  # no third call after the failure
    (row,) = record.refills
    assert row.status == "unavailable" and row.candidate_record_id == "cat-2"
    assert row.failure is not None and row.verdict is None
    # The attempt is counted, the missing reply is not.
    assert record.calls == 2 and len(record.reply_sha256s) == 1
    assert {item.reference_id: item.verdict for item in record.verdicts} == {
        "R1": "drop_conflict",
        "R2": "keep",
    }
    assert case.is_verification(verified, refills=2)


def test_a_failed_refill_call_makes_no_later_call_in_its_round_or_in_a_later_round() -> None:
    # One reference per call: the round's two candidates are two calls and the keywords could be
    # refilled twice. The call counter proves that the first failed refill call is the last call.
    cat, hat = (item.requirement_id for item in _keyword_set(PAIR).keywords)
    case = scenario(
        {
            cat: [Ref("cat-1", raw=0.9), Ref("cat-2", raw=0.8), Ref("cat-3", raw=0.7)],
            hat: [Ref("hat-1", raw=0.85), Ref("hat-2", raw=0.75), Ref("hat-3", raw=0.65)],
        }
    )

    def answer(ids: list[str], call: int) -> Any:
        if call < 2:  # first round: both references are dropped
            return reply([(i, "drop_conflict", "r") for i in ids])
        return ReferenceVerifierError("timeout")  # the first refill call fails

    verifier = ScriptedVerifier(answer)
    result = case.run(verifier, refills=2, max_references_per_call=1)
    record = result.bundle.reference_verification
    assert result.status == "verified" and record is not None
    assert len(verifier.calls) == 3  # two first-round calls and the failed refill; no fourth
    assert record.calls == 3 and len(record.reply_sha256s) == 2
    assert [row.status for row in record.refills] == ["unavailable"]
    assert sent(result.bundle) == []
    assert case.is_verification(result.bundle, refills=2, max_references_per_call=1)


def test_cancelling_after_the_first_round_stops_the_next_refill() -> None:
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier, cancelled=lambda: len(verifier.calls) >= 1)
    record = result.bundle.reference_verification
    assert len(verifier.calls) == 1
    assert record is not None and "cat-2" not in sent(result.bundle)
    assert all(row.status != "verified" for row in record.refills)


def test_a_deadline_during_the_refill_makes_no_call() -> None:
    case = scenario()
    verifier = ScriptedVerifier(answers({"R1": "drop_conflict"}))
    result = case.run(verifier, remaining=lambda: 60.0 if not verifier.calls else 0.0)
    record = result.bundle.reference_verification
    assert len(verifier.calls) == 1
    assert record is not None and "cat-2" not in sent(result.bundle)
    assert not record.refills


def test_a_refused_job_reserves_and_sends_nothing() -> None:
    case = scenario()
    verifier = ScriptedVerifier()
    result = case.run(verifier, refusal=CLOUD_NOT_ALLOWED)
    assert result.status == "unavailable" and CLOUD_NOT_ALLOWED in (result.failure or "")
    assert verifier.calls == [] and result.bundle.references == ()


def test_the_failure_fallback_after_a_refill_sends_nothing() -> None:
    # A timeout after a refill: the fallback drops every reference, whatever the refill did.
    case = scenario()
    fallback = apply_reference_verdicts(
        case.bundle,
        verdicts=None,
        failure="stage_timeout",
        vlm_stage="verification",
        template_id="generation_reference_verify_v02",
        vlm_model=None,
        calls=0,
        reply_sha256s=(),
        max_refills=1,
        provider_id=None,
    )
    record = fallback.reference_verification
    assert record is not None and record.status == "unavailable" and record.refills == ()
    assert fallback.references == () and all(
        item.outcome != "sent" for item in fallback.allocations
    )
    assert case.is_verification(fallback)  # it re-derives, and it carries no refill row


# ------------------------------------------------------------------------------ forged steps


def _apply(case: Scenario, step: RefillResult, **extra: Any) -> GenerationReferenceBundle:
    rows = {"R1": ("drop_conflict", "r"), "R2": ("keep", "r")}
    return apply_reference_verdicts(
        case.bundle,
        verdicts=rows,
        failure=None,
        vlm_stage="verification",
        template_id="generation_reference_verify_v02",
        vlm_model="m",
        calls=2,
        reply_sha256s=("a" * 64, "b" * 64),
        refills=(step,),
        reserve=extra.pop("reserve", case.reserve),
        max_refills=extra.pop("max_refills", 1),
        provider_id=None,
    )


def good_step(**changes: Any) -> RefillResult:
    values: dict[str, Any] = {
        "keyword_id": "G1",
        "replaces_record_id": "cat-1",
        "status": "verified",
        "candidate_record_id": "cat-2",
        "reference_id": "R3",
        "verdict": "keep",
        "reason": "ok",
        "call": 2,
    }
    values.update(changes)
    return RefillResult(**values)


def test_the_baseline_step_of_the_forgery_tests_is_accepted() -> None:
    case = scenario()
    bundle = _apply(case, good_step())
    assert sent(bundle) == ["hat-1", "cat-2"]


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"replaces_record_id": "hat-1", "keyword_id": "G2"}, id="replaces_a_kept_one"),
        pytest.param({"candidate_record_id": "evil-9"}, id="candidate_outside_the_reserve"),
        pytest.param({"candidate_record_id": "hat-1"}, id="candidate_already_sent"),
        pytest.param({"keyword_id": "G2"}, id="candidate_of_another_keyword"),
        pytest.param({"reference_id": "R1"}, id="wire_id_collides_with_a_first_round_id"),
        pytest.param({"reference_id": "R2"}, id="wire_id_collides_with_a_kept_one"),
        pytest.param({"reference_id": None}, id="no_wire_id"),
        pytest.param({"verdict": None}, id="verified_without_a_verdict"),
        pytest.param({"verdict": "keep-all"}, id="unknown_verdict"),
    ],
)
def test_a_forged_refill_step_is_refused(changes: dict[str, Any]) -> None:
    case = scenario()
    with pytest.raises((GenerationReferenceError, ValueError)):
        _apply(case, good_step(**changes))


def test_a_candidate_with_the_image_of_a_sent_reference_is_refused_by_its_own_guard() -> None:
    # A reserve candidate under a NEW record id whose image is already in the bundle: the step
    # guard (not only the record validators) names the repeat.
    case = scenario()
    (first, *_) = case.bundle.references
    (candidate, *rest) = case.reserve
    twin = GenerationRefillCandidate(
        candidate.keyword_id,
        candidate.requirement_id,
        candidate.reference.model_copy(update={"reference_asset_id": first.reference_asset_id}),
        candidate.data,
    )
    assert twin.record_id == "cat-2"
    assert twin.reference.reference_asset_id != candidate.reference.reference_asset_id
    with pytest.raises(GenerationReferenceError, match="never repeats an image"):
        _apply(case, good_step(), reserve=(twin, *rest))


def test_a_refill_beyond_the_recorded_limit_is_refused() -> None:
    case = scenario()
    with pytest.raises((GenerationReferenceError, ValueError)):
        _apply(case, good_step(), max_refills=0)


def test_the_same_candidate_cannot_replace_two_references() -> None:
    case = scenario()
    first = good_step()
    second = good_step(reference_id="R4")
    with pytest.raises((GenerationReferenceError, ValueError)):
        apply_reference_verdicts(
            case.bundle,
            verdicts={"R1": ("drop_conflict", "r"), "R2": ("keep", "r"), "R3": ("keep", "r")},
            failure=None,
            vlm_stage="verification",
            template_id="generation_reference_verify_v02",
            vlm_model="m",
            calls=3,
            reply_sha256s=("a" * 64,) * 3,
            refills=(first, second),
            reserve=case.reserve,
            max_refills=2,
            provider_id=None,
        )


# ------------------------------------------------------------------------------ property

VERDICTS = ("keep", "drop_conflict", "drop_off_concept", "unknown")


@given(
    plan=st.lists(
        st.lists(st.sampled_from(VERDICTS), min_size=1, max_size=2), min_size=1, max_size=4
    ),
    refills=st.integers(min_value=0, max_value=3),
)
@hypothesis_settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
    derandomize=True,
)
def test_property_the_sent_set_is_the_kept_set_inside_every_limit(
    plan: list[list[str]], refills: int
) -> None:
    """Whatever the VLM answers: what is sent is exactly what was kept (first round, or a
    candidate of the same keyword that answered keep), nothing is sent twice, no limit is
    exceeded and the record re-derives."""

    case = scenario()

    def answer(ids: list[str], call: int) -> Any:
        row = plan[min(call, len(plan) - 1)]
        return reply(
            [(item, row[index % len(row)], f"reason {item}") for index, item in enumerate(ids)]
        )

    verifier = ScriptedVerifier(answer)
    result = case.run(verifier, refills=refills)
    verified = result.bundle
    record = verified.reference_verification
    assert result.status == "verified" and record is not None
    kept = {item.blob_id: item.verdict for item in record.verdicts}
    pool = {item.record_id: item for item in case.reserve}
    originals = {item.record_id: item for item in case.bundle.references}
    ids = sent(verified)
    assert len(ids) == len(set(ids)) <= case.bundle.cap
    for item in verified.references:
        assert kept[item.blob_id] == "keep"
        assert item.record_id in originals or (
            item.record_id in pool and pool[item.record_id].keyword_id in item.keyword_ids
        )
    per_keyword: dict[str, int] = {}
    for item in verified.references:
        for keyword in item.keyword_ids:
            per_keyword[keyword] = per_keyword.get(keyword, 0) + 1
    assert all(count <= 1 for count in per_keyword.values())  # the keyword limit
    tried: dict[str, int] = {}
    for row in record.refills:
        if row.candidate_record_id is not None:
            tried[row.keyword_id] = tried.get(row.keyword_id, 0) + 1
            assert pool[row.candidate_record_id].keyword_id == row.keyword_id
    assert all(count <= refills for count in tried.values())
    assert record.calls == len(verifier.calls) == len(record.reply_sha256s)
    assert case.is_verification(verified, refills=refills)
    if refills == 0:
        assert record.refills == ()


# ------------------------------------------------------------------------------ the Claude arm


class Sequenced(FakeClient):
    """A Claude client double that answers each call with the next scripted reply text."""

    def __init__(self, *texts: str) -> None:
        super().__init__(message(texts[0]))
        self.texts = list(texts)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return message(text)


def verdict_text(*entries: tuple[str, str]) -> str:
    return json.dumps(
        {"verdicts": [{"reference_id": i, "verdict": v, "reason": "r"} for i, v in entries]}
    )


def test_claude_refill_calls_are_counted_in_the_window_under_their_own_role(
    project_tmp: Path,
) -> None:
    case = scenario()
    fake = Sequenced(
        verdict_text(("R1", "drop_conflict"), ("R2", "keep")), verdict_text(("R3", "keep"))
    )
    verifier, store, _ = build(project_tmp, fake)
    result = case.run(verifier, provider_id="claude")
    record = result.bundle.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(result.bundle) == ["hat-1", "cat-2"] and record.provider_id == "claude"
    assert len(fake.calls) == 2 and window_used(store) == 2

    ledger_rows = rows(store)
    assert {role for _, role, _ in ledger_rows} == {CLAUDE_REFERENCE_VERIFY_ROLE}
    assert record.refills[0].call_id == ledger_rows[1][0]  # the refill's own booked call
    assert record.calls == 2 == len(record.reply_sha256s)
    assert case.is_verification(result.bundle, provider_id="claude")


def test_a_window_that_ends_before_the_refill_keeps_the_first_round_and_sends_no_candidate(
    project_tmp: Path,
) -> None:
    from tests.unit.test_claude_reference_verifier import arm_settings

    case = scenario()
    fake = Sequenced(verdict_text(("R1", "drop_conflict"), ("R2", "keep")))
    verifier, store, _ = build(project_tmp, fake, configured=arm_settings(max_window_calls=1))
    result = case.run(verifier, provider_id="claude")
    record = result.bundle.reference_verification
    assert result.status == "verified" and record is not None
    assert sent(result.bundle) == ["hat-1"]
    # PM answer Q2: the first-round verdicts stand and only the refill row is unavailable (the
    # verification as a whole is not).
    assert {item.reference_id: item.verdict for item in record.verdicts} == {
        "R1": "drop_conflict",
        "R2": "keep",
    }
    assert outcomes(result.bundle)["cat-1"] == "dropped_reference_conflict"
    assert outcomes(result.bundle)["cat-2"] == "dropped_by_keyword_limit"
    (row,) = record.refills
    assert row.status == "unavailable" and "window_exhausted" in (row.failure or "")
    assert row.drop_reason == "refill_verification_unavailable"
    assert len(fake.calls) == 1 and window_used(store) == 1  # the refused call never left


def test_an_exhausted_window_makes_the_whole_verification_unavailable_with_its_reason(
    project_tmp: Path,
) -> None:
    from tests.unit.test_claude_reference_verifier import arm_settings, ask

    case = scenario()
    fake = Sequenced(verdict_text(("R1", "keep"), ("R2", "keep")))
    verifier, _, _ = build(project_tmp, fake, configured=arm_settings(max_window_calls=1))
    ask(verifier)  # the one slot is gone
    result = case.run(verifier, provider_id="claude")
    assert result.status == "unavailable" and "window_exhausted" in (result.failure or "")
    assert result.bundle.references == ()
    assert len(fake.calls) == 1  # only the call that used the slot: no local fallback exists here


def test_a_job_outside_the_manifest_or_without_cloud_is_refused_before_any_call(
    project_tmp: Path,
) -> None:
    case = scenario()
    fake = Sequenced(verdict_text(("R1", "keep"), ("R2", "keep")))
    verifier, store, _ = build(project_tmp, fake)
    other = hashlib.sha256(b"not registered").hexdigest()
    for refusal in (
        verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=other),
        verifier.admission_refusal(allow_cloud=False, original_prompt_sha256=ORIGINAL_SHA),
    ):
        assert refusal is not None
        result = case.run(verifier, provider_id="claude", refusal=refusal)
        assert result.status == "unavailable" and refusal in (result.failure or "")
    assert fake.calls == [] and window_used_or_none(store) in (None, 0)


def window_used_or_none(store: Any) -> int | None:
    status = store.arm_window_status("999")
    return None if status is None else status.used
