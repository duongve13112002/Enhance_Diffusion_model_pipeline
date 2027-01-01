"""The edit rewrite stays a compile-time addition (R3-MERGED-VLM M3b, pre-mortem class 8).

It reaches the editor request through support assembly and the compilers, and nothing else reads
it: verification, the deliverable label, the result gate and the review store never see it, so an
unverifiable result is never made verifiable (or passed) by its presence. The module scan is a
fail-closed allowlist: a new reader of ``rewritten_intent`` fails it until it is reviewed here.
"""

from __future__ import annotations

import inspect
import re
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_support_assembly import (
    NATIVE_ONLY_PRESERVATION,
    SamExecutor,
    _approved,
    _mask,
    _request,
    _request_binding_problem,
)

from image_correction.deliverable_label import LABEL_PASSED, EditLabelState, edit_label_for
from image_correction.editor_contracts import RewrittenIntent
from image_correction.support_assembly import assemble_correction_pipeline_input

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
# Every module that names the field, and why it may.
ALLOWED_READERS = {
    "editor_contracts.py": "the record, its renderer and the request field",
    "edit_compiler.py": "V06 and FLUX correction compilers",
    "flux_correction_prompt.py": "FLUX correction renderer",
    "reference_prompt_compiler.py": "indexed Qwen, FLUX reference and Gemini compilers",
    "flux_prompt_preflight.py": "the pre-review prompt view (same compilers)",
    "prompt_budget.py": "the generic counter protocol's plan-time preflight signature",
    "flux_prompt_tokens.py": "FLUX counter preflight: passes the rewrite to the same compilers",
    "qwen_prompt_tokens.py": "Qwen counter preflight: passes the rewrite to the same compilers",
    "local_editor.py": "the SDXL CLIP refusal",
    "reference_multipass.py": "the reference pass clears it",
    "support_assembly.py": "the route-only support field and the editor request",
    "reviewed_authorizations.py": "refuses to store it; the stored bundle supplies it",
    "edit_rewrite_execution.py": "the first-pass seam",
    "correction_production.py": "the gate-time fit check",
    "merged_vlm_edit.py": "names the request field in its module docstring only",
}
# What no post-edit module may name: the rewrite, the check that admitted it, the candidate ledger.
READER_NEEDLES = (
    "rewritten_intent",
    "editor_rewrite_lines",
    "edit_rewrite",
    "model_check",
    "candidate_ledger",
    "merged_vlm_equivalence",
)
REWRITE_READER = re.compile(r"rewritten_intent|editor_rewrite_lines")


def test_only_the_reviewed_modules_name_the_rewritten_intent() -> None:
    names = {
        path.name
        for path in SRC.glob("*.py")
        if REWRITE_READER.search(path.read_text(encoding="utf-8"))
    }

    assert names <= set(ALLOWED_READERS), sorted(names - set(ALLOWED_READERS))
    # The allowlist is not stale either: a reviewed reader that stopped reading is removed.
    assert set(ALLOWED_READERS) <= names, sorted(set(ALLOWED_READERS) - names)


@pytest.mark.parametrize(
    "module",
    [
        "result_gate.py",
        "technical_verifier.py",
        "correction_jobs.py",
        "correction_review_operator.py",
        "correction_api.py",
        "deterministic_composite.py",
        "deliverable_label.py",
        "automatic_review.py",
    ],
)
def test_post_edit_label_reads_plan_ledger_ignoring_rewrite(module: str) -> None:
    """Class 8: verification, the label and the stores read the plan and ledger only."""

    text = (SRC / module).read_text(encoding="utf-8")

    for needle in READER_NEEDLES:
        assert needle not in text, (module, needle)


