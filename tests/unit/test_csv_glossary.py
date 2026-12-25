"""CPU unit and wiring tests for the admin-configured CSV glossary and Q9A hints."""

from __future__ import annotations

import hashlib
import io
import json
import unicodedata
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import yaml
from PIL import Image
from pydantic import TypeAdapter, ValidationError

import image_correction
from image_correction import csv_glossary
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RegionKind,
    RegionSelection,
)
from image_correction.concept_selection_prompts import (
    CONTEXT_GLOSSARY_PROMPT_ID,
    CONTEXT_REGISTRY,
    selection_user_text,
)
from image_correction.config import (
    GlossarySettings,
    load_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.edit_compiler import (
    compile_edit_instruction,
    compile_flux_correction_edit_instruction,
)
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskExecutionEvidence,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.flux_correction_prompt import (
    compile_flux_correction_instruction,
    compile_flux_correction_plan,
)
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.gemini_editor import (
    GeminiEditorSettings,
    gemini_adapter_settings_from_runtime,
)
from image_correction.generation_pipeline import PlanOutcome, StageContext
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.local_editor import (
    SDXL_BACKEND_ID,
    SDXL_MODEL_ID,
    SDXL_RUNTIME_REVISION,
    compile_sdxl_clip_instruction,
    sdxl_native_prompt,
)
from image_correction.openai_images_editor import (
    OpenAIImagesEditConfig,
    compile_images_edit_instruction,
)
from image_correction.paths import ProjectPaths
from image_correction.prompt_enhancement import (
    LEDGER_STAGE,
    REWRITE_STAGE,
    EnhancementResult,
    LedgerExtractionLimits,
    PromptEnhancer,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_prompt_compiler import (
    REFERENCE_TAG_STYLES,
    compile_flux_reference_edit_instruction,
    compile_flux_reference_text,
    compile_gemini_instruction,
    compile_qwen_indexed_instruction,
)
from image_correction.requirement_ledger import (
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.vlm_prompts import GENERATION_ENHANCER_PROMPT_IDS
from image_correction.vlm_selection import PromptEnhancementSettings
from tests.config_factories import (
    glossary_payload,
    make_gemini_editor_settings,
)
from tests.support.model_text import clear_reader, fixture_reading_job
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import GENERATOR, pipeline_settings, resolved_submission
from tests.unit.test_generation_retrieval import PLANNER

ROOT = Path(__file__).resolve().parents[2]
JOB = "gen-0123456789abcdef01234567"


def _png_bytes(color: int | tuple[int, int, int] = 255) -> bytes:
    mode = "L" if isinstance(color, int) else "RGB"
    image = Image.new(mode, (8, 6), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _image_payload(image_id: str, role: ImageRole, data: bytes) -> ImagePayload:
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def _sdxl_capabilities() -> EditorCapabilities:
    binding = CapabilityEvidenceBinding(
        evidence_id="sdxl-evidence",
        report_sha256="e" * 64,
        backend_id=SDXL_BACKEND_ID,
        model_revision="115134f363124c53c7d878647567d04daf26e41e",
        runtime_revision=SDXL_RUNTIME_REVISION,
    )
    return EditorCapabilities(
        reference_manifest_required=False,
        capability_id="sdxl-cap",
        backend_id=SDXL_BACKEND_ID,
        provider_id="diffusers",
        model_id=SDXL_MODEL_ID,
        model_revision="115134f363124c53c7d878647567d04daf26e41e",
        runtime_revision=SDXL_RUNTIME_REVISION,
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.MICRO_BATCH,
        max_concurrent_requests=2,
        raw_candidate_output=True,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=binding,
            convention="white pixels identify editable source pixels",
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_evidence=ConcurrencyEvidence(
            binding=binding,
            mode=ConcurrencyMode.MICRO_BATCH,
            observed_concurrent_requests=2,
        ),
    )


def _make_edit_request(
    *,
    requirement_text: str = "Add a trường kỷ next to the bụi tre.",
    preservation_text: str = "Preserve the existing bụi tre.",
    region_description: str = "Corner beside the bụi tre.",
    change_instruction: str = "Place one carved trường kỷ beside the bụi tre.",
) -> EditRequest:
    source = _image_payload("src-1", ImageRole.SOURCE, _png_bytes((10, 20, 30)))
    mask = _image_payload("mask-1", ImageRole.NATIVE_MASK, _png_bytes(255))
    return EditRequest(
        request_id="req-1",
        plan_id="plan-1",
        plan_sha256="a" * 64,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id="q1",
                text=requirement_text,
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id="p1",
                text=preservation_text,
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id="r1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("q1",),
                edit_ids=("ed1",),
                source_sha256=source.descriptor.sha256,
                description=region_description,
            ),
        ),
        edits=(
            EditBinding(
                edit_id="ed1",
                requirement_ids=("q1",),
                region_ids=("r1",),
                preservation_ids=("p1",),
                change_instruction=change_instruction,
            ),
        ),
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        native_mask=NativeMaskBinding(
            image=mask,
            region_ids=("r1",),
            edit_ids=("ed1",),
        ),
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=_sdxl_capabilities(),
    )


def _make_audit_plan() -> AuditPlan:
    context = AuditPlanValidationContext.model_validate(
        {
            "original_prompt": "Vẽ một chiếc trường kỷ bên bụi tre",
            "policy": {},
        }
    )
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": [
            {
                "id": "q1",
                "kind": "entity",
                "text": "Một chiếc trường kỷ bằng gỗ",
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": "trường kỷ",
                },
                "depends_on": [],
                "status": "violated",
                "evidence": "Chưa có trường kỷ trong ảnh.",
                "observation_type": "not_observed",
            },
        ],
        "entities": [
            {
                "id": "e1",
                "description": "Chiếc trường kỷ ở góc vườn",
                "visibility": "visible",
                "box_xyxy_norm": [0.2, 0.1, 0.8, 0.9],
            }
        ],
        "knowledge_decisions": [],
        "regions": [
            {
                "id": "r1",
                "kind": RegionKind.EXISTING.value,
                "target_entity_ids": ["e1"],
                "sam_text": "trường kỷ",
                "selection": RegionSelection.ROI.value,
                "selector_box_xyxy_norm": [0.25, 0.2, 0.75, 0.8],
                "parent_region_id": None,
                "box_xyxy_norm": None,
                "purpose": "Chọn chiếc trường kỷ cạnh bụi tre",
            }
        ],
        "edits": [
            {
                "id": "ed1",
                "requirement_ids": ["q1"],
                "operation": EditOperationKind.ATTRIBUTE.value,
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "reference_ids": [],
                "change_instruction": "Thay đổi chiếc trường kỷ gỗ cạnh bụi tre.",
                "preserve_content": ["Giữ nguyên bụi tre ở góc vườn."],
            }
        ],
        "retrieval_requests": [],
        "recommendation": "edit",
        "open_questions": [],
        "coverage_notes": "Covers missing trường kỷ.",
    }
    return AuditPlan.validate_payload(payload, context=context)


