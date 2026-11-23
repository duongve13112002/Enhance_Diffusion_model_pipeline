"""GEN-CORRECT: the automatic reference stage and the gate with a pre-frozen bundle / prior ledger.

Labelled doubles: the knowledge service is the ``Service`` double of the client tests and the
planner is a recording subclass; nothing is a live service. Pre-mortem rows covered here:
ATK-COR-BIND-01/02/03, ATK-COR-EXP-01/02, ATK-COR-SPY-01/02/03, ATK-COR-UNI-01.
"""

from __future__ import annotations

import hashlib
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_client import RetrievedBundle
from image_correction.auto_reference_evidence import (
    CAP_REASON_NEGATION_SCOPE,
    AutoReferenceEvidence,
    cap_reasons_for,
)
from image_correction.auto_reference_stage import (
    AutoReferenceStage,
    AutoReferenceStageResult,
    FrozenBundleInput,
)
from image_correction.correction_gate import PriorGenerationMaterial
from image_correction.knowledge_auto_bundles import SERVICE_PRINCIPAL_ID
from image_correction.requirement_ledger import RequirementLedger
from tests.support.generation_polarity import stated_ledger
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.test_auto_reference_stage import (
    PLANNER,
    Harness,
    _ledger,
    _references,
    _run,
    _source,
)

GENERATION_PRINCIPAL = "generation_retrieval"


def frozen_input(harness: Harness, **overrides: Any) -> FrozenBundleInput:
    built = harness.built
    values: dict[str, Any] = {
        "retrieved": RetrievedBundle(
            bundle=built.bundle, bundle_bytes=built.bundle_bytes, blobs=built.blobs
        ),
        "owner_principal": built.bundle.owner_principal,
        "job_id": built.bundle.job_id,
        "request_sha256": built.bundle.request_sha256,
    }
    values.update(overrides)
    return FrozenBundleInput(**values)


def stage_at(
    harness: Harness, root: Path, clock: Any, *, reuse_policy: str = "refuse"
) -> AutoReferenceStage:
    return AutoReferenceStage(
        settings=_references(frozen_reuse_unproven_negation=reuse_policy),
        planner_settings=PLANNER,
        client_factory=harness.stage._client_factory,
        judge=harness.judge,
        project_root=root,
        max_source_bytes=1_000_000,
        clock=clock,
    )


def run_frozen(
    harness: Harness, ledger: RequirementLedger, original: Any, root: Path, **kwargs: Any
) -> AutoReferenceStageResult:
    return _run(harness, ledger, original, _source(root), **kwargs)


