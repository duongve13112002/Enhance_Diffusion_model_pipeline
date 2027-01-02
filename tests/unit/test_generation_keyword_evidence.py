"""Producer, stored-record and S25 tests for a wholly refused cohort."""

from __future__ import annotations

import ast
from dataclasses import replace
from functools import cache
from inspect import getsource
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import generation_keyword_evidence as evidence
from image_correction.generation_keyword_evidence import (
    NO_REQUESTABLE_KEYWORDS,
    KeywordDecision,
    keyword_decision_record,
    no_request_resolution,
    reference_stage_record,
    valid_reference_stage_record,
)
from image_correction.generation_references import build_generation_bundle, reference_trim_record
from image_correction.generation_retrieval import keyword_decisions, retrieve_generation_references
from image_correction.generation_untrusted_keywords import JudgeOutcome, apply_judgement
from scripts.r3_e2e import list_zero_reference_jobs as reasons
from scripts.r3_e2e import preflight_check as preflight
from scripts.r3_e2e import previous_job_gate as gate
from tests.support.source_edit import SourceEdit, source_edit  # noqa: F401  (a fixture)
from tests.unit.test_generation_pipeline_failures import dated, finished, retrieval_setup
from tests.unit.test_r3_previous_job_gate import gate_config

JOB = "gen-cohort"
PROMPT = "a" * 64
BUNDLE = "b" * 64
ROWS = (KeywordDecision("original", "req-one", "G1", "judge_not_plain"),)


def _record() -> dict[str, Any]:
    decisions = keyword_decision_record(
        ROWS, job_id=JOB, prompt_sha256=PROMPT, bundle_sha256=BUNDLE
    )
    return {
        "original_prompt_sha256": PROMPT,
        "merged_vlm": {"retrieval": {"status": "ok", "sent": 0}},
        "retrieval": {
            "status": "text_only",
            "references": 0,
            "failure": None,
            "bundle_sha256": BUNDLE,
            "reference_trim": reference_trim_record(
                bundle_sha256=BUNDLE, limit=None, sent=[], allocations=()
            ),
            "keyword_decisions": decisions,
            "keyword_resolution": no_request_resolution(decisions, len(ROWS)),
            "keyword_judge": {"requested": 0},
        },
    }


@pytest.mark.parametrize(
    "module",
    [
        "openai_merged_primary",
        "openai_reader_provider",
        "openai_requirement_provider",
        "merged_vlm_service",
        "claude_merged_primary",
        "gemini_merged_primary",
        # The admission side of the three lanes: ledger, controller, manifest, window, media.
        "openai_vlm_ledger",
        "openai_audit_enhancement",
        "route_a_reply_capture",
        "gemini_visual_transport",
        "openai_vlm_provider",
        "openai_vlm_media",
        "gemini_vlm_ledger",
        "gemini_vlm_manifest",
        "claude_escalation",
        "claude_call_ledger",
        "claude_arm_manifest",
        "arm_window_store",
        "job_manifest",
        "verifier_attestation",
        "generation_media_authority",
        "rights_classes",
        # What the judge's reply, the prompt text and the transferred text must look like.
        "count_reader",
        "prompts",
        "auto_reference_safety",
    ],
)
def test_a_change_of_one_deciding_module_makes_the_reference_record_stale(
    module: str,
    source_edit: SourceEdit,  # noqa: F811
) -> None:
    binding = {"job_id": JOB, "profile_sha256": PROMPT, "bundle_sha256": BUNDLE}
    record = reference_stage_record(binding)
    assert valid_reference_stage_record(record, **binding)
    source_edit(f"{module}.py")
    assert not valid_reference_stage_record(record, **binding)


@pytest.mark.parametrize(
    "module",
    ["generation_reference_second_look", "merged_reference_leak", "merged_vlm_equivalence"],
)
def test_a_change_of_a_candidate_stage_module_leaves_the_reference_record_valid(
    module: str,
    source_edit: SourceEdit,  # noqa: F811
) -> None:
    binding = {"job_id": JOB, "profile_sha256": PROMPT, "bundle_sha256": BUNDLE}
    record = reference_stage_record(binding)
    source_edit(f"{module}.py")
    assert valid_reference_stage_record(record, **binding)