def _sample_glossary(*, render_mode: str = "replace") -> csv_glossary.CompiledGlossary:
    return csv_glossary.compile_glossary_pairs(
        [
            ("Trường kỷ (tràng kỷ)", "traditional Vietnamese carved wooden daybed bench"),
            ("bụi tre", "bamboo clump"),
            ("tre", "bamboo"),
            ("áo dài", "traditional Vietnamese long dress"),
            ("áo", "shirt"),
        ],
        render_mode=render_mode,
        split_parenthetical_aliases=True,
        diacritic_fold_min_words=2,
        sha256="f" * 64,
    )


def _tags_plan(prompt: str) -> PlanOutcome:
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = segment_prompt(envelope)
    requirements = [
        {
            "segment": segment.index,
            "kind": "entity",
            "excerpt": segment.text,
            "atomic": True,
        }
        for segment in segments
    ]
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "4",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "non_visual": [],
            "requirements": requirements,
        }
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen",
        attempts=(),
    )
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="qwen-planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        no_detail_reason="no_plan_requested",
    )
    bound_ledger = ledger.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(
                    update={"source": item.source.model_copy(update={"provider_id": "qwen"})}
                )
                for item in ledger.requirements
            ),
            "attempts": (attempt,),
        }
    )
    return PlanOutcome(bound_ledger, None, "qwen", "qwen-planner")


