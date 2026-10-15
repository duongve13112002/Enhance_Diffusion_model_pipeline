"""Real decision bytes and durable registration over labelled CPU-only doubles."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewDecisionFile,
    OperatorReviewError,
    _parent_failure_outcome,
    _SupportDecisionFile,
    parse_operator_review_decision,
    preview_reviewed_support,
    register_human_reviewed_plan,
)
from image_correction.wp8_evaluation import WP8EvaluationError, parse_plan_decision
from tests.unit.reviewed_placement_fixtures import placement_fixture
from tests.unit.test_reviewed_fork import SAM
from tests.unit.test_support_preview_operator import SamDouble, child, reviewed_decision


@pytest.fixture
def project_tmp(tmp_path: Path) -> Path:
    """Keep the existing durable harness inside this run's explicit basetemp."""
    return tmp_path


def test_codec_import_origin_is_the_selected_source_tree(pytestconfig: pytest.Config) -> None:
    expected = Path(pytestconfig.getini("pythonpath")[0]) / "image_correction" / "__init__.py"
    assert Path(image_correction.__file__).resolve() == expected.resolve()


def decision_document(
    review: HumanPlanReview | None = None, *, version: int = 3, count: int = 1
) -> dict[str, Any]:
    """An operator's JSON document; all identifiers/digests here are test-only."""
    if review is None:
        support: dict[str, Any] = {
            "evidence_id": "evidence-1",
            "plan_sha256": "a" * 64,
            "source_image_id": "source-1",
            "source_sha256": "b" * 64,
            "config_sha256": "c" * 64,
            "policy_sha256": "d" * 64,
            "reviewed_by": "reviewer-1",
            "reviewed": True,
            "frozen": True,
            "accepted_candidates": {},
            "approved_placement_region_ids": [],
            "approved_global_region_ids": [],
            "protected_masks": [],
            "protected_evidence_complete": True,
            "plural_candidates": {
                "region-1": {
                    "region_id": "region-1",
                    "candidate_ids": [f"c-{index}" for index in range(count)],
                    "sam_response_sha256": "e" * 64,
                    "approve_envelope": False,
                }
            },
            "preview_artifact_id": "preview-1",
            "preview_sha256": "f" * 64,
        }
        value: dict[str, Any] = {
            "job_id": "job-1",
            "actor_id": "actor-1",
            "reviewer_id": "reviewer-1",
            "expected_job_etag": "a" * 64,
            "expected_bundle_sha256": "b" * 64,
            "approved_plan_sha256": "a" * 64,
            "authorization_id": "authorization-1",
            "idempotency_key": "decision-1",
            "service_id": "editor-1",
            "capability_id": "capability-1",
            "reviewed_at": "2026-10-05T00:00:00Z",
            "editor_seed": 1729,
        }
    else:
        value = {
            key: getattr(review, key)
            for key in OperatorReviewDecisionFile.model_fields
            if hasattr(review, key)
        }
        value["reviewed_at"] = review.reviewed_at.isoformat()
        evidence = review.support_evidence
        # v1-v3 documents never carry the v4-only relation field (N055).
        support = {
            key: getattr(evidence, key)
            for key in _SupportDecisionFile.model_fields
            if key != "relation_envelopes"
        }
        support["accepted_candidates"] = {
            key: {
                "candidate_id": approval.candidate_id,
                "sam_response_sha256": approval.sam_response_sha256,
            }
            for key, approval in evidence.accepted_candidates.items()
        }
        support["plural_candidates"] = {
            key: approval.model_dump(mode="json")
            for key, approval in evidence.plural_candidates.items()
        }
        for key in (
            "approved_placement_region_ids",
            "approved_global_region_ids",
            "protected_masks",
        ):
            support[key] = list(support[key])
    if version < 3:
        for key in ("plural_candidates", "preview_artifact_id", "preview_sha256"):
            del support[key]
    value.update(
        schema_version=f"correction-operator-review-v{version}",
        reviewed_plan_confirmed=True,
        support_scope_confirmed=True,
        rights_confirmed=True,
        support_evidence=support,
        expected_sam_provenance=SAM.model_dump(mode="json"),
    )
    if version >= 2:
        value["reference_images"] = []
    return value