# M3c: the model check and the candidate ledger are as private to admission as the rewrite is. The
# candidate ledger is built inside the check and dropped; only digests and the pairs are bound.
MODEL_CHECK_NEEDLES = ("model_check", "candidate_ledger", "merged_vlm_equivalence")
MODEL_CHECK_READERS = {
    "claude_merged_escalation.py": "planning text-stage IDs for ledger call identity",
    "config.py": "documents the option in the settings docstring",
    "correction_gate.py": "binds the admitted record into the bundle and checks its pairs",
    "gemini_merged_primary.py": "planning text-stage IDs for ledger call identity",
    "knowledge_declared_names_settings.py": "declared-name visibility mode, refused at load",
    "openai_merged_primary.py": (
        "planning text-stage IDs, and the codec that rebuilds the check request before sending"
    ),
    "merged_vlm_edit.py": "the planner: admission and the bound record",
    "merged_vlm_equivalence.py": "the contract itself",
    "merged_vlm_generation.py": "passes the configured check to the planner",
    "openai_audit_enhancement.py": "the enhancement adapter requests the bound candidate ledger",
    "prompt_enhancement.py": "extracts the candidate ledger and its lineage digest",
    "reply_failure_evidence.py": "names the equivalence reply codes it records",
    # Evidence-hash manifests list the module file name.
    "flux2_private_http.py": "evidence-hash manifest",
    "gemini_reference_smoke.py": "evidence-hash manifest",
    "images_edit_served_evidence.py": "evidence-hash manifest",
    "qwen21_qualification.py": "evidence-hash manifest",
}


def test_only_the_reviewed_modules_name_the_model_check_or_the_candidate_ledger() -> None:
    names = {
        path.name
        for path in SRC.glob("*.py")
        if any(needle in path.read_text(encoding="utf-8") for needle in MODEL_CHECK_NEEDLES)
    }

    assert names <= set(MODEL_CHECK_READERS), sorted(names - set(MODEL_CHECK_READERS))
    assert set(MODEL_CHECK_READERS) <= names, sorted(set(MODEL_CHECK_READERS) - names)


@given(
    state=st.sampled_from(["completed", "completed_unverified", "awaiting_candidate_review"]),
    certified=st.booleans(),
    unmet_list=st.booleans(),
    readable=st.booleans(),
    soft_guide=st.booleans(),
    unedited=st.booleans(),
)
def test_unverifiable_post_edit_result_never_yields_passed_label(
    state: EditLabelState,
    certified: bool,
    unmet_list: bool,
    readable: bool,
    soft_guide: bool,
    unedited: bool,
) -> None:
    """The single writer of ``passed`` takes no rewrite input and passes only a verified result."""

    label = edit_label_for(
        state,
        reason_code=None,
        composite_certified=certified,
        unmet_list_available=unmet_list,
        report_readable=readable,
        soft_guide_mask=soft_guide,
        source_unedited=unedited,
    )

    assert not any("rewrite" in name for name in inspect.signature(edit_label_for).parameters)
    verified = certified and unmet_list and readable and not soft_guide and not unedited
    assert (label.label == LABEL_PASSED) == (state == "completed" and verified)


# ----------------------------------------------------------------------------- assembly


def test_refused_rewrite_leaves_compiled_instruction_byte_identical_to_base() -> None:
    """Assembly adds the field to the editor request and changes nothing else about it."""

    from image_correction.edit_compiler import compile_edit_instruction

    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    request = _approved(_request(editor_seed=7), executor)
    plain = assemble_correction_pipeline_input(
        request,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    rewrite = RewrittenIntent(text="entity:cat", keep_pose=True, keep_layout=False)
    executor_again = SamExecutor((_mask((1, 1, 5, 6)),))
    rewritten = assemble_correction_pipeline_input(
        replace(_approved(_request(editor_seed=7), executor_again), rewritten_intent=rewrite),
        sam_executor=executor_again,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )

    assert plain.edit_request is not None and rewritten.edit_request is not None
    assert plain.edit_request.rewritten_intent is None
    assert "rewritten_intent" not in plain.edit_request.model_dump()
    assert rewritten.edit_request.rewritten_intent == rewrite
    # Every other request field, the mask and the verified bindings are the same bytes.
    kept = rewritten.edit_request.model_copy(update={"rewritten_intent": None})
    assert kept == plain.edit_request
    assert _request_binding_problem(rewritten, rewritten.edit_request) is None
    # The refused or absent rewrite compiles to exactly the earlier instruction.
    assert (
        compile_edit_instruction(kept).sha256 == compile_edit_instruction(plain.edit_request).sha256
    )
    assert (
        compile_edit_instruction(rewritten.edit_request).sha256
        != compile_edit_instruction(plain.edit_request).sha256
    )


@pytest.mark.parametrize("value", ["text", {"text": "x"}, 3, b"x"])
def test_support_request_refuses_a_rewrite_that_is_not_the_contract_record(value: object) -> None:
    with pytest.raises(ValueError, match="rewritten intent is invalid"):
        replace(_request(), rewritten_intent=value)