class _FakeEnhancer:
    def __init__(self, result: EnhancementResult) -> None:
        self.mode = "vlm"
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def enhance(self, original: str, **kwargs: Any) -> EnhancementResult:
        self.calls.append({"original": original, **kwargs})
        return self.result

    async def close(self) -> None:
        return None


def test_worktree_import_origin() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")


def test_load_csv_glossary_headerless_and_headered_modes(tmp_path: Path) -> None:
    headerless = tmp_path / "headerless.csv"
    headerless.write_text(
        "\n  Trường kỷ (tràng kỷ) , wooden daybed bench \n\nbụi tre,bamboo clump\n",
        encoding="utf-8",
    )
    expected_hash = hashlib.sha256(headerless.read_bytes()).hexdigest()
    compiled = csv_glossary.load_csv_glossary(
        headerless,
        source_column=None,
        target_column=None,
        render_mode="replace",
        split_parenthetical_aliases=True,
        diacritic_fold_min_words=2,
        sha256=expected_hash,
    )
    assert compiled.sha256 == expected_hash
    assert compiled.render("Vẽ tràng kỷ bên bụi tre.") == "Vẽ wooden daybed bench bên bamboo clump."

    headered = tmp_path / "headered.csv"
    headered.write_text(
        " notes , native , english \nnote-1,Áo dài,Vietnamese traditional dress\n",
        encoding="utf-8",
    )
    headered_compiled = csv_glossary.load_csv_glossary(
        headered,
        source_column="native",
        target_column="english",
        render_mode="annotate",
        split_parenthetical_aliases=True,
        diacritic_fold_min_words=2,
    )
    assert headered_compiled.render("Mặc áo dài") == "Mặc áo dài (Vietnamese traditional dress)"