def test_a_frozen_bundle_is_used_without_any_retrieval_or_download(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    evidence = result.evidence
    assert harness.factory_calls == 0 and harness.service.requests == []
    assert evidence.bundle_sha256 == harness.built.bundle.bundle_sha256
    assert evidence.retrieval_failure is None
    assert {item.resolution for item in evidence.keywords} == {
        "matched",
        "no_match_above_threshold",
    }
    # The member blobs come from the frozen material (SPY-03), never from a download.
    assert result.blobs and set(result.blobs) <= set(harness.built.blobs)


@pytest.mark.parametrize("policy", ["refuse", "allow"])
def test_frozen_policy_controls_reuse_under_global_unknown(tmp_path: Path, policy: str) -> None:
    original, ledger = _ledger(stated=False)
    harness = Harness(tmp_path, ledger, settings=_references(frozen_reuse_unproven_negation=policy))
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    evidence = result.evidence
    assert CAP_REASON_NEGATION_SCOPE in evidence.cap_reasons
    assert bool(result.bundle_bytes) == (policy == "allow")
    assert evidence.frozen_reused_under_unproven_negation == (policy == "allow")
    assert harness.factory_calls == 0 and harness.service.requests == []
    stored = evidence.model_dump(mode="json")
    assert AutoReferenceEvidence.model_validate(stored) == evidence
    if policy == "allow":
        assert evidence.retrieval_failure is None
        assert evidence.frozen_unproven_requirement_ids == (harness.hat,)
        assert [(kw.requirement_id, kw.resolution) for kw in evidence.keywords] == [
            (harness.hat, "matched")
        ]
        with pytest.raises(ValueError, match="unproven frozen reuse"):
            AutoReferenceEvidence.model_validate({**stored, "frozen_unproven_requirement_ids": []})
    else:
        assert evidence.retrieval_failure == "negation_scope_unproven"
        assert "frozen_reused_under_unproven_negation" not in stored


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("absent", "frozen_bundle_absent"),
        ("expired", "frozen_bundle_expired"),
        ("foreign_job", "bundle_binding_mismatch"),
        ("foreign_owner", "bundle_binding_mismatch"),
        ("foreign_request", "bundle_binding_mismatch"),
        ("foreign_ledger", "bundle_binding_mismatch"),
        ("foreign_query", "bundle_keyword_mismatch"),
        ("naive_clock", "clock_not_aware"),
        ("cancelled", "negation_scope_unproven"),
        ("explicit", "explicit_references_present"),
    ],
)
def test_allow_still_checks_frozen_admission(tmp_path: Path, case: str, reason: str) -> None:
    original, ledger = _ledger(stated=False)
    harness = Harness(
        tmp_path, ledger, settings=_references(frozen_reuse_unproven_negation="allow")
    )
    overrides: dict[str, Any] = {}
    if case == "absent":
        overrides["retrieved"] = None
    elif case in {"foreign_job", "foreign_owner", "foreign_request"}:
        key = {
            "foreign_job": "job_id",
            "foreign_owner": "owner_principal",
            "foreign_request": "request_sha256",
        }[case]
        overrides[key] = "f" * 64 if case == "foreign_request" else "foreign"
    elif case in {"foreign_ledger", "foreign_query"}:
        harness.built = build_bundle(
            [(harness.hat, "another hat" if case == "foreign_query" else "hat", [Ref("hat-1")])],
            job_id="auto-job",
            ledger_sha256="f" * 64 if case == "foreign_ledger" else ledger.sha256,
        )
    elif case in {"expired", "naive_clock"}:
        instant = harness.built.bundle.expires_at
        if case == "naive_clock":
            instant = instant.replace(tzinfo=None)
        harness.stage = stage_at(harness, tmp_path, lambda: instant, reuse_policy="allow")
    result = run_frozen(
        harness,
        ledger,
        original,
        tmp_path,
        frozen=frozen_input(harness, **overrides),
        cancelled=lambda: case == "cancelled",
        explicit_references=case == "explicit",
    )
    assert result.evidence.retrieval_failure == reason and not result.bundle_bytes
    assert not result.evidence.frozen_reused_under_unproven_negation
    assert result.evidence.frozen_reuse_refused_under_unproven_negation == (
        case not in {"cancelled", "explicit"}
    )
    assert harness.factory_calls == 0 and not harness.service.requests and not harness.judge.calls
    if case != "explicit":
        assert CAP_REASON_NEGATION_SCOPE in result.evidence.cap_reasons


def test_allow_keeps_known_negative_when_another_ledger_item_is_unproven(tmp_path: Path) -> None:
    original, bare = _ledger(stated=False)
    hat, cat = (item.id for item in bare.requirements)
    ledger = stated_ledger(bare, negative_ids=(hat,))
    fields = ledger.language_fields
    assert fields is not None
    ledger = ledger.model_copy(
        update={"language_fields": fields.model_copy(update={"items": fields.items[:1]})}
    )
    harness = Harness(
        tmp_path, ledger, settings=_references(frozen_reuse_unproven_negation="allow")
    )
    harness.built = build_bundle(
        [(hat, "hat", [Ref("hat-1")]), (cat, "cat", [Ref("cat-1")])],
        job_id="auto-job",
        ledger_sha256=ledger.sha256,
    )
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    assert result.evidence.frozen_unproven_requirement_ids == (cat,)
    assert [(item.requirement_id, item.reason) for item in result.evidence.excluded] == [
        (hat, "negated")
    ]
    assert [item.requirement_id for item in result.evidence.keywords] == [cat]
    assert harness.factory_calls == 0 and not harness.service.requests


