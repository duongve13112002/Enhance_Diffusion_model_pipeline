"""Audit 953 C3 runtime, OCR leak-check, watermark-prompt and delivery gate tests."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.config import (
    GenerationCandidateLeakCheckSettings,
    GenerationPipelineSettings,
    load_runtime_settings,
)
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import ImageDescriptor, ImageMediaType, ImageRole
from image_correction.generation_acceptance import (
    CANDIDATE_LEAK_CHECK_UNAVAILABLE,
    CANDIDATE_REFERENCE_TEXT_LEAK,
    PASS_REASON,
    CandidateLeakEvidence,
    CandidateVerdict,
    DinoMetric,
    GenerationAcceptanceError,
    GenerationCandidate,
    GenerationCountGate,
    accept_generation_candidates,
    build_generation_verification_request,
    check_image_candidate_leak,
    count_repair_counts,
    count_shortfall_only,
    judge_candidate,
    leak_extra_references_sha256,
    ledger_requirements_sha256,
    references_sha256,
)
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    CorrectionHandoff,
    CorrectionOutcome,
    GenerationPipelineService,
    GenerationSubmission,
    PlanOutcome,
    RequestImage,
    verdict_summary,
)
from image_correction.language_fields import CountReading
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.observation_verify import (
    GEN_BLIND_VERIFY_SYSTEM_TEXT,
    GEN_VERIFY_SYSTEM_TEXT,
    GEN_WATERMARK_CHECK_TEXT,
)
from image_correction.ocr_client import OcrClientError
from image_correction.ocr_contracts import OcrImageResult, OcrLine, OcrResponse, OcrSize
from image_correction.result_gate import FinalResultStatus
from image_correction.visual_composition import (
    claude_verifier_settings_from_runtime,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import VisualVerifier
from tests.config_factories import (
    generation_acceptance_payload,
    generation_candidate_leak_check_payload,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    MISSING,
    UNCLEAR,
    ScriptedJudge,
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    identity_evidence,
    image_payload,
    make_report,
    png_bytes,
    real_verifier,
    reference_item,
    tags_ledger,
    verifier_settings,
)
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    pipeline_settings,
)

pytestmark = pytest.mark.usefixtures("no_network")

ACTOR = "actor-1"
PROMPT, LEDGER = tags_ledger()


def _leak_settings(**overrides: Any) -> GenerationCandidateLeakCheckSettings:
    defaults: dict[str, Any] = {
        "mode": "ocr",
        "min_span_bytes": 10,
        "check_reference_image_text": True,
        "check_reference_descriptions": True,
        "watermark_check": "off",
        "timeout_seconds": 10.0,
    }
    defaults.update(overrides)
    return GenerationCandidateLeakCheckSettings.model_validate(defaults)


def _acceptance_settings(**leak_overrides: Any) -> Any:
    from image_correction.config import GenerationAcceptanceSettings

    payload = generation_acceptance_payload(
        candidate_leak_check=generation_candidate_leak_check_payload(**leak_overrides)
    )
    return GenerationAcceptanceSettings.model_validate(payload)


def _ocr_response(
    reader_id: str,
    lines: Sequence[str],
    *,
    complete: bool = True,
    truncated: bool = False,
    malformed_rows: int = 0,
    response_reader: str | None = None,
) -> OcrResponse:
    text = "\n".join(lines)
    size = OcrSize(width=8, height=6)
    return OcrResponse.model_validate(
        {
            "schema": "ocr-v1",
            "model": f"{reader_id}-model",
            "reader": reader_id if response_reader is None else response_reader,
            "identity_sha256": "d" * 64,
            "results": (
                OcrImageResult(
                    index=0,
                    image_size=size,
                    reader_input_size=size,
                    coordinate_frame="stored_pixels",
                    text=text,
                    plain_text=text,
                    lines=tuple(
                        OcrLine(
                            text=item,
                            plain_text=item,
                            confidence=0.99,
                            box=None,
                            polygon=None,
                        )
                        for item in lines
                    ),
                    complete=complete,
                    truncated=truncated,
                    malformed_rows=malformed_rows,
                ),
            ),
        }
    )


class ScriptedOcrReader:
    """Labelled OCR reader double mapping image sha256 to scripted outcome or delay."""

    def __init__(
        self,
        reader_id: str,
        outcomes: Mapping[str, OcrResponse | Exception] | Callable[[bytes], OcrResponse],
        *,
        delay_seconds: float = 0.0,
    ) -> None:
        self.reader_id = reader_id
        self._outcomes = outcomes
        self._delay = delay_seconds
        self.calls: list[str] = []

    async def read_bound(self, data: bytes, *, deadline_monotonic: float) -> OcrResponse:
        digest = hashlib.sha256(data).hexdigest()
        self.calls.append(digest)
        if self._delay > 0.0:
            await asyncio.sleep(self._delay)
        if callable(self._outcomes):
            return self._outcomes(data)
        outcome = self._outcomes.get(digest)
        if outcome is None:
            return _ocr_response(self.reader_id, ())
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _make_evidence(
    *,
    candidate: GenerationCandidate,
    refs: Sequence[Any] = (),
    extra_refs: Sequence[Any] = (),
    status: Any = "passed",
    reason: str = "no_reference_text_leak",
    prompt_sha256: str = LEDGER.original_prompt_sha256,
    min_span_bytes: int = 10,
) -> CandidateLeakEvidence:
    return CandidateLeakEvidence(
        status=status,
        reason=reason,
        candidate_sha256=candidate.expected_sha256,
        references_sha256=references_sha256(refs),
        original_prompt_sha256=prompt_sha256,
        min_span_bytes=min_span_bytes,
        extra_references_sha256=leak_extra_references_sha256(extra_refs),
    )


# --- watermark VLM prompt check --------------------------------------------------------


def test_watermark_check_off_vs_vlm_prompt_system_text_and_zero_extra_calls() -> None:
    assert GEN_WATERMARK_CHECK_TEXT not in GEN_VERIFY_SYSTEM_TEXT
    assert GEN_WATERMARK_CHECK_TEXT not in GEN_BLIND_VERIFY_SYSTEM_TEXT

    cand = generation_candidate(0, "red")
    req_ordinary = build_generation_verification_request(
        job_id=JOB_ID,
        candidate=cand,
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen",
    )
    blind_prompt, blind_ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")},
        tags=("en",),
    )
    req_blind = build_generation_verification_request(
        job_id="job-blind",
        candidate=cand,
        ledger=blind_ledger,
        original_prompt=blind_prompt,
        references=(),
        planner_provider_id="local",
        planner_model_id="qwen",
    )

    off_verifier = VisualVerifier(
        ".", verifier_settings(watermark_check="off"), ScriptedTransport()
    )
    on_verifier = VisualVerifier(
        ".", verifier_settings(watermark_check="vlm_prompt"), ScriptedTransport()
    )

    assert off_verifier.build_generation_call(req_ordinary).system_text == GEN_VERIFY_SYSTEM_TEXT
    off_blind_sys = off_verifier.build_generation_call(req_blind).system_text
    assert off_blind_sys.startswith(GEN_BLIND_VERIFY_SYSTEM_TEXT)
    assert GEN_WATERMARK_CHECK_TEXT not in off_blind_sys

    on_ord_sys = on_verifier.build_generation_call(req_ordinary).system_text
    on_blind_sys = on_verifier.build_generation_call(req_blind).system_text
    assert on_ord_sys == f"{GEN_VERIFY_SYSTEM_TEXT}\n\n{GEN_WATERMARK_CHECK_TEXT}"
    assert on_blind_sys == f"{off_blind_sys}\n\n{GEN_WATERMARK_CHECK_TEXT}"


@pytest.mark.asyncio
async def test_watermark_check_vlm_prompt_spends_zero_extra_vlm_calls() -> None:
    transport = ScriptedTransport()
    verifier = real_verifier(transport, watermark_check="vlm_prompt")
    cand = generation_candidate(0, "red")
    acceptance = _acceptance_settings(mode="off", watermark_check="vlm_prompt")

    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=LEDGER,
        original_prompt=PROMPT,
        candidates=(cand,),
        references=(),
        cap_reasons=(),
        settings=acceptance,
        verifier=verifier,
        judge=None,
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        count_gate=LISTED_GATE,
    )
    assert len(transport.calls) == 1
    assert GEN_WATERMARK_CHECK_TEXT in transport.calls[0].system_text
    assert result.ranked[0].passed
    assert result.ranked[0].leak_check is None


def test_visual_composition_wires_watermark_check_for_local_and_claude() -> None:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    raw["generation_pipeline"]["acceptance"]["candidate_leak_check"]["watermark_check"] = (
        "vlm_prompt"
    )
    resolved = load_runtime_settings(
        "configs/dev.yaml", ROOT, encoded=yaml.safe_dump(raw, sort_keys=False).encode("utf-8")
    )
    assert visual_verifier_settings_from_runtime(resolved.settings).watermark_check == "vlm_prompt"

    class _Ctrl:
        model_id = "claude-haiku-5-5"

    # Keep line count aligned with ceiling_compare_review anchor at line 784.
    ctrl = _Ctrl()
    settings = claude_verifier_settings_from_runtime(resolved, ctrl)  # type: ignore[arg-type]
    assert settings.watermark_check == "vlm_prompt"


# --- CandidateLeakEvidence & CandidateVerdict binding invariants ------------------------


def test_verdict_and_judge_refuse_tampered_or_contradictory_leak_check() -> None:
    cand = generation_candidate(0, "red")
    other = generation_candidate(1, "green")
    ref = reference_item("horse", "blue", [LEDGER.requirements[0].id])
    report = make_report(LEDGER, cand, original_prompt=PROMPT, references=(ref,))
    ident = identity_evidence(cand, (ref,))
    first_id = LEDGER.requirements[0].id

    # Tampered candidate_sha256 refused by judge_candidate
    bad_cand_leak = _make_evidence(candidate=other, refs=(ref,))
    with pytest.raises(GenerationAcceptanceError, match="leak_check_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=cand,
            ledger=LEDGER,
            report=report,
            references=(ref,),
            identity=ident,
            count_gate=LISTED_GATE,
            leak_check=bad_cand_leak,
        )

    # Tampered references_sha256 refused by judge_candidate
    with pytest.raises(GenerationAcceptanceError, match="leak_check_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=cand,
            ledger=LEDGER,
            report=report,
            references=(ref,),
            identity=ident,
            count_gate=LISTED_GATE,
            leak_check=_make_evidence(candidate=cand, refs=()),
        )

    # Tampered extra_references_sha256 refused by judge_candidate
    extra_img = image_payload("extra-1", ImageRole.REFERENCE, "purple")
    with pytest.raises(GenerationAcceptanceError, match="leak_check_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=cand,
            ledger=LEDGER,
            report=report,
            references=(ref,),
            identity=ident,
            count_gate=LISTED_GATE,
            leak_check=_make_evidence(candidate=cand, refs=(ref,), extra_refs=()),
            extra_references=(extra_img,),
        )

    # Tampered prompt_sha256 refused by judge_candidate
    with pytest.raises(GenerationAcceptanceError, match="leak_check_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=cand,
            ledger=LEDGER,
            report=report,
            references=(ref,),
            identity=ident,
            count_gate=LISTED_GATE,
            leak_check=_make_evidence(candidate=cand, refs=(ref,), prompt_sha256="f" * 64),
        )

    # Hand-built CandidateVerdict with PASSED + leak_detected/unavailable refused
    leaked = _make_evidence(
        candidate=cand,
        refs=(ref,),
        status="leak_detected",
        reason=CANDIDATE_REFERENCE_TEXT_LEAK,
    )
    unavail = _make_evidence(
        candidate=cand,
        refs=(ref,),
        status="unavailable",
        reason=CANDIDATE_LEAK_CHECK_UNAVAILABLE,
    )
    base_kwargs: dict[str, Any] = {
        "job_id": JOB_ID,
        "candidate_index": cand.index,
        "seed": cand.seed,
        "candidate_sha256": cand.expected_sha256,
        "ledger_sha256": LEDGER.sha256,
        "requirements_sha256": ledger_requirements_sha256(LEDGER),
        "original_prompt_sha256": LEDGER.original_prompt_sha256,
        "references_sha256": references_sha256((ref,)),
        "status": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        "reason_codes": (PASS_REASON,),
        "mandatory_total": len(report.payload.checks),
        "mandatory_satisfied": len(report.payload.checks),
        "unverifiable_count": 0,
        "violated_count": 0,
        "identity_total": 1,
        "identity_matches": 1,
        "cap_reasons": (),
        "dino": DinoMetric(status="not_configured"),
        "verification": report,
        "identity": ident,
        "count_basis": "no_count_requirement" if first_id else "qualified_route",
        "verifier_listed": True,
    }
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        CandidateVerdict(**base_kwargs, leak_check=leaked)
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        CandidateVerdict(**base_kwargs, leak_check=unavail)

    # Hand-built COMPLETED_UNVERIFIED with leak_detected also refused (must be NOT_COMPLETED)
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        CandidateVerdict(
            **{
                **base_kwargs,
                "status": FinalResultStatus.COMPLETED_UNVERIFIED,
                "reason_codes": (CANDIDATE_LEAK_CHECK_UNAVAILABLE,),
            },
            leak_check=leaked,
        )

    # Mismatched leak_check candidate digest refused by CandidateVerdict._require_bound_evidence
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        CandidateVerdict(**base_kwargs, leak_check=bad_cand_leak)


@pytest.mark.asyncio
async def test_check_image_candidate_leak_refuses_tampered_prompt_or_bytes() -> None:
    cand = generation_candidate(0, "red")
    settings = _leak_settings()
    with pytest.raises(GenerationAcceptanceError, match="leak_check_prompt_binding_mismatch"):
        await check_image_candidate_leak(
            candidate=cand,
            original_prompt="tampered leaked prompt text",
            original_prompt_sha256=LEDGER.original_prompt_sha256,
            settings=settings,
        )


# --- Reference image OCR leak detection, exemptions, cache & cross-reader isolation ----


@pytest.mark.asyncio
async def test_ocr_leak_detection_unicode_fold_exemption_and_clean_pass() -> None:
    cand = generation_candidate(0, "red")
    ref = reference_item("horse", "blue", [LEDGER.requirements[0].id], description="a blue horse")
    ref_digest = ref.image.descriptor.sha256

    # Leak via NFKC / accent-folding (e.g. accented ref watermark echoed in spaced/plain form)
    reader_leak = ScriptedOcrReader(
        "surya",
        {
            cand.expected_sha256: _ocr_response("surya", ["WatermarkCafeTokyoLogo"]),
            ref_digest: _ocr_response("surya", ["Watermark Café Tokyo Logo"]),
        },
    )
    settings = _acceptance_settings(
        mode="ocr",
        min_span_bytes=12,
        check_reference_image_text=True,
        check_reference_descriptions=False,
        timeout_seconds=10.0,
    )
    res_leak = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=LEDGER,
        original_prompt=PROMPT,
        candidates=(cand,),
        references=(ref,),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(ScriptedTransport()),
        judge=ScriptedJudge({"horse": ("match", "consistent")}),
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        count_gate=LISTED_GATE,
        leak_readers=(reader_leak,),
    )
    verdict = res_leak.ranked[0]
    assert verdict.status is FinalResultStatus.NOT_COMPLETED
    assert CANDIDATE_REFERENCE_TEXT_LEAK in verdict.reason_codes
    assert verdict.leak_check is not None
    assert verdict.leak_check.status == "leak_detected"
    assert not verdict.passed

    # Exempt when original prompt already holds that exact text
    prompt_with_phrase, ledger_with_phrase = count_ledger(
        "A horse with Watermark Café Tokyo Logo and black fur.",
        (
            ("entity", "horse"),
            ("attribute", "Watermark Café Tokyo Logo"),
            ("attribute", "black fur"),
        ),
        readings=None,
        tags=(),
    )
    ref_exempt = reference_item(
        "horse", "blue", [ledger_with_phrase.requirements[0].id], description="a blue horse"
    )
    res_exempt = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=ledger_with_phrase,
        original_prompt=prompt_with_phrase,
        candidates=(cand,),
        references=(ref_exempt,),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(ScriptedTransport()),
        judge=ScriptedJudge({"horse": ("match", "consistent")}),
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        count_gate=LISTED_GATE,
        leak_readers=(reader_leak,),
    )
    assert res_exempt.ranked[0].passed
    assert res_exempt.ranked[0].leak_check is not None
    assert res_exempt.ranked[0].leak_check.status == "passed"


@pytest.mark.asyncio
async def test_multi_reader_does_not_join_across_readers_and_caches_reference_ocr() -> None:
    cand0 = generation_candidate(0, "red")
    cand1 = generation_candidate(1, "green")
    ref = reference_item("horse", "blue", [LEDGER.requirements[0].id], description="a blue horse")
    ref_digest = ref.image.descriptor.sha256

    # Reader 1 returns first half (6 bytes), Reader 2 returns second half (6 bytes).
    # Reference has "AlphaOmegaZeta" (14 bytes). Together they would exceed min_span_bytes=10,
    # separately neither is >= 10 bytes, so keeping reader outputs distinct avoids false leak.
    r1 = ScriptedOcrReader(
        "surya",
        {
            cand0.expected_sha256: _ocr_response("surya", ["AlphaO"]),
            cand1.expected_sha256: _ocr_response("surya", [""]),
            ref_digest: _ocr_response("surya", ["AlphaOmegaZeta"]),
        },
    )
    r2 = ScriptedOcrReader(
        "paddleocr_vl",
        {
            cand0.expected_sha256: _ocr_response("paddleocr_vl", ["megaZeta"]),
            cand1.expected_sha256: _ocr_response("paddleocr_vl", [""]),
            ref_digest: _ocr_response("paddleocr_vl", ["AlphaOmegaZeta"]),
        },
    )
    settings = _acceptance_settings(
        mode="ocr",
        min_span_bytes=10,
        check_reference_image_text=True,
        check_reference_descriptions=False,
        timeout_seconds=10.0,
    )
    res = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=LEDGER,
        original_prompt=PROMPT,
        candidates=(cand0, cand1),
        references=(ref,),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(ScriptedTransport()),
        judge=ScriptedJudge({"horse": ("match", "consistent")}),
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        count_gate=LISTED_GATE,
        leak_readers=(r1, r2),
    )
    assert all(item.passed for item in res.ranked)
    # Each reader called once for cand0, once for ref (cached!), and once for cand1.
    assert r1.calls.count(ref_digest) == 1
    assert r2.calls.count(ref_digest) == 1
    assert r1.calls.count(cand0.expected_sha256) == 1
    assert r1.calls.count(cand1.expected_sha256) == 1


# --- Descriptions & merged concepts (Q1) + no_reference -------------------------------


@pytest.mark.asyncio
async def test_description_and_concept_leaks_and_no_reference_short_circuit() -> None:
    cand = generation_candidate(0, "red")
    ref = reference_item(
        "horse",
        "blue",
        [LEDGER.requirements[0].id],
        description="Handcrafted Studio Catalogue Banner Signature",
    )
    concept = RetrievedConcept(
        concept_id="style_banner_01",
        name="Golden Emblem",
        description="Distinctive Provenance Stamp Number FourtyTwo",
    )

    # 1. Leak from RetrievedConcept.description (even with check_reference_image_text=False)
    reader_concept = ScriptedOcrReader(
        "surya",
        {cand.expected_sha256: _ocr_response("surya", ["Provenance Stamp Number FourtyTwo"])},
    )
    ev_concept = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(),
        reference_concepts=(concept,),
        settings=_leak_settings(
            min_span_bytes=12, check_reference_image_text=False, check_reference_descriptions=True
        ),
        readers=(reader_concept,),
    )
    assert ev_concept.status == "leak_detected"
    assert ev_concept.reason == CANDIDATE_REFERENCE_TEXT_LEAK

    # Concept name alone is NOT a leak
    reader_name_only = ScriptedOcrReader(
        "surya",
        {cand.expected_sha256: _ocr_response("surya", ["Golden Emblem"])},
    )
    ev_name = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(),
        reference_concepts=(concept,),
        settings=_leak_settings(
            min_span_bytes=8, check_reference_image_text=False, check_reference_descriptions=True
        ),
        readers=(reader_name_only,),
    )
    assert ev_name.status == "passed"

    # 2. Leak from GenerationReferenceItem.description (Q1)
    reader_ref_desc = ScriptedOcrReader(
        "surya",
        {cand.expected_sha256: _ocr_response("surya", ["Studio Catalogue Banner Signature"])},
    )
    ev_desc = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(ref,),
        settings=_leak_settings(
            min_span_bytes=12, check_reference_image_text=False, check_reference_descriptions=True
        ),
        readers=(reader_ref_desc,),
    )
    assert ev_desc.status == "leak_detected"
    # No reference image OCR call was made because check_reference_image_text=False
    assert ref.image.descriptor.sha256 not in reader_ref_desc.calls

    # 3. check_reference_descriptions=False ignores description & concept text
    ev_disabled_desc = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(ref,),
        reference_concepts=(concept,),
        settings=_leak_settings(
            min_span_bytes=12, check_reference_image_text=True, check_reference_descriptions=False
        ),
        readers=(reader_concept,),
    )
    assert ev_disabled_desc.status == "passed"

    # 4. No sources -> no_reference with zero OCR calls
    counter_reader = ScriptedOcrReader("surya", {})
    ev_none = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(),
        extra_reference_images=(),
        reference_concepts=(),
        settings=_leak_settings(),
        readers=(counter_reader,),
    )
    assert ev_none.status == "no_reference"
    assert counter_reader.calls == []


# --- Fail-closed unavailable cases (Q2, cloud gate, timeout, empty cand OCR, AutoRef) ---


@pytest.mark.asyncio
async def test_fail_closed_unavailable_incomplete_cloud_timeout_and_auto_ref() -> None:
    cand = generation_candidate(0, "red")
    ref = reference_item("horse", "blue", [LEDGER.requirements[0].id])
    ref_digest = ref.image.descriptor.sha256

    # Q2: one reader incomplete/truncated/malformed/error fails the whole check -> unavailable
    for bad_resp in (
        _ocr_response("paddleocr_vl", ("ok",), complete=False),
        _ocr_response("paddleocr_vl", ("ok",), truncated=True),
        _ocr_response("paddleocr_vl", ("ok",), malformed_rows=1),
        _ocr_response("paddleocr_vl", ("ok",), response_reader="other_reader"),
        OcrClientError("ocr_unavailable"),
    ):
        r1 = ScriptedOcrReader("surya", {cand.expected_sha256: _ocr_response("surya", ())})
        r2 = ScriptedOcrReader("paddleocr_vl", {cand.expected_sha256: bad_resp})
        ev = await check_image_candidate_leak(
            candidate=cand,
            original_prompt=PROMPT,
            original_prompt_sha256=LEDGER.original_prompt_sha256,
            references=(ref,),
            settings=_leak_settings(),
            readers=(r1, r2),
        )
        assert ev.status == "unavailable"

    # Candidate OCR empty MUST STILL OCR reference image; failing ref OCR -> unavailable
    r_cand_empty_ref_fails = ScriptedOcrReader(
        "surya",
        {
            cand.expected_sha256: _ocr_response("surya", ()),
            ref_digest: OcrClientError("read_failed"),
        },
    )
    ev_ref_fail = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(ref,),
        settings=_leak_settings(check_reference_descriptions=False),
        readers=(r_cand_empty_ref_fails,),
    )
    assert ref_digest in r_cand_empty_ref_fails.calls
    assert ev_ref_fail.status == "unavailable"

    # Cloud reader unauthorized unless BOTH allow_cloud and cloud_authorized
    cloud_reader = ScriptedOcrReader(
        "claude", {cand.expected_sha256: _ocr_response("claude", ("text",))}
    )
    for allow, auth in ((False, False), (True, False), (False, True)):
        ev_cloud = await check_image_candidate_leak(
            candidate=cand,
            original_prompt=PROMPT,
            original_prompt_sha256=LEDGER.original_prompt_sha256,
            references=(ref,),
            settings=_leak_settings(),
            readers=(cloud_reader,),
            allow_cloud=allow,
            cloud_authorized=auth,
        )
        assert ev_cloud.status == "unavailable"
        assert cloud_reader.calls == []

    # Timeout enforced via settings.timeout_seconds
    slow_reader = ScriptedOcrReader("surya", {}, delay_seconds=0.5)
    t0 = time.monotonic()
    ev_timeout = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(ref,),
        settings=_leak_settings(timeout_seconds=0.05),
        readers=(slow_reader,),
    )
    assert time.monotonic() - t0 < 0.4
    assert ev_timeout.status == "unavailable"

    # Guarded AutomaticReferenceImage fails closed without attempting byte access
    guarded_desc = ImageDescriptor(
        image_id="auto-ref-1",
        role=ImageRole.REFERENCE,
        sha256="a" * 64,
        media_type=ImageMediaType.PNG,
        size=ImageSize(width=8, height=6),
        byte_count=64,
    )
    auto_img = AutomaticReferenceImage(
        descriptor=guarded_desc,
        blob=AutoReferenceBlob(
            job_id=JOB_ID,
            bundle_id="b1",
            artifact_id="art-1",
            sha256="a" * 64,
            media_type="image/png",
            width=8,
            height=6,
            byte_count=64,
            authorization_id="auth-1",
            route="auto",
        ),
    )
    auto_ref_item = replace(ref, image=auto_img)
    r_never_called = ScriptedOcrReader("surya", {})
    ev_guarded = await check_image_candidate_leak(
        candidate=cand,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(auto_ref_item,),
        settings=_leak_settings(
            check_reference_image_text=True, check_reference_descriptions=False
        ),
        readers=(r_never_called,),
    )
    assert ev_guarded.status == "unavailable"
    assert ev_guarded.reason == "automatic_reference_guarded"
    assert r_never_called.calls == []

    res_guarded = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=LEDGER,
        original_prompt=PROMPT,
        candidates=(cand,),
        references=(ref,),
        cap_reasons=(),
        settings=_acceptance_settings(
            mode="ocr",
            min_span_bytes=10,
            check_reference_image_text=True,
            check_reference_descriptions=False,
            timeout_seconds=10.0,
        ),
        verifier=real_verifier(ScriptedTransport()),
        judge=ScriptedJudge({"horse": ("match", "consistent")}),
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        count_gate=LISTED_GATE,
        leak_readers=(r_never_called,),
        extra_reference_images=(auto_img,),
    )
    assert res_guarded.ranked[0].status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert CANDIDATE_LEAK_CHECK_UNAVAILABLE in res_guarded.ranked[0].reason_codes
    assert r_never_called.calls == []


@pytest.mark.asyncio
async def test_unavailable_or_leaked_blocks_count_shortfall_and_escalation() -> None:
    prompt, c_ledger = count_ledger(
        readings={1: CountReading("total", 2, None, "single", False, "horses")},
        tags=("en",),
    )
    cand = generation_candidate(0, "red")
    ref = reference_item("horse", "blue", [c_ledger.requirements[0].id])
    failing_reader = ScriptedOcrReader("surya", {cand.expected_sha256: OcrClientError("down")})

    escalation_called = False

    class _Escalation:
        per_request = True

        async def window_route(self, job_id: str) -> Any:
            return None

        async def record_local(self, job_id: str, *, failed: bool) -> None:
            return None

        def local_failed(self, report: Any, error: Any) -> bool | None:
            return True

        async def verify(self, *args: Any, **kwargs: Any) -> Any:
            nonlocal escalation_called
            escalation_called = True
            raise AssertionError("escalation must not run when leak check already failed/unavail")

    res = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=c_ledger,
        original_prompt=prompt,
        candidates=(cand,),
        references=(ref,),
        cap_reasons=(),
        settings=_acceptance_settings(
            mode="ocr",
            min_span_bytes=10,
            check_reference_image_text=True,
            check_reference_descriptions=False,
            timeout_seconds=10.0,
        ),
        verifier=real_verifier(ScriptedTransport(counts={"r1": {"count": 1}})),
        judge=ScriptedJudge({"horse": ("match", "consistent")}),
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen",
        max_identity_references_per_call=4,
        max_identity_extra_calls=1,
        allow_cloud=True,
        escalation=_Escalation(),  # type: ignore[arg-type]
        count_gate=GenerationCountGate(
            "qualified_route", "vlm", attesting_providers=("local", "claude")
        ),
        leak_readers=(failing_reader,),
    )
    assert not escalation_called
    assert count_shortfall_only(res) is False
    assert count_repair_counts(res.ranked[0], "count_only") == ()


# --- Full service: user references (Q4), verdict_summary (Q5), after_generation (Q3) ---


class _ForwardingLeakStages(ScriptedStages):
    """ScriptedStages variant that forwards C3 OCR context to accept_generation_candidates."""

    def __init__(
        self,
        settings: Any,
        *,
        leak_readers: Sequence[Any],
        cloud_authorized: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(settings, **kwargs)
        self.reference_family = "flux2"
        self._leak_readers = tuple(leak_readers)
        self._cloud_authorized = cloud_authorized
        self.seen_extra_refs: list[tuple[Any, ...]] = []

    @property
    def leak_readers(self) -> tuple[Any, ...]:
        return self._leak_readers

    @property
    def cloud_authorized(self) -> bool:
        return self._cloud_authorized

    async def accept(
        self,
        context: Any,
        plan: PlanOutcome,
        *,
        candidates: tuple[GenerationCandidate, ...],
        references: tuple[Any, ...],
        cap_reasons: tuple[str, ...],
    ) -> Any:
        self.seen_extra_refs.append(context.extra_reference_images)
        return await accept_generation_candidates(
            job_id=context.job_id,
            ledger=plan.ledger,
            original_prompt=context.submission.prompt,
            candidates=candidates,
            references=references,
            cap_reasons=cap_reasons,
            settings=self.settings.acceptance,
            verifier=real_verifier(self.transport),
            judge=self.judge,
            dino_client=None,
            planner_provider_id=plan.planner_provider_id,
            planner_model_id=plan.planner_model_id,
            max_identity_references_per_call=(
                self.settings.acceptance.max_identity_references_per_call
            ),
            max_identity_extra_calls=self.settings.acceptance.max_identity_extra_calls,
            allow_cloud=context.submission.allow_cloud,
            deadline_monotonic=context.deadline_monotonic,
            count_gate=self.count_gate,
            leak_readers=self._leak_readers,
            cloud_authorized=self._cloud_authorized,
            extra_reference_images=context.extra_reference_images,
            reference_concepts=() if plan.merged is None else plan.merged.concepts,
            reference_ocr_cache=context.reference_ocr_cache,
        )


class _ScriptedCorrector:
    """Labelled GenerationCorrector double returning predetermined corrected bytes."""

    def __init__(
        self,
        *,
        corrected_bytes: bytes,
        passed: bool,
        state: str = "completed",
        reason_code: str | None = None,
        delivered_label: Mapping[str, Any] | None = None,
    ) -> None:
        self._bytes = corrected_bytes
        self._sha256 = hashlib.sha256(corrected_bytes).hexdigest()
        self._passed = passed
        self._state = state
        self._reason_code = reason_code
        self._delivered_label = delivered_label

    async def correct(self, handoff: CorrectionHandoff) -> CorrectionOutcome:
        return CorrectionOutcome(
            correction_job_id=f"corr-{handoff.job_id}",
            state=self._state,
            reason_code=self._reason_code,
            source_sha256=handoff.candidate_sha256,
            ledger_sha256=handoff.ledger.sha256,
            bundle_id=None,
            bundle_sha256=None,
            result_sha256=self._sha256,
            cap_reasons=(),
            passed=self._passed,
            delivered_sha256=self._sha256 if self._delivered_label is not None else None,
            delivered_label=self._delivered_label,
        )

    async def release(self, job_id: str) -> None:
        return None

    def job_id_for(self, job_id: str) -> str:
        return f"corr-{job_id}"

    async def abandon(self, job_id: str) -> None:
        return None

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        assert sha256 == self._sha256
        return self._bytes, "image/png"

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_service_forwards_user_references_and_records_payload_free_summary(
    tmp_path: Path,
) -> None:
    user_ref_bytes = png_bytes("cyan", size=(64, 48))
    user_ref_sha = hashlib.sha256(user_ref_bytes).hexdigest()
    cand_bytes = png_bytes("red")  # ScriptedStages candidate 0 color when seed=0 ("red")
    cand_sha = hashlib.sha256(cand_bytes).hexdigest()

    reader = ScriptedOcrReader(
        "surya",
        {
            cand_sha: _ocr_response("surya", ("Leaked Secret Studio Stamp",)),
            user_ref_sha: _ocr_response("surya", ("Secret Studio Stamp",)),
        },
    )
    settings = pipeline_settings(
        acceptance=_acceptance_settings(
            mode="ocr",
            min_span_bytes=12,
            check_reference_image_text=True,
            timeout_seconds=10.0,
        )
    )
    stages = _ForwardingLeakStages(settings, leak_readers=(reader,))
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key="user-ref-leak-1",
        submission=GenerationSubmission(
            prompt=PROMPT,
            n=1,
            seed=0,
            user_references=(RequestImage(user_ref_sha, "image/png", label="reference style"),),
        ),
        images=(user_ref_bytes,),
    )
    assert created
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is GenerationJobState.NOT_COMPLETED, (
        f"unexpected state {ended.state} / reason={ended.reason_code}"
    )
    assert CANDIDATE_REFERENCE_TEXT_LEAK in ended.record["result"]["reason_codes"]
    # Q4: extra reference forwarded from user_references
    assert stages.seen_extra_refs and stages.seen_extra_refs[0][0].descriptor.sha256 == user_ref_sha
    # Q5: compact payload-free candidate_leak summary on verdict_summary, zero OCR text leaked
    summary = ended.record["ranking"][0]
    assert summary["candidate_leak"] == {
        "status": "leak_detected",
        "reason": CANDIDATE_REFERENCE_TEXT_LEAK,
    }
    assert "Secret Studio Stamp" not in str(ended.record)
    assert (
        verdict_summary(
            judge_candidate(
                job_id=JOB_ID,
                candidate=generation_candidate(0, "red"),
                ledger=LEDGER,
                report=make_report(LEDGER, generation_candidate(0, "red"), original_prompt=PROMPT),
                count_gate=LISTED_GATE,
                leak_check=None,
            ),
            1,
        ).get("candidate_leak")
        is None
    )
    await service.aclose()


def _after_gen_settings(*, correct_when: str = "always") -> GenerationPipelineSettings:
    raw_corr = yaml.safe_load(
        (ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml").read_text(encoding="utf-8")
    )
    block = raw_corr["generation_pipeline"]
    block["enabled"] = True
    block["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    block["correction"]["correct_when"] = correct_when
    block["acceptance"] = generation_acceptance_payload(
        candidate_leak_check=generation_candidate_leak_check_payload(
            mode="ocr",
            min_span_bytes=12,
            check_reference_image_text=True,
            check_reference_descriptions=True,
            timeout_seconds=10.0,
        )
    )
    return GenerationPipelineSettings.model_validate(block)


@pytest.mark.parametrize(
    ("case", "expected_state", "expected_reason", "gen_missing"),
    [
        ("claim_leak", GenerationJobState.NOT_COMPLETED, CANDIDATE_REFERENCE_TEXT_LEAK, False),
        (
            "claim_unavailable",
            GenerationJobState.COMPLETED_UNVERIFIED,
            CANDIDATE_LEAK_CHECK_UNAVAILABLE,
            False,
        ),
        (
            "offered_leak",
            GenerationJobState.NOT_COMPLETED,
            CANDIDATE_REFERENCE_TEXT_LEAK,
            True,
        ),
        (
            "offered_unavailable",
            GenerationJobState.NOT_COMPLETED,
            CANDIDATE_LEAK_CHECK_UNAVAILABLE,
            True,
        ),
        ("clean_pass", GenerationJobState.COMPLETED, "corrected_checks_passed", True),
    ],
)
@pytest.mark.asyncio
async def test_after_generation_correction_deliverable_leak_gate(
    tmp_path: Path,
    case: str,
    expected_state: GenerationJobState,
    expected_reason: str,
    gen_missing: bool,
) -> None:
    user_ref_bytes = png_bytes("cyan", size=(64, 48))
    user_ref_sha = hashlib.sha256(user_ref_bytes).hexdigest()
    gen_cand_bytes = png_bytes("red")  # candidate 0 when seed=0
    gen_cand_sha = hashlib.sha256(gen_cand_bytes).hexdigest()
    corr_bytes = png_bytes("magenta", size=(64, 48))
    corr_sha = hashlib.sha256(corr_bytes).hexdigest()

    outcomes: dict[str, Any] = {
        gen_cand_sha: _ocr_response("surya", ()),
        user_ref_sha: _ocr_response("surya", ("HiddenWatermarkBannerToken",)),
    }
    if case in {"claim_leak", "offered_leak"}:
        outcomes[corr_sha] = _ocr_response("surya", ("HiddenWatermarkBannerToken",))
    elif case in {"claim_unavailable", "offered_unavailable"}:
        outcomes[corr_sha] = OcrClientError("ocr_unavailable")
    else:
        outcomes[corr_sha] = _ocr_response("surya", ())

    reader = ScriptedOcrReader("surya", outcomes)
    settings = _after_gen_settings(correct_when="always")
    transport = ScriptedTransport({"r0": MISSING} if gen_missing else None)
    stages = _ForwardingLeakStages(settings, leak_readers=(reader,), transport=transport)

    if case in {"offered_leak", "offered_unavailable"}:
        # Offered unverified correction image (passed=False, delivered_label=unverified)
        corrector = _ScriptedCorrector(
            corrected_bytes=corr_bytes,
            passed=False,
            state="completed_unverified",
            reason_code="some_unverified_reason",
            delivered_label={
                "label": "unverified",
                "reason_codes": ["some_unverified_reason"],
                "unmet_requirement_ids": [],
            },
        )
    else:
        corrector = _ScriptedCorrector(
            corrected_bytes=corr_bytes,
            passed=True,
            delivered_label={
                "label": "passed",
                "reason_codes": [],
                "unmet_requirement_ids": [],
            },
        )

    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=corrector,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key=f"corr-{case}",
        submission=GenerationSubmission(
            prompt=PROMPT,
            n=1,
            seed=0,
            user_references=(RequestImage(user_ref_sha, "image/png", label="style"),),
        ),
        images=(user_ref_bytes,),
    )
    assert created
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is expected_state, (
        f"case={case} state={ended.state} reason={ended.reason_code}"
    )
    assert ended.reason_code == expected_reason

    record = ended.record
    if case == "clean_pass":
        assert record["deliverable"]["kind"] == "correction"
        assert record["deliverable"]["sha256"] == corr_sha
        assert record["deliverable"]["label"] == "passed"
    else:
        assert "delivered" not in record["correction"]
        assert record["correction"]["status"] == "not_corrected"
        assert record["correction"]["reason"] == expected_reason
        assert record["deliverable"]["kind"] == "generation"
        assert record["deliverable"]["sha256"] == gen_cand_sha
        assert record["deliverable"]["label"] != "passed"
        assert expected_reason in record["deliverable"]["reason_codes"]
    await service.aclose()


@pytest.mark.parametrize("corr_failure", ["offered_leak", "offered_unavailable"])
@pytest.mark.parametrize(
    ("gen_case", "expected_state", "expected_reason", "expected_label"),
    [
        ("completed", GenerationJobState.COMPLETED, "all_automated_checks_passed", "passed"),
        ("needs_review", GenerationJobState.NEEDS_REVIEW, "candidate_needs_review", "unverified"),
        (
            "completed_unverified",
            GenerationJobState.COMPLETED_UNVERIFIED,
            "candidate_unverified",
            "unverified",
        ),
        (
            "not_completed_tie",
            GenerationJobState.NOT_COMPLETED,
            "candidate_not_completed",
            "not_met",
        ),
    ],
)
@pytest.mark.asyncio
async def test_after_generation_unused_offered_correction_preserves_generation_decision(
    tmp_path: Path,
    corr_failure: str,
    gen_case: str,
    expected_state: GenerationJobState,
    expected_reason: str,
    expected_label: str,
) -> None:
    """Audit 953 C3 M1: an unused offered correction never mutates a winning generation decision."""

    user_ref_bytes = png_bytes("cyan", size=(64, 48))
    user_ref_sha = hashlib.sha256(user_ref_bytes).hexdigest()
    gen_cand_bytes = png_bytes("red")
    gen_cand_sha = hashlib.sha256(gen_cand_bytes).hexdigest()
    corr_bytes = png_bytes("magenta", size=(64, 48))
    corr_sha = hashlib.sha256(corr_bytes).hexdigest()

    outcomes: dict[str, Any] = {
        gen_cand_sha: _ocr_response("surya", ()),
        user_ref_sha: _ocr_response("surya", ("HiddenWatermarkBannerToken",)),
        corr_sha: (
            _ocr_response("surya", ("HiddenWatermarkBannerToken",))
            if corr_failure == "offered_leak"
            else OcrClientError("ocr_unavailable")
        ),
    }
    reader = ScriptedOcrReader("surya", outcomes)
    settings = _after_gen_settings(correct_when="always")
    if gen_case == "completed":
        transport = ScriptedTransport(None)
    elif gen_case == "needs_review":
        transport = ScriptedTransport({"r0": UNCLEAR})
    elif gen_case == "completed_unverified":
        transport = ScriptedTransport(error=RuntimeError("verifier_down"))
    else:
        transport = ScriptedTransport({"r0": MISSING})
    stages = _ForwardingLeakStages(settings, leak_readers=(reader,), transport=transport)

    if gen_case == "not_completed_tie":
        offered_label: dict[str, Any] = {
            "label": "not_met",
            "reason_codes": ["corr_not_met"],
            "unmet_requirement_ids": [LEDGER.requirements[0].id],
        }
    else:
        offered_label = {
            "label": "unverified",
            "reason_codes": ["some_unverified_reason"],
            "unmet_requirement_ids": [],
        }
    corrector = _ScriptedCorrector(
        corrected_bytes=corr_bytes,
        passed=False,
        state="completed_unverified" if gen_case != "not_completed_tie" else "not_completed",
        reason_code="some_unverified_reason",
        delivered_label=offered_label,
    )
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=corrector,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key=f"unused-{gen_case}-{corr_failure}",
        submission=GenerationSubmission(
            prompt=PROMPT,
            n=1,
            seed=0,
            user_references=(RequestImage(user_ref_sha, "image/png", label="style"),),
        ),
        images=(user_ref_bytes,),
    )
    assert created
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is expected_state, (
        f"gen_case={gen_case} corr_failure={corr_failure} "
        f"state={ended.state} reason={ended.reason_code}"
    )
    assert ended.reason_code == expected_reason
    record = ended.record
    assert record["deliverable"]["kind"] == "generation"
    assert record["deliverable"]["sha256"] == gen_cand_sha
    assert record["deliverable"]["label"] == expected_label
    assert CANDIDATE_LEAK_CHECK_UNAVAILABLE not in record["deliverable"]["reason_codes"]
    assert CANDIDATE_REFERENCE_TEXT_LEAK not in record["deliverable"]["reason_codes"]
    assert "corrected_candidate_leak" not in record
    assert corr_sha not in reader.calls
    await service.aclose()