def encoded(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize("count", [1, 6])
def test_plural_bytes_parse_through_operator_and_wp8(count: int) -> None:
    payload = encoded(decision_document(count=count))
    parsed = parse_operator_review_decision(payload, max_bytes=len(payload))
    assert parse_plan_decision(payload, max_bytes=len(payload)) == parsed
    approval = parsed.support_evidence.plural_candidates["region-1"]
    assert approval.candidate_ids == tuple(f"c-{index}" for index in range(count))


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 6])
async def test_plural_bytes_register_and_resolve_exact_frozen_all_set(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    executor = SamDouble(count=count)
    try:
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=executor
        )
        expected = reviewed_decision(h, decision, receipt)
        payload = encoded(decision_document(expected))
        parsed = parse_operator_review_decision(payload, max_bytes=len(payload))
        assert parsed == expected == parse_plan_decision(payload, max_bytes=len(payload))
        authorization_id, created = register_human_reviewed_plan(
            h.composition, parsed, evaluated_at=datetime.now(UTC)
        )
        assert created is True
        resolved = h.composition.registry.resolve(authorization_id, actor_id=parsed.actor_id)
        assert resolved.support_request.evidence.plural_candidates == (
            expected.support_evidence.plural_candidates
        )
        assert h.composition.registry.resolve_authority(resolved).job_id == packet.job_id
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
        assert executor.calls == 1  # Registration/resolution uses frozen SAM evidence.
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate_ids", [["c-0"], ["c-0", "c-1", "fake"], ["fake", "c-1"]])
async def test_plural_bytes_mismatched_frozen_set_never_authorizes(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    candidate_ids: list[str],
) -> None:
    h, decision, packet = await child(project_tmp, project_root, monkeypatch)
    executor = SamDouble(count=2)
    try:
        receipt = preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=executor
        )
        value = decision_document(reviewed_decision(h, decision, receipt))
        value["support_evidence"]["plural_candidates"]["region-1"]["candidate_ids"] = candidate_ids
        payload = encoded(value)
        parsed = parse_plan_decision(payload, max_bytes=len(payload))
        with pytest.raises(OperatorReviewError, match="plural_candidate_set_mismatch"):
            register_human_reviewed_plan(h.composition, parsed, evaluated_at=datetime.now(UTC))
        assert h.runtime.store.authorization_for_job_route(packet.job_id, parsed.service_id) is None
        assert h.runtime.store.candidates_for_job(packet.job_id) == ()
        assert executor.calls == 1
    finally:
        await h.runtime.close()


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "nonfinite",
        "wrong_item",
        "extra",
        "nested_extra",
        "empty",
        "repeated",
        "nested_bool_string",
    ],
)
def test_plural_bytes_malformed_decisions_refuse_with_existing_error_mapping(fault: str) -> None:
    value = decision_document(count=6)
    approval = value["support_evidence"]["plural_candidates"]["region-1"]
    if fault == "wrong_item":
        approval["candidate_ids"][2] = 123
    elif fault == "extra":
        value["extra"] = True
    elif fault == "nested_extra":
        approval["extra"] = True
    elif fault == "empty":
        approval["candidate_ids"] = []
    elif fault == "repeated":
        approval["candidate_ids"] = ["c-0", "c-0"]
    elif fault == "nested_bool_string":
        approval["approve_envelope"] = "false"
    payload = encoded(value)
    if fault == "duplicate":
        payload = payload.replace(b'"job_id": "job-1"', b'"job_id": "job-1", "job_id": "job-2"')
    elif fault == "nonfinite":
        payload = payload.replace(b'"editor_seed": 1729', b'"editor_seed": NaN')
    with pytest.raises(OperatorReviewError):
        parse_operator_review_decision(payload, max_bytes=len(payload))
    with pytest.raises(WP8EvaluationError) as caught:
        parse_plan_decision(payload, max_bytes=len(payload))
    assert isinstance(caught.value.__cause__, OperatorReviewError)


@pytest.mark.parametrize("version", [1, 2, 3])
@pytest.mark.parametrize("fault", ["seed_string", "seed_bool", "confirm_string", "review_int"])
def test_all_versions_keep_strict_scalar_refusals(version: int, fault: str) -> None:
    value = decision_document(version=version)
    if fault == "seed_string":
        value["editor_seed"] = "1729"
    elif fault == "seed_bool":
        value["editor_seed"] = True
    elif fault == "confirm_string":
        value["rights_confirmed"] = "true"
    else:
        value["support_evidence"]["reviewed"] = 1
    with pytest.raises(OperatorReviewError, match="invalid"):
        parse_operator_review_decision(encoded(value), max_bytes=65_536)