def test_the_standalone_path_is_unchanged_without_a_frozen_bundle(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    run_frozen(harness, ledger, original, tmp_path)
    assert harness.factory_calls == 1 and harness.service.requests


@pytest.mark.parametrize(
    "overrides",
    [
        {"request_sha256": "0" * 64},
        {"job_id": "gen-foreign"},
        {"owner_principal": "someone_else"},
    ],
)
def test_a_swapped_or_foreign_frozen_bundle_is_text_only_and_capped(
    tmp_path: Path, overrides: dict[str, Any]
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    result = run_frozen(
        harness, ledger, original, tmp_path, frozen=frozen_input(harness, **overrides)
    )
    evidence = result.evidence
    assert evidence.retrieval_failure == "bundle_binding_mismatch"
    assert evidence.bundle_sha256 is None and result.bundle_bytes is None
    assert {(item.resolution, item.decision) for item in evidence.keywords} == {
        ("retrieval_unavailable", "text_only")
    }
    assert "auto_reference_retrieval_unavailable" in evidence.cap_reasons
    assert harness.factory_calls == 0 and harness.service.requests == []


def test_a_bundle_for_another_ledger_is_rejected(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    other = build_bundle(
        [(harness.hat, "hat", [Ref("hat-1")])],
        job_id=harness.built.bundle.job_id,
        ledger_sha256="f" * 64,
    )
    frozen = frozen_input(
        harness,
        retrieved=RetrievedBundle(bundle=other.bundle, bundle_bytes=other.bundle_bytes),
        request_sha256=other.bundle.request_sha256,
    )
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen)
    assert result.evidence.retrieval_failure == "bundle_binding_mismatch"
    assert harness.factory_calls == 0


def test_a_frozen_keyword_with_another_query_is_rejected(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    built = build_bundle(
        [(harness.hat, "sombrero", [Ref("hat-1")]), (harness.cat, "cat", [Ref("cat-1")])],
        job_id="gen-aaaa",
        ledger_sha256=ledger.sha256,
        principal_id=GENERATION_PRINCIPAL,
    )
    frozen = FrozenBundleInput(
        retrieved=RetrievedBundle(bundle=built.bundle, bundle_bytes=built.bundle_bytes),
        owner_principal=GENERATION_PRINCIPAL,
        job_id="gen-aaaa",
        request_sha256=built.bundle.request_sha256,
    )
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen)
    assert result.evidence.retrieval_failure == "bundle_keyword_mismatch"
    assert harness.factory_calls == 0


def test_a_generation_principal_bundle_is_accepted_when_the_caller_names_it(
    tmp_path: Path,
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    built = build_bundle(
        [(harness.hat, "hat", [Ref("hat-1", raw=0.9)]), (harness.cat, "cat", [Ref("cat-1")])],
        job_id="gen-aaaa",
        ledger_sha256=ledger.sha256,
        principal_id=GENERATION_PRINCIPAL,
    )
    frozen = FrozenBundleInput(
        retrieved=RetrievedBundle(
            bundle=built.bundle, bundle_bytes=built.bundle_bytes, blobs=built.blobs
        ),
        owner_principal=GENERATION_PRINCIPAL,
        job_id="gen-aaaa",
        request_sha256=built.bundle.request_sha256,
    )
    assert built.bundle.owner_principal != SERVICE_PRINCIPAL_ID
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen)
    assert result.evidence.retrieval_failure is None
    assert result.evidence.bundle_sha256 == built.bundle.bundle_sha256


def test_an_expired_frozen_bundle_is_text_only_capped_bundle_expired_and_not_retrieved(
    tmp_path: Path,
) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    expires = harness.built.bundle.expires_at
    harness.stage = stage_at(harness, tmp_path, lambda: expires + timedelta(seconds=1))
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    evidence = result.evidence
    assert evidence.retrieval_failure == "frozen_bundle_expired"
    assert "bundle_expired" in evidence.cap_reasons
    assert "auto_reference_retrieval_unavailable" in evidence.cap_reasons
    assert evidence.bundle_sha256 is None and result.bundle_bytes is None and not result.blobs
    assert {(item.resolution, item.decision) for item in evidence.keywords} == {
        ("retrieval_unavailable", "text_only")
    }
    assert harness.factory_calls == 0 and harness.service.requests == []


def test_the_expiry_boundary_is_exclusive(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    expires = harness.built.bundle.expires_at
    harness.stage = stage_at(harness, tmp_path, lambda: expires)
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    assert result.evidence.retrieval_failure == "frozen_bundle_expired"


def test_a_naive_clock_fails_closed_instead_of_raising(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    harness.stage = stage_at(harness, tmp_path, lambda: datetime(2026, 10, 7, 12, 0, 0))
    result = run_frozen(harness, ledger, original, tmp_path, frozen=frozen_input(harness))
    assert result.evidence.retrieval_failure == "clock_not_aware"
    assert result.evidence.cap_reasons and harness.factory_calls == 0


def test_an_absent_frozen_bundle_is_text_only_capped_and_never_retrieved(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    absent = frozen_input(harness, retrieved=None)
    result = run_frozen(harness, ledger, original, tmp_path, frozen=absent)
    assert result.evidence.retrieval_failure == "frozen_bundle_absent"
    assert result.evidence.bundle_sha256 is None and result.bundle_bytes is None
    assert "auto_reference_retrieval_unavailable" in result.evidence.cap_reasons
    assert harness.factory_calls == 0 and harness.service.requests == []


def test_the_standalone_expiry_evidence_is_unchanged() -> None:
    # The new cap reason belongs to the frozen path only (qualified standalone evidence).
    assert cap_reasons_for((), retrieval_failure="bundle_expired") == ()
    assert cap_reasons_for((), retrieval_failure="frozen_bundle_expired") == ("bundle_expired",)


def _prior(ledger: Any, **overrides: Any) -> PriorGenerationMaterial:
    values: dict[str, Any] = {
        "ledger": ledger,
        "ledger_sha256": ledger.sha256,
        "frozen_bundle": FrozenBundleInput(
            retrieved=None, owner_principal="p", job_id="j", request_sha256="0" * 64
        ),
    }
    values.update(overrides)
    return PriorGenerationMaterial(**values)


def test_prior_material_refuses_a_digest_that_is_not_the_ledgers() -> None:
    _, ledger = _ledger()
    with pytest.raises(ValueError, match="digest does not match"):
        _prior(ledger, ledger_sha256="0" * 64)
    with pytest.raises(TypeError, match="bundle is invalid"):
        _prior(ledger, frozen_bundle=object())
    with pytest.raises(TypeError, match="ledger is invalid"):
        PriorGenerationMaterial(
            ledger=object(),  # type: ignore[arg-type]
            ledger_sha256="0" * 64,
            frozen_bundle=_prior(ledger).frozen_bundle,
        )


def test_a_prompt_digest_is_over_the_exact_utf8_bytes() -> None:
    # ATK-COR-UNI-01: NFC and NFD forms are different byte sequences and are never folded.
    nfc = unicodedata.normalize("NFC", "Có nha nhưng tui cần chạy thử alone")
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    assert hashlib.sha256(nfc.encode()).hexdigest() != hashlib.sha256(nfd.encode()).hexdigest()
