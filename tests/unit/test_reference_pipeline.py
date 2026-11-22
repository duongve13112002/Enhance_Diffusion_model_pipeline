"""Reference-bundle integration tests for wire schema 0.5 and 0.6."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.reference_bundles import (
    BundleStatus,
    FrozenReferenceBundle,
    FrozenReferenceEntry,
)
from image_correction.reference_pipeline import (
    InputRefusalCode,
    ReferencePipelineError,
    bind_schema_05_request,
)
from image_correction.reference_pipeline import (
    bind_schema_06_request as _bind_schema_06_request,
)
from image_correction.references import (
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
)
from tests.support.store_transfer import fixture_store_policy, stamp_fixture_frozen

NOW = datetime(2026, 9, 19, 8, 0, tzinfo=UTC)


def bind_schema_06_request(*args, **kwargs):
    return _bind_schema_06_request(*args, transfer_reader_policy=fixture_store_policy(), **kwargs)


def _request(
    *,
    schema: str,
    bundle: FrozenReferenceBundle | None = None,
    explicit: tuple[str, ...] = (),
    allow_cloud: bool = False,
) -> dict[str, object]:
    prompt = "a lake at twilight"
    payload: dict[str, object] = {
        "schema_version": schema,
        "request_id": "request-1",
        "original_prompt": prompt,
        "enhanced_prompt": None,
        "source_image_id": "image-1",
        "source_sha256": "a" * 64,
        "source_size": {"width": 512, "height": 512},
        "user_selections": {},
        "explicit_reference_ids": explicit,
        "policy": {"max_reference_images": 8, "allow_cloud": allow_cloud},
        "provider_profile_id": "dev",
        "output_dir": "runs/request-1",
        "upstream_metadata": {"generator": "test"},
    }
    if schema == "0.6":
        payload["prompt_evidence"] = {
            "original": {
                "prompt_id": "prompt-1",
                "role": "original",
                "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "content_type": "text/plain",
                "declared_format": "natural_language",
                "detected_format": "natural_language",
                "parse_status": "parsed",
                "parser_name": "image_correction.safe_prompt_parser",
                "parser_revision": "prompt-envelope-v1",
                "source_locator_count": 1,
            }
        }
        payload["reference_bundle"] = (
            {
                "bundle_id": bundle.bundle_id,
                "snapshot_id": bundle.snapshot_id,
                "sha256": bundle.bundle_sha256,
                "knowledge_contract": "knowledge-v1",
                "frozen": True,
            }
            if bundle is not None
            else None
        )
    return payload


def _entry(name: str, role: ReferenceRole) -> FrozenReferenceEntry:
    return FrozenReferenceEntry(
        requirement_id="requirement-1",
        binding_id=f"binding-{name}",
        reference_asset_id=f"asset-{name}",
        reference_version_id=f"version-{name}",
        reference_sha256="c" * 64,
        reference_role=role,
        binding_strength=(
            BindingStrength.VERIFY_ONLY
            if role is ReferenceRole.VERIFICATION_ONLY
            else BindingStrength.MUST_MATCH
        ),
        allowed_transfers=frozenset() if role is ReferenceRole.VERIFICATION_ONLY else {"geometry"},
        source_assertion_id="assertion-1",
        selector="section=1",
        rights_policy_id=f"rights-{name}",
        rights_policy_version_id=f"rights-{name}-v1",
        rights_expires_at=None,
        granted_rights_actions=frozenset(),
        cloud_retention_allowed=None,
    )


def _binding(entry: FrozenReferenceEntry) -> ReferenceBinding:
    return ReferenceBinding(
        binding_id=entry.binding_id,
        requirement_id=entry.requirement_id,
        reference_asset_id=entry.reference_asset_id,
        reference_version_id=entry.reference_version_id,
        reference_sha256=entry.reference_sha256,
        reference_role=entry.reference_role,
        binding_strength=entry.binding_strength,
        decision=BindingDecision.ACCEPTED,
        reason_codes=("accepted",),
        matched_facts=(),
        conflicting_facts=(),
        unknown_facts=(),
        allowed_transfers=entry.allowed_transfers,
        prohibited_transfers=frozenset(),
        retrieval_scores={},
    )


def _bundle(*, status: BundleStatus = BundleStatus.READY) -> FrozenReferenceBundle:
    editor = _entry("editor", ReferenceRole.COMPONENT_EVIDENCE)
    verifier = _entry("verifier", ReferenceRole.VERIFICATION_ONLY)
    draft = FrozenReferenceBundle.model_construct(
        contract_version="reference_bundle_v1",
        bundle_id="bundle-pending",
        bundle_sha256="b" * 64,
        snapshot_id="snapshot-1",
        ledger_id="ledger-1",
        ledger_sha256="d" * 64,
        frozen_at=NOW,
        expires_at=NOW + timedelta(hours=1),
        cloud_retention_required=True,
        status=status,
        evaluated_bindings=(_binding(editor), _binding(verifier)),
        selected_entries=(editor, verifier),
        editor_projection=(editor,),
        cloud_editor_projection=(),
        verifier_projection=(editor, verifier),
        cloud_verifier_projection=(),
        unresolved_requirement_ids=(
            ("requirement-missing",) if status is BundleStatus.NEEDS_REVIEW else ()
        ),
    )
    return stamp_fixture_frozen(
        FrozenReferenceBundle.model_validate(
            draft.model_dump(mode="python")
            | {
                "bundle_id": draft.canonical_bundle_id,
                "bundle_sha256": draft.canonical_sha256,
            }
        )
    )


def test_schema_05_never_turns_on_retrieval() -> None:
    request = CorrectionRequest.model_validate(_request(schema="0.5"))

    context = bind_schema_05_request(request)

    assert context.automatic_retrieval_used is False
    assert context.bundle_id is None
    assert context.correction_request.schema_version == "0.5"


def test_schema_06_uses_destination_specific_frozen_projections() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(
        _request(schema="0.6", bundle=frozen, allow_cloud=True)
    )

    local = bind_schema_06_request(request, frozen, cloud_editor=False, evaluated_at=NOW)
    cloud = bind_schema_06_request(request, frozen, cloud_editor=True, evaluated_at=NOW)

    assert [item.reference_asset_id for item in local.editor_references] == ["asset-editor"]
    assert cloud.editor_references == ()
    assert [item.reference_asset_id for item in local.verifier_references] == [
        "asset-editor",
        "asset-verifier",
    ]
    assert cloud.verifier_references == ()
    assert local.correction_request.schema_version == "0.5"


def test_schema_06_rejects_missing_mismatched_or_unreviewed_bundle() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(_request(schema="0.6", bundle=frozen))
    with pytest.raises(ReferencePipelineError, match="unavailable"):
        bind_schema_06_request(request, None, cloud_editor=False, evaluated_at=NOW)
    with pytest.raises(ReferencePipelineError, match="integrity"):
        wrong = frozen.model_copy(update={"bundle_sha256": "e" * 64})
        bind_schema_06_request(request, wrong, cloud_editor=False, evaluated_at=NOW)
    review_bundle = _bundle(status=BundleStatus.NEEDS_REVIEW)
    review_request = CorrectionRequestV06.model_validate(
        _request(schema="0.6", bundle=review_bundle)
    )
    with pytest.raises(ReferencePipelineError, match="requires review"):
        bind_schema_06_request(
            review_request,
            review_bundle,
            cloud_editor=False,
            evaluated_at=NOW,
        )


def test_explicit_reference_bypasses_search_but_not_bundle_gates() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(
        _request(schema="0.6", bundle=frozen, explicit=("asset-editor",))
    )
    assert (
        bind_schema_06_request(request, frozen, cloud_editor=False, evaluated_at=NOW).bundle_id
        == frozen.bundle_id
    )

    rejected = CorrectionRequestV06.model_validate(
        _request(schema="0.6", bundle=frozen, explicit=("asset-denied",))
    )
    with pytest.raises(ReferencePipelineError, match="did not pass"):
        bind_schema_06_request(rejected, _bundle(), cloud_editor=False, evaluated_at=NOW)


def test_schema_06_without_bundle_accepts_only_no_reference_flow() -> None:
    request = CorrectionRequestV06.model_validate(_request(schema="0.6"))
    context = bind_schema_06_request(request, None, cloud_editor=False, evaluated_at=NOW)
    assert context.automatic_retrieval_used is False

    explicit = CorrectionRequestV06.model_validate(
        _request(schema="0.6", explicit=("asset-editor",))
    )
    with pytest.raises(ReferencePipelineError, match="require a rights-reviewed"):
        bind_schema_06_request(explicit, None, cloud_editor=False, evaluated_at=NOW)


def test_schema_06_rejects_cloud_projection_when_request_policy_disallows_cloud() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(_request(schema="0.6", bundle=frozen))

    with pytest.raises(ReferencePipelineError, match="disallowed"):
        bind_schema_06_request(request, frozen, cloud_editor=True, evaluated_at=NOW)


def test_schema_06_rejects_model_copy_projection_tampering_at_bind_boundary() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(_request(schema="0.6", bundle=frozen))
    tampered = frozen.model_copy(update={"editor_projection": ()})

    with pytest.raises(ReferencePipelineError, match="integrity"):
        bind_schema_06_request(request, tampered, cloud_editor=False, evaluated_at=NOW)


def test_schema_06_rejects_bundle_after_bounded_rights_expiry() -> None:
    frozen = _bundle()
    request = CorrectionRequestV06.model_validate(_request(schema="0.6", bundle=frozen))

    with pytest.raises(ReferencePipelineError, match="rights evidence has expired"):
        bind_schema_06_request(
            request,
            frozen,
            cloud_editor=False,
            evaluated_at=NOW + timedelta(hours=1),
        )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("time", InputRefusalCode.REFERENCE_TIME_INVALID),
        ("cloud", InputRefusalCode.CLOUD_DISALLOWED),
        ("unbound", InputRefusalCode.UNBOUND_BUNDLE),
        ("explicit_bundle", InputRefusalCode.EXPLICIT_BUNDLE_REQUIRED),
        ("unavailable", InputRefusalCode.BUNDLE_UNAVAILABLE),
        ("integrity", InputRefusalCode.BUNDLE_INTEGRITY),
        ("identity", InputRefusalCode.BUNDLE_IDENTITY),
        ("review", InputRefusalCode.BUNDLE_REVIEW),
        ("expired", InputRefusalCode.BUNDLE_EXPIRED),
        ("explicit", InputRefusalCode.EXPLICIT_REFERENCE_REFUSED),
    ],
)
def test_reference_refusal_reports_the_exact_safe_code(
    case: str, expected: InputRefusalCode
) -> None:
    frozen = _bundle(status=BundleStatus.NEEDS_REVIEW) if case == "review" else _bundle()
    bundle_identity = None if case in {"unbound", "explicit_bundle"} else frozen
    explicit = ("asset-denied",) if case in {"explicit", "explicit_bundle"} else ()
    request = CorrectionRequestV06.model_validate(
        _request(schema="0.6", bundle=bundle_identity, explicit=explicit)
    )
    supplied = None if case in {"unavailable", "explicit_bundle"} else frozen
    if case == "integrity":
        supplied = frozen.model_copy(update={"editor_projection": ()})
    if case == "identity":
        assert request.reference_bundle is not None
        request = request.model_copy(
            update={
                "reference_bundle": request.reference_bundle.model_copy(update={"sha256": "e" * 64})
            }
        )
    evaluated = (
        NOW.replace(tzinfo=None)
        if case == "time"
        else NOW + timedelta(hours=1)
        if case == "expired"
        else NOW
    )
    with pytest.raises(ReferencePipelineError) as caught:
        bind_schema_06_request(
            request, supplied, cloud_editor=case == "cloud", evaluated_at=evaluated
        )
    assert caught.value.reason_code is expected