@pytest.mark.parametrize("version", [1, 2])
def test_legacy_bytes_keep_lax_datetime_and_strict_seed_semantics(version: int) -> None:
    value = decision_document(version=version)
    value["reviewed_at"] = 0  # Previously accepted by the non-strict operator datetime.
    previous = OperatorReviewDecisionFile.model_validate(json.loads(encoded(value)))
    parsed = parse_operator_review_decision(encoded(value), max_bytes=65_536)
    assert parsed == previous.to_human_decision()
    assert parsed.reviewed_at == datetime(1970, 1, 1, tzinfo=UTC)
    assert parsed.editor_seed == 1729


@pytest.mark.parametrize("version", [2, 3])
def test_reference_locator_fields_keep_their_existing_strictness(version: int) -> None:
    value = decision_document(version=version)
    locator = {
        "reference_asset_id": "reference-1",
        "image_id": "image-1",
        "path": "runs/test-owned-locator.png",
    }
    value["reference_images"] = [locator]
    parsed = parse_operator_review_decision(encoded(value), max_bytes=65_536)
    assert parsed.reference_images[0].path == locator["path"]
    previous_value = deepcopy(value)
    for approval in previous_value["support_evidence"].get("plural_candidates", {}).values():
        approval["candidate_ids"] = tuple(approval["candidate_ids"])
    assert OperatorReviewDecisionFile.model_validate(previous_value).to_human_decision() == parsed
    for key in locator:
        for alternate in (123, True, None):
            invalid = deepcopy(previous_value)
            invalid["reference_images"][0][key] = alternate
            with pytest.raises(ValueError):
                OperatorReviewDecisionFile.model_validate(invalid)
            with pytest.raises(OperatorReviewError):
                parse_operator_review_decision(encoded(invalid), max_bytes=65_536)


@pytest.mark.parametrize("version", [1, 2])
def test_legacy_versions_still_refuse_plural_fields(version: int) -> None:
    value = decision_document()
    value["schema_version"] = f"correction-operator-review-v{version}"
    if version == 1:
        del value["reference_images"]
    with pytest.raises(OperatorReviewError, match="invalid"):
        parse_operator_review_decision(encoded(value), max_bytes=65_536)


def test_decision_bytes_bounds_and_json_failures_remain_closed() -> None:
    payload = encoded(decision_document())
    invalid_payloads: tuple[Any, ...] = (
        b"",
        payload[:-1],
        b"\xff",
        b"null",
        b"[]",
        None,
        payload.decode(),
        bytearray(payload),
    )
    for invalid in invalid_payloads:
        with pytest.raises(OperatorReviewError):
            parse_operator_review_decision(invalid, max_bytes=len(payload))
    with pytest.raises(OperatorReviewError, match="bound"):
        parse_operator_review_decision(payload, max_bytes=len(payload) - 1)
    for invalid_limit in (0, -1, True):
        with pytest.raises(ValueError, match="byte limit"):
            parse_operator_review_decision(payload, max_bytes=invalid_limit)


@given(
    st.lists(
        st.from_regex(r"[a-z][a-z0-9]{0,12}", fullmatch=True), min_size=1, max_size=6, unique=True
    )
)
def test_generated_plural_json_arrays_preserve_complete_ordered_ids(
    candidate_ids: list[str],
) -> None:
    value = decision_document()
    value["support_evidence"]["plural_candidates"]["region-1"]["candidate_ids"] = candidate_ids
    payload = encoded(value)
    parsed = parse_operator_review_decision(payload, max_bytes=len(payload))
    assert parsed.support_evidence.plural_candidates["region-1"].candidate_ids == tuple(
        candidate_ids
    )


@given(st.one_of(st.integers(), st.booleans(), st.none(), st.lists(st.text(), max_size=2)))
def test_generated_plural_candidate_scalars_never_coerce(invalid_id: object) -> None:
    value = decision_document()
    value["support_evidence"]["plural_candidates"]["region-1"]["candidate_ids"] = [invalid_id]
    with pytest.raises(OperatorReviewError):
        parse_operator_review_decision(encoded(value), max_bytes=65_536)