def test_load_csv_glossary_refusals(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "bad_utf8.csv"
    bad_utf8.write_bytes(b"\xff\xfe,value\n")
    with pytest.raises(csv_glossary.GlossaryError, match="UTF-8"):
        csv_glossary.load_csv_glossary(
            bad_utf8,
            source_column=None,
            target_column=None,
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    wrong_cols = tmp_path / "wrong_cols.csv"
    wrong_cols.write_text("a,b,c\n", encoding="utf-8")
    with pytest.raises(csv_glossary.GlossaryError, match="exactly 2"):
        csv_glossary.load_csv_glossary(
            wrong_cols,
            source_column=None,
            target_column=None,
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    blank_cell = tmp_path / "blank.csv"
    blank_cell.write_text("tre,   \n", encoding="utf-8")
    with pytest.raises(csv_glossary.GlossaryError, match="blank cell"):
        csv_glossary.load_csv_glossary(
            blank_cell,
            source_column=None,
            target_column=None,
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    duplicate_header = tmp_path / "dup_header.csv"
    duplicate_header.write_text("native,native,english\na,b,c\n", encoding="utf-8")
    with pytest.raises(csv_glossary.GlossaryError, match="duplicate"):
        csv_glossary.load_csv_glossary(
            duplicate_header,
            source_column="native",
            target_column="english",
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    missing_header = tmp_path / "missing_header.csv"
    missing_header.write_text("source,target\ntre,bamboo\n", encoding="utf-8")
    with pytest.raises(csv_glossary.GlossaryError, match="column"):
        csv_glossary.load_csv_glossary(
            missing_header,
            source_column="native",
            target_column="english",
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    with pytest.raises(csv_glossary.GlossaryError, match="sha256"):
        csv_glossary.load_csv_glossary(
            missing_header,
            source_column="source",
            target_column="target",
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
            sha256="0" * 64,
        )

    with pytest.raises(csv_glossary.GlossaryError, match="conflicting"):
        csv_glossary.compile_glossary_pairs(
            [("Trường kỷ (tràng kỷ)", "wooden bench"), ("tràng kỷ", "daybed")],
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )

    with pytest.raises(csv_glossary.GlossaryError, match="unclosed parenthetical"):
        csv_glossary.compile_glossary_pairs(
            [("Trường kỷ (tràng kỷ", "wooden bench")],
            render_mode="replace",
            split_parenthetical_aliases=True,
            diacritic_fold_min_words=2,
        )


def test_matching_boundaries_nfd_indexing_and_folding() -> None:
    glossary = _sample_glossary()

    # Exact 1-word match obeys word boundaries and does not fold into other Vietnamese words.
    prompt = "Tre xanh và bụi tre; trẻ em trên sân trong nhà."
    assert glossary.render(prompt) == ("bamboo xanh và bamboo clump; trẻ em trên sân trong nhà.")

    # NFD input must slice exact code-unit boundaries without index drift.
    nfd_phrase = unicodedata.normalize("NFD", "trường kỷ")
    nfd_text = f"Một chiếc {nfd_phrase} cũ."
    matches = glossary.match(nfd_text)
    assert len(matches) == 1
    assert nfd_text[matches[0].start : matches[0].end] == nfd_phrase
    assert matches[0].match_pass == "exact"
    assert (
        glossary.render(nfd_text)
        == "Một chiếc traditional Vietnamese carved wooden daybed bench cũ."
    )

    # Multi-word folded match runs at >= diacritic_fold_min_words, while 1-word stays skipped.
    folded_text = "Mot chiec truong ky ben trẻ em va cay tre."
    folded_matches = glossary.match(folded_text)
    assert [(m.matched, m.match_pass) for m in folded_matches] == [
        ("truong ky", "folded"),
        ("tre", "exact"),
    ]
    assert folded_text[folded_matches[0].start : folded_matches[0].end] == "truong ky"

    three_word = csv_glossary.compile_glossary_pairs(
        [("cây nêu ngày", "Tet pole"), ("trường kỷ", "wooden bench")],
        render_mode="replace",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=3,
    )
    assert three_word.render("truong ky va cay neu ngay") == "truong ky va Tet pole"


def test_restored_text_matching_longest_match_and_idempotent_annotate() -> None:
    restored_glossary = csv_glossary.compile_glossary_pairs(
        [("trẻ", "child"), ("cây", "tree")],
        render_mode="replace",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )
    raw = "Ve cay ben tre."
    restored = "Vẽ cây bên trẻ."
    matches = restored_glossary.match(raw, restored_text=restored)
    assert [(m.matched, m.target, m.match_pass) for m in matches] == [
        ("cay", "tree", "restored"),
        ("tre", "child", "restored"),
    ]
    assert restored_glossary.hints(raw, restored_text=restored) == (
        csv_glossary.GlossaryHint(
            source="cây", matched="cay", target="tree", match_pass="restored"
        ),
        csv_glossary.GlossaryHint(
            source="trẻ", matched="tre", target="child", match_pass="restored"
        ),
    )

    annotate = _sample_glossary(render_mode="annotate")
    once = annotate.render("Mặc áo dài ngồi trường kỷ.")
    assert once == (
        "Mặc áo dài (traditional Vietnamese long dress) ngồi "
        "trường kỷ (traditional Vietnamese carved wooden daybed bench)."
    )
    assert annotate.render(once) == once

    nested = csv_glossary.compile_glossary_pairs(
        [("áo dài", "ao dai"), ("áo", "shirt")],
        render_mode="annotate",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )
    nested_once = nested.render("Mặc áo dài.")
    assert nested_once == "Mặc áo dài (ao dai)."
    assert nested.render(nested_once) == nested_once

    chained = csv_glossary.compile_glossary_pairs(
        [("áo", "wooden daybed"), ("wooden daybed", "bench")],
        render_mode="annotate",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )
    chained_once = chained.render("Chiếc áo.")
    assert chained_once == "Chiếc áo (wooden daybed)."
    assert chained.render(chained_once) == chained_once
    assert (
        chained.render("Chiếc áo (wooden daybed) và áo.")
        == "Chiếc áo (wooden daybed) và áo (wooden daybed)."
    )

    assert csv_glossary.render_glossary_text("trường kỷ", None) == "trường kỷ"
    assert (
        csv_glossary.render_glossary_text("trường kỷ", annotate)
        == "trường kỷ (traditional Vietnamese carved wooden daybed bench)"
    )
    assert csv_glossary.require_optional_compiled_glossary(None) is None
    assert csv_glossary.require_optional_compiled_glossary(annotate) is annotate
    with pytest.raises(ValueError, match="CompiledGlossary"):
        csv_glossary.require_optional_compiled_glossary({"tre": "bamboo"})


def _resolve_dev_with_glossary(local_root: Path, csv_rel: str) -> Any:
    (local_root / "configs").mkdir(parents=True, exist_ok=True)
    dev_raw = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="json")
    dev_raw["glossary"] = glossary_payload(path=csv_rel)
    encoded = yaml.safe_dump(dev_raw, sort_keys=False).encode("utf-8")
    profile_path = local_root / "configs" / "profile.yaml"
    profile_path.write_bytes(encoded)
    return load_runtime_settings("configs/profile.yaml", local_root)


def test_load_configured_glossary_and_resolve_runtime_settings(tmp_path: Path) -> None:
    local_root = tmp_path / "glossary_root"
    (local_root / "data").mkdir(parents=True)
    (local_root / "configs").mkdir(parents=True)
    (local_root / ".secrets").mkdir(parents=True)
    (local_root / ".git").mkdir(parents=True)
    (local_root / ".tmp").mkdir(parents=True)
    (local_root / "runs").mkdir(parents=True)
    project_paths = ProjectPaths(local_root)

    data_csv = local_root / "data" / "terms.csv"
    data_csv.write_text("tre,bamboo\n", encoding="utf-8")
    resolved = _resolve_dev_with_glossary(local_root, "data/terms.csv")
    assert isinstance(resolved.glossary, csv_glossary.CompiledGlossary)
    assert resolved.glossary.render("bụi tre") == "bụi bamboo"

    configs_csv = local_root / "configs" / "terms.csv"
    configs_csv.write_text("tre,bamboo\n", encoding="utf-8")
    configs_settings = GlossarySettings.model_validate(glossary_payload(path="configs/terms.csv"))
    loaded_path, loaded_from_configs = csv_glossary.load_configured_glossary(
        configs_settings, project_paths
    )
    assert loaded_path == configs_csv.resolve()
    assert loaded_from_configs.render("bụi tre") == "bụi bamboo"

    (local_root / ".secrets" / "secret.csv").write_text("tre,bamboo\n", encoding="utf-8")
    (local_root / ".git" / "HEAD").write_text("tre,bamboo\n", encoding="utf-8")
    (local_root / ".tmp" / "terms.csv").write_text("tre,bamboo\n", encoding="utf-8")
    (local_root / "runs" / "terms.csv").write_text("tre,bamboo\n", encoding="utf-8")
    outside_csv = tmp_path / "outside.csv"
    outside_csv.write_text("tre,bamboo\n", encoding="utf-8")

    for forbidden_rel in (
        ".secrets/secret.csv",
        ".git/HEAD",
        ".tmp/terms.csv",
        "runs/terms.csv",
        str(outside_csv),
    ):
        forbidden_settings = GlossarySettings.model_validate(glossary_payload(path=forbidden_rel))
        with pytest.raises(ValueError):
            csv_glossary.load_configured_glossary(forbidden_settings, project_paths)


@pytest.mark.asyncio
async def test_generation_enhancer_hints_and_fallback_rendering() -> None:
    glossary = _sample_glossary(render_mode="replace")
    raw_prompt = "Mặc áo dài ngồi trường kỷ"
    settings = pipeline_settings()
    verifier = real_verifier(ScriptedTransport())

    # 1. When enhanced is None, prepare_prompt renders fallback candidate before compose/budget
    #    and keeps submission.prompt + plan.ledger.original_prompt untouched.
    enhancer_fail = _FakeEnhancer(EnhancementResult(None, {"reason": "fallback"}))
    stages = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=enhancer_fail,  # type: ignore[arg-type]
        clients=lambda _gen: GeneratorClients(object(), object()),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=verifier,
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        glossary=glossary,
    )
    ctx = StageContext(
        job_id=JOB,
        submission=resolved_submission(raw_prompt, None, 1, GENERATOR, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )
    plan = _tags_plan(raw_prompt)
    outcome = await stages.prepare_prompt(ctx, plan, (), {})

    expected_rendered = glossary.render(raw_prompt)
    assert outcome.generator_prompt == expected_rendered
    assert ctx.submission.prompt == raw_prompt
    assert (
        plan.ledger.original_prompt_sha256 == hashlib.sha256(raw_prompt.encode("utf-8")).hexdigest()
    )
    assert outcome.lineage["glossary"] == {
        "sha256": glossary.sha256,
        "render_mode": "replace",
        "match_count": 2,
    }
    assert "áo dài" not in json.dumps(outcome.lineage["glossary"], ensure_ascii=False)

    # 2. When enhancer succeeds, enhanced_prompt is used instead of fallback overwrite.
    enhancer_ok = _FakeEnhancer(
        EnhancementResult(
            "Wearing traditional Vietnamese long dress on a wooden bench",
            {
                "reason": "vlm_ok",
                "glossary": {"sha256": glossary.sha256, "render_mode": "replace", "match_count": 2},
            },
        )
    )
    stages_ok = ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=enhancer_ok,  # type: ignore[arg-type]
        clients=lambda _gen: GeneratorClients(object(), object()),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=verifier,
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        glossary=glossary,
    )
    outcome_ok = await stages_ok.prepare_prompt(ctx, plan, (), {})
    assert (
        outcome_ok.enhanced_prompt == "Wearing traditional Vietnamese long dress on a wooden bench"
    )
    assert (
        outcome_ok.generator_prompt == "Wearing traditional Vietnamese long dress on a wooden bench"
    )


@pytest.mark.asyncio
async def test_prompt_enhancer_passes_glossary_hints_in_rewrite_user_message() -> None:
    glossary = _sample_glossary(render_mode="replace")
    raw_prompt = "Mặc áo dài ngồi trường kỷ"
    calls: list[dict[str, Any]] = []

    class _Tokenizer:
        identity: ClassVar[dict[str, str]] = {"provider_id": "generator-double"}
        limit = 64

        def count(self, prompt: str) -> int:
            return len(prompt.split())

    rewritten_prompt = (
        "Wearing áo dài (traditional Vietnamese long dress) on trường kỷ "
        "(traditional Vietnamese carved wooden daybed bench)"
    )

    class _Client:
        async def request_inline_completion(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            if kwargs["stage"] == LEDGER_STAGE:
                reply_text = json.dumps(
                    {
                        "contract_version": "4",
                        "stage": "requirement_planning",
                        "coverage_complete": True,
                        "non_visual": [],
                        "requirements": [
                            {
                                "segment": 0,
                                "kind": "entity",
                                "excerpt": "áo dài",
                                "atomic": True,
                            },
                            {
                                "segment": 0,
                                "kind": "entity",
                                "excerpt": "trường kỷ",
                                "atomic": True,
                            },
                        ],
                    }
                )
            else:
                assert kwargs["stage"] == REWRITE_STAGE
                reply_text = json.dumps(
                    {
                        "prompt": rewritten_prompt,
                        "image_references": [],
                    }
                )
            return SimpleNamespace(
                content=reply_text,
                sha256=hashlib.sha256(reply_text.encode("utf-8")).hexdigest(),
                model_identity="qwen35-2b",
            )

    @asynccontextmanager
    async def _lease(_shutdown: float, _work: float) -> Any:
        yield _Client()

    enh_settings = PromptEnhancementSettings.model_validate(
        {
            "mode": "vlm",
            "verify_caller_supplied": False,
            "provider_id": "local",
            "gemini_max_calls_per_job": None,
            "same_intent": {
                "enabled": False,
                "max_calls_per_job": 1,
                "timeout_seconds": 30.0,
                "max_output_tokens": 256,
            },
            "rewrite_check_order": "reader_first",
            "calls_per_request": 1,
            "verification_calls_per_request": 1,
            "call_timeout_seconds": 30.0,
            "timeout_seconds": 60.0,
            "max_output_tokens": 2048,
        }
    )
    enhancer = PromptEnhancer(
        enh_settings,
        client_context=_lease,
        call_identity={
            "descriptor": {
                "provider_id": "qwen-requirement-planner",
                "model_id": "qwen35-2b",
                "runtime_revision": "r" * 40,
            }
        },
        project_root=ROOT,
        limits=LedgerExtractionLimits(
            max_response_bytes=65536,
            image_reference_max_quote_characters=64,
            wire_revision="v15",
        ),
        cleanup_timeout_seconds=1.0,
        model_text_reader=clear_reader(),
        attesting_providers=(),
        glossary=glossary,
    )
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw_prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=envelope,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "4",
                "stage": "requirement_planning",
                "coverage_complete": True,
                "non_visual": [],
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "áo dài", "atomic": True},
                    {"segment": 0, "kind": "entity", "excerpt": "trường kỷ", "atomic": True},
                ],
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )

    @fixture_reading_job
    async def _run(original: str) -> EnhancementResult:
        return await enhancer.enhance(
            original,
            ledger=ledger,
            budget=_Tokenizer(),
            generator_identity=_Tokenizer.identity,
            generator_limit=64,
            request_id="req-enh-1",
            glossary_hints={
                "áo dài": "traditional Vietnamese long dress",
                "trường kỷ": "traditional Vietnamese carved wooden daybed bench",
            },
        )

    result = await _run(raw_prompt)
    assert result.enhanced_prompt == rewritten_prompt
    assert calls
    assert json.loads(calls[0]["user_text"]) == {
        "original_prompt": raw_prompt,
        "glossary_hints": {
            "áo dài": "traditional Vietnamese long dress",
            "trường kỷ": "traditional Vietnamese carved wooden daybed bench",
        },
    }
    assert result.lineage["glossary"] == {
        "sha256": glossary.sha256,
        "render_mode": "replace",
        "match_count": 2,
    }


def test_vlm_v03_enhancer_templates_and_q9a_concept_selection_support() -> None:
    expected_v03 = {
        "PROMPT_ENHANCER_GEN_FLUX2_V03",
        "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V03",
        "PROMPT_ENHANCER_GEN_GEMINI_V03",
    }
    registered = {
        prompt_id for pair in GENERATION_ENHANCER_PROMPT_IDS.values() for prompt_id in pair
    }
    assert expected_v03.issubset(registered)

    assert CONTEXT_REGISTRY[CONTEXT_GLOSSARY_PROMPT_ID].supports_glossary is True
    assert CONTEXT_REGISTRY["concept_select_guard_pc_r2"].supports_glossary is False
    hints_payload = selection_user_text(
        "tre",
        None,
        [("A", "bamboo", "")],
        context="Một bụi tre.",
        glossary_hints={"tre": "bamboo"},
    )
    assert json.loads(hints_payload)["glossary_hints"] == {"tre": "bamboo"}


def test_edit_compilers_and_adapter_settings_apply_glossary(tmp_path: Path) -> None:
    glossary = _sample_glossary(render_mode="replace")
    request = _make_edit_request()
    plan = _make_audit_plan()

    plain_edit = compile_edit_instruction(request, glossary=glossary)
    assert "bamboo clump" in plain_edit.text
    assert "trường kỷ" not in plain_edit.text
    assert "bụi tre" not in plain_edit.text

    flux_edit = compile_flux_correction_edit_instruction(request, glossary=glossary)
    assert "traditional Vietnamese carved wooden daybed bench" in flux_edit.text

    flux_plan = compile_flux_correction_plan(plan, glossary=glossary)
    assert isinstance(flux_plan, str)
    assert "traditional Vietnamese carved wooden daybed bench" in flux_plan
    assert "bamboo clump" in flux_plan

    flux_req = compile_flux_correction_instruction(request, glossary=glossary)
    assert isinstance(flux_req, str)
    assert "traditional Vietnamese carved wooden daybed bench" in flux_req

    flux_ref = compile_flux_reference_edit_instruction(request, glossary=glossary)
    assert "bamboo clump" in flux_ref.text
    assert "bamboo clump" in compile_flux_reference_text(request, glossary=glossary)

    tag_style = sorted(REFERENCE_TAG_STYLES)[0]
    qwen_instr = compile_qwen_indexed_instruction(
        request,
        reference_tag_style=tag_style,
        glossary=glossary,
    )
    assert "traditional Vietnamese carved wooden daybed bench" in qwen_instr.text
    assert "trường kỷ" not in qwen_instr.text

    flux_preflight_prompt = compile_flux_plan_prompt(
        plan,
        projection="flux_correction_compact_v1",
        mask_transport=MaskTransport.NATIVE_MASK,
        glossary=glossary,
    )
    assert "traditional Vietnamese carved wooden daybed bench" in flux_preflight_prompt

    images_instr = compile_images_edit_instruction(
        request,
        projection="flux_correction_compact_v1",
        reference_tag_style=None,
        glossary=glossary,
    )
    assert images_instr.text == flux_edit.text

    guide = _image_payload("guide-1", ImageRole.REGION_GUIDE, _png_bytes(255))
    gemini_caps = request.capabilities.model_copy(
        update={
            "mask_transport": MaskTransport.VISUAL_HINT,
            "mask_execution_evidence": None,
        }
    )
    gemini_request = EditRequest(
        request_id=request.request_id,
        plan_id=request.plan_id,
        plan_sha256=request.plan_sha256,
        source=request.source,
        requirements=request.requirements,
        preservation=request.preservation,
        regions=request.regions,
        edits=request.edits,
        selected_mask_transport=MaskTransport.VISUAL_HINT,
        region_guide=RegionGuideBinding(
            image=guide,
            region_ids=("r1",),
            edit_ids=("ed1",),
        ),
        preservation_mode=request.preservation_mode,
        canvas=request.canvas,
        capabilities=gemini_caps,
    )
    gemini_instr = compile_gemini_instruction(gemini_request, glossary=glossary)
    assert "traditional Vietnamese carved wooden daybed bench" in gemini_instr.text

    assert "traditional Vietnamese carved wooden daybed bench" in sdxl_native_prompt(
        request, glossary=glossary
    )
    assert "bamboo clump" in compile_sdxl_clip_instruction(request, glossary=glossary).text

    with pytest.raises(ValidationError):
        make_gemini_editor_settings(glossary="invalid")

    glossary_adapter = TypeAdapter(OpenAIImagesEditConfig.model_fields["glossary"].annotation)
    assert glossary_adapter.validate_python(None) is None
    assert glossary_adapter.validate_python(glossary) is glossary
    with pytest.raises(ValidationError):
        glossary_adapter.validate_python("invalid")

    gemini_settings = make_gemini_editor_settings(glossary=glossary)
    assert isinstance(gemini_settings, GeminiEditorSettings)
    assert gemini_settings.glossary is glossary

    local_root = tmp_path / "gemini_rt"
    (local_root / "data").mkdir(parents=True)
    csv_file = local_root / "data" / "terms.csv"
    csv_file.write_text("trường kỷ,wooden bench\n", encoding="utf-8")
    runtime = _resolve_dev_with_glossary(local_root, "data/terms.csv")
    adapted = gemini_adapter_settings_from_runtime(runtime)
    assert isinstance(adapted.glossary, csv_glossary.CompiledGlossary)
    assert adapted.glossary.render("trường kỷ") == "wooden bench"