PACKAGE = Path(evidence.__file__).parent
# A module defining one of these admits or refuses something; whether it is a stored reference
# decision is then stated by the scope or by the exemption below.
ADMISSION_NAMES = frozenset(
    {
        "admission_refusal",
        "admit_primary_job",
        "admits",
        "admitted",
        "allows",
        "authorize",
        "dispatch",
        "permits",
        "require_batch_capacity",
        "reserve",
    }
)
NOT_A_REFERENCE_DECISION = {
    "concept_provider_clients": "the SAM concept call of the count route, not a reference",
    "correction_jobs": "the edit job store",
    "correction_pipeline": "the edit job pipeline",
    "count_qualification": "qualifies the candidate count route",
    "generation_count_reader": "reads the count of a candidate",
    "generation_request_images": "size limits of the corrective edit of a candidate",
    "merged_reference_leak": "judges the rewritten prompt and the candidate, not a reference",
    "merged_vlm_equivalence": "judges the rewritten edit prompt, not a reference",
    "model_memory_stage": "asks the model-memory confirmers; reached only through lane settings",
    "openai_identity_judge": "compares a candidate with an admitted reference",
    "openai_image_backend": "admits an image generation or edit call",
    "planning_dispatch": "admits an edit whose planning is incomplete",
    "resources": "admits a resident model to RAM and VRAM budgets",
}


@cache
def _statements(name: str) -> tuple[ast.AST, ...]:
    """The imports and function definitions of one package module, at any depth."""
    kinds = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef)
    tree = ast.parse((PACKAGE / f"{name}.py").read_text(encoding="utf-8"))
    return tuple(node for node in ast.walk(tree) if isinstance(node, kinds))


def _imports(name: str) -> set[str]:
    """Package modules ``name`` imports anywhere, lazily or for types too."""
    found: set[str] = set()
    for node in _statements(name):
        if isinstance(node, ast.ImportFrom):
            module = (node.module or "").removeprefix("image_correction").lstrip(".")
            found |= {module} if module else {item.name for item in node.names}
        elif isinstance(node, ast.Import):
            found |= {item.name.removeprefix("image_correction.") for item in node.names}
    return {item for item in found if (PACKAGE / f"{item}.py").is_file()}


def _admits(name: str) -> bool:
    return any(
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in ADMISSION_NAMES
        for node in _statements(name)
    )