@pytest.mark.parametrize("version", [1, 2, 3])
def test_every_decision_field_preserves_its_existing_python_strictness(version: int) -> None:
    """Only JSON array representation of strict candidate tuples may differ."""
    original = decision_document(version=version)

    def paths(value: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
        result = []
        for key, item in value.items():
            path = (*prefix, key)
            result.append(path)
            if isinstance(item, dict):
                result.extend(paths(item, path))
        return result

    alternates: tuple[Any, ...] = (None, True, 1, 1.5, "1", [], {})
    for path in paths(original):
        for alternate in alternates:
            value = deepcopy(original)
            owner = value
            for key in path[:-1]:
                owner = owner[key]
            owner[path[-1]] = alternate
            python_value = deepcopy(value)
            support = python_value.get("support_evidence")
            plural = support.get("plural_candidates") if isinstance(support, dict) else None
            for approval in plural.values() if isinstance(plural, dict) else ():
                if isinstance(approval, dict) and isinstance(approval.get("candidate_ids"), list):
                    approval["candidate_ids"] = tuple(approval["candidate_ids"])
            try:
                previous = OperatorReviewDecisionFile.model_validate(
                    python_value
                ).to_human_decision()
            except (OperatorReviewError, TypeError, ValueError):
                with pytest.raises(OperatorReviewError):
                    parse_operator_review_decision(encoded(value), max_bytes=65_536)
            else:
                assert parse_operator_review_decision(encoded(value), max_bytes=65_536) == previous


def test_sibling_generic_fork_parser_refuses_valid_pending_placement_evidence() -> None:
    """The generic fork intentionally excludes the dedicated placement acceptance path."""
    value = placement_fixture()
    with pytest.raises(OperatorReviewError):
        _parent_failure_outcome(
            value.stopped_evidence_bytes,
            value.proposal.parent_job_id,
            allow_reviewed_ledger=True,
        )


@pytest.mark.parametrize("depth", [100_000])
def test_deeply_nested_decision_and_stored_json_refuse_instead_of_crashing(depth: int) -> None:
    from image_correction.correction_review_operator import _strict_json as operator_json
    from image_correction.reviewed_authorizations import _strict_json as stored_json

    nested = b"[" * depth + b"]" * depth
    document = b'{"schema_version":' + nested + b"}"
    # Fork-packet and stored-bundle readers share this loader without an outer handler.
    with pytest.raises(OperatorReviewError, match="invalid JSON"):
        operator_json(document)
    with pytest.raises(OperatorReviewError, match="invalid"):
        parse_operator_review_decision(document, max_bytes=len(document))
    with pytest.raises(WP8EvaluationError):
        parse_plan_decision(document, max_bytes=len(document))
    with pytest.raises(ValueError, match="nesting is too deep"):
        stored_json(b'{"a":' + nested + b"}")


class _NestedBundleStoreDouble:
    """Labelled test double: one stored plan-review bundle whose bytes nest too deeply."""

    def __init__(self, payload: bytes) -> None:
        from types import SimpleNamespace

        from image_correction.correction_jobs import CorrectionArtifactKind

        self._payload = payload
        self._record = SimpleNamespace(
            kind=CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            artifact_id="bundle-1",
            size_bytes=len(payload),
        )

    def artifacts_for_job(self, _job_id: str) -> list[Any]:
        return [self._record]

    def placement_for_child(self, _job_id: str) -> None:
        return None

    def get_job(self, _job_id: str) -> None:
        # No stored job: the route-0 plan-review bundle is read (decision 287a).
        return None

    def read_artifact(self, _artifact_id: str) -> bytes:
        return self._payload


def test_sibling_stored_byte_decoders_refuse_deep_nesting_with_their_error_class() -> None:
    from image_correction.reviewed_authorizations import (
        ReviewedAuthorizationError,
        ReviewedExecutionRegistry,
        decode_reviewed_execution_authorization,
    )
    from image_correction.reviewed_placement import decode_proposal
    from image_correction.reviewed_plan_lineage import decode_lineage

    depth = 5_000
    raw = b'{"a":' + b"[" * depth + b"]" * depth + b"}"
    with pytest.raises(ReviewedAuthorizationError, match="authorization payload is invalid"):
        decode_reviewed_execution_authorization(raw)
    with pytest.raises(ValueError, match="nesting is too deep"):
        decode_lineage(raw)
    with pytest.raises(ValueError, match="nesting is too deep"):
        decode_proposal(raw, max_bytes=len(raw))
    # The registry's stored-bundle reader is driven directly over a labelled store double.
    registry = object.__new__(ReviewedExecutionRegistry)
    registry._store = _NestedBundleStoreDouble(raw)  # type: ignore[assignment]
    registry._resolved = None  # type: ignore[assignment]
    with pytest.raises(ReviewedAuthorizationError, match="planning review evidence is invalid"):
        registry._stored_review_binding("job-1", cast(Any, None))