def _named_modules(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    named: set[str] = set()
    original = Path.read_bytes

    def watched(path: Path) -> bytes:
        named.add(path.stem)
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", watched)
        # ``__wrapped__``: the real function without its per-process cache.
        evidence._reference_source_sha256.__wrapped__()
    return named


def test_resume_fingerprint_binds_the_reference_judge_and_its_reply_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _named_modules(monkeypatch) >= {
        "auto_reference_artifacts",
        "auto_reference_audit",
        "auto_reference_judge_receipt",
        "auto_reference_split_replay",
        "auto_reference_stage",
        "reference_judge_providers",
        "reviewed_authorizations",
    }


def test_every_admission_module_the_reference_scope_reaches_is_named_or_exempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule: a module is in the scope exactly when its bytes can change which stored reference
    # decision is admitted. The walk starts at the named modules and passes on only through
    # admission modules, so a ledger, manifest or controller that is split or added must be named.
    named = _named_modules(monkeypatch)
    exempt = set(NOT_A_REFERENCE_DECISION)
    seen = set(named)
    work = sorted(named)
    reached: set[str] = set()
    while work:
        found = {item for item in _imports(work.pop()) - seen if _admits(item)}
        seen |= found
        reached |= found
        work += sorted(found - exempt)
    assert reached - exempt == set()
    assert not named & exempt and "generation_reference_second_look" not in named
    # No exemption outlives its module, and the walk sees real admission modules.
    assert reached >= {item for item in exempt if _admits(item)}
    assert {"openai_vlm_ledger", "gemini_vlm_ledger", "claude_call_ledger"} <= {
        item for item in named if _admits(item)
    }


def test_the_reference_scope_names_every_lane_module_its_lanes_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A merged or OpenAI lane module that is split or added enters the scope with its importer.
    lanes = (
        "openai_merged_primary",
        "openai_reader_provider",
        "openai_requirement_provider",
        "merged_vlm_generation",
        "merged_vlm_service",
    )
    needed = set(lanes).union(*(_imports(lane) for lane in lanes))
    needed = {name for name in needed if name.startswith(("merged_", "openai_"))}
    assert len(needed) > len(lanes)
    assert needed - set(NOT_A_REFERENCE_DECISION) <= _named_modules(monkeypatch)


def _called_binding_modules(function: Any) -> dict[str, str]:
    """Resolve the named call targets of a concrete factory, including its local imports."""

    statements = tuple(ast.walk(ast.parse(dedent(getsource(function)))))
    calls = {
        node.func.id
        for node in statements
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    bindings = {name: getattr(function.__globals__.get(name), "__module__", "") for name in calls}
    for node in statements:
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            module = f"image_correction.{node.module}" if node.level == 1 else node.module
            bindings.update(
                (item.asname or item.name, module)
                for item in node.names
                if (item.asname or item.name) in calls
            )
    return {
        call: module.removeprefix("image_correction.")
        for call, module in bindings.items()
        if module.startswith("image_correction.")
    }


def test_the_reference_scope_covers_the_concrete_factories_registry_and_reply_callbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import generation_pipeline_runtime as runtime
    from image_correction import openai_reference_verifier as openai_reference
    from image_correction import route_a_provider, route_a_reply_capture, vlm_providers
    from image_correction.gemini_generation_verifiers import (
        GeminiGenerationVerifier,
        gemini_generation_verifier_from_settings,
    )

    named = _named_modules(monkeypatch)
    paths = (
        (runtime.concept_selection_stage_from_settings, {"route_a_provider_from_registry"}),
        (route_a_provider.route_a_provider_from_registry, {"provider_from_registry"}),
        (
            runtime.reference_verifier_from_settings,
            {
                "qwen_reference_verifier",
                "claude_reference_verifier_from_settings",
                "gemini_generation_verifier_from_settings",
                "openai_reference_verifier_from_settings",
            },
        ),
        (openai_reference.openai_reference_verifier_from_settings, {"role_provider"}),
        (gemini_generation_verifier_from_settings, {"gemini_provider_from_settings"}),
        (GeminiGenerationVerifier._call, {"reservation_refused"}),
        (route_a_reply_capture._CapturingMessages.__init__, {"classify_message"}),
    )
    for caller, required_calls in paths:
        bindings = _called_binding_modules(caller)
        assert required_calls <= bindings.keys(), caller
        assert {bindings[name] for name in required_calls} <= named, caller
    capture_calls = ast.walk(
        ast.parse(dedent(getsource(route_a_reply_capture._CapturingMessages.create)))
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_classify"
        for node in capture_calls
    )

    # The route invokes the registered callables. Their imports alone do not show which
    # branch builds the deployed provider or which Claude client wrapper is applied.
    calls_by_provider = {
        "local": {"local_provider_from_settings"},
        "claude": {"escalation_controller_from_settings", "capturing_client_factory"},
        "gemini": {"gemini_provider_from_settings"},
        "openai": {"openai_provider_from_settings"},
    }
    assert calls_by_provider.keys() == vlm_providers.VLM_PROVIDERS.keys()
    for provider, entry in vlm_providers.VLM_PROVIDERS.items():
        assert entry.factory is not None and entry.factory.__module__.split(".")[-1] in named
        bindings = _called_binding_modules(entry.factory)
        assert calls_by_provider[provider] <= bindings.keys()
        assert set(bindings.values()) <= named


def test_refused_cohort_is_blocking_even_beside_merged_no_concept() -> None:
    record = _record()
    row = reasons.row_of({"job_id": JOB, "record": record}, Path("run/case/job.json"), Path("run"))
    assert row["zero_reason"] == NO_REQUESTABLE_KEYWORDS
    finding = gate._zero_finding(row, record, gate_config())
    assert finding is not None and finding.detail["zero_reason"] == NO_REQUESTABLE_KEYWORDS
    with pytest.raises(ValueError, match="distinct, known reason codes"):
        gate_config(zero_reference_allowed_reasons=[NO_REQUESTABLE_KEYWORDS])


@pytest.mark.parametrize(
    ("job_id", "expected"), [(JOB, NO_REQUESTABLE_KEYWORDS), ("different-job", "reason_unrecorded")]
)
def test_preflight_zero_reference_reason_uses_the_outer_job_id(job_id: str, expected: str) -> None:
    record = _record()
    with pytest.raises(preflight._CheckError) as caught:
        preflight.check_references(
            {"job_id": job_id, "record": record},
            {"reference_trim": record["retrieval"]["reference_trim"]},
            lambda *_: (),
            (),
            retrieval_mode="auto",
            zero_reference_allowed_reasons=(reasons.REASON_NO_CONCEPT,),
        )
    assert caught.value.code == "references_zero"
    assert caught.value.detail["zero_reason"] == expected


def test_unknown_keyword_decision_code_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="unknown keyword decision code"):
        KeywordDecision("original", "req-one", "G1", "unexpected_code")


@given(st.sampled_from(["version", "extra", "missing", "count", "bool", "digest", "id", "stage"]))
def test_version_keys_counts_and_digest_cannot_turn_a_bad_zero_record_into_an_allowed_zero(
    defect: str,
) -> None:
    record = _record()
    retrieval = record["retrieval"]
    resolution = retrieval["keyword_resolution"]
    decisions = retrieval["keyword_decisions"]
    if defect == "version":
        resolution["record_version"] = "1"
    if defect == "extra":
        resolution["extra"] = "bogus"
    if defect == "missing":
        del resolution["requested"]
    if defect == "count":
        resolution["candidate_count"] = 2
    if defect == "bool":
        resolution["candidate_count"] = True
    if defect == "digest":
        resolution["keyword_decisions_sha256"] = "c" * 64
    if defect == "id":
        decisions["rows"][0]["requirement_id"] = "req-different"
    if defect == "stage":
        decisions["rows"][0]["stage"] = "requested"
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED


def test_a_retrimmed_bundle_cannot_reuse_stale_decisions() -> None:
    record = _record()
    retrieval = record["retrieval"]
    retrieval["bundle_sha256"] = "c" * 64
    retrieval["reference_trim"] = reference_trim_record(
        bundle_sha256="c" * 64, limit=None, sent=[], allocations=()
    )
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED
    assert reasons.zero_reference_reason(_record(), job_id="gen-other") == reasons.REASON_UNRECORDED


def test_no_entity_preserves_previous_reason_and_skipped_failed_or_untrusted_never_uses_v2() -> (
    None
):
    record = _record()
    record["retrieval"].pop("keyword_resolution")
    record["retrieval"].pop("keyword_decisions")
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_NO_CONCEPT
    record = _record()
    record["retrieval"]["status"] = "skipped"
    assert reasons.zero_reference_reason(record, job_id=JOB) is None
    record = _record()
    record["retrieval"]["untrusted"] = {}
    assert reasons.zero_reference_reason(record, job_id=JOB) == reasons.REASON_UNRECORDED
    record = _record()
    record["retrieval"]["failure"] = "retrieval_timeout"
    assert (
        reasons.zero_reference_reason(record, job_id=JOB)
        == "retrieval_failed_contradicted:retrieval_timeout"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("had_candidates", [False, True])
async def test_job_writer_binds_evidence_to_the_replaced_bundle(
    tmp_path: Path,
    had_candidates: bool,
) -> None:
    settings, stages, _ = retrieval_setup({})
    replacement: list[str] = []

    def retrieve(
        context: Any, plan: Any, *, now: Any, horizon: Any, generator_max_reference_images: int
    ) -> Any:
        assert plan.keyword_set is not None
        before = plan.keyword_set
        if had_candidates:
            refused = {item.keyword_id: "not_plain" for item in before.requested}
            empty = apply_judgement(
                before, JudgeOutcome(refused, None), exposed=frozenset(), unknown_policy="exclude"
            )
        else:
            empty = replace(before, keywords=(), excluded=())
        outcome = retrieve_generation_references(
            empty,
            settings=settings.retrieval,
            client_factory=lambda: pytest.fail("empty cohort must not reach knowledge"),
            job_id=context.job_id,
            now=now,
            horizon=horizon,
            generator_max_reference_images=generator_max_reference_images,
            cloud_route=False,
        )
        body = outcome.bundle.model_dump(exclude={"sha256"})
        revised = build_generation_bundle({**body, "pre_check": "reference_audit_text"})
        assert revised.sha256 != outcome.bundle.sha256
        replacement.append(revised.sha256)
        return replace(outcome, bundle=revised, keyword_decisions=keyword_decisions(empty))

    stages.retrieve = retrieve
    service, _, _ = dated(tmp_path, settings, stages)
    try:
        job = await finished(service)
        assert job.record["retrieval"].get("bundle_sha256"), job.record["retrieval"]
        assert job.record["retrieval"]["bundle_sha256"] == replacement[0]
        if had_candidates:
            assert job.record["retrieval"]["keyword_decisions"]["bundle_sha256"] == replacement[0]
            assert (
                reasons.zero_reference_reason(job.record, job_id=job.job_id)
                == NO_REQUESTABLE_KEYWORDS
            )
        else:
            assert "keyword_resolution" not in job.record["retrieval"]
    finally:
        await service.aclose()
