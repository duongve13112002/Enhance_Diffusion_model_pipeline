"""Decision 755 pre-mortem scenarios 17, 18, 20, 27 and the local halves of 11/12.

The rewrite runs through the real ``PromptEnhancer`` checks (image-index refusal, the
model-text reader, the generator budget and the additive ledger). The VLM client, lease,
model-text reader and generator tokenizer are labelled test doubles (``GenHarness``,
``qwen.AsyncFakeTransport``); nothing here is live inference and no model, GPU or provider
is called.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.prompt_enhancement import LEDGER_STAGE, REWRITE_STAGE
from image_correction.qwen_client import AsyncQwenClient, QwenClientError
from image_correction.reference_image_text import ReferenceImageTextReader
from image_correction.vast_flow_profile import merge_overlay
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.unit import test_qwen_client as qwen
from tests.unit.test_generation_enhancement import (
    CLEAN,
    CLEAN_ITEMS,
    GenHarness,
    attachment,
    enabled_payload,
    enhancer_slot_overflow_payload,
)
from tests.unit.test_prompt_enhancement_modes import (
    FOX_ITEMS,
    ORIGINAL,
    enhancement_settings,
    reply,
    rewrite,
    trusted_ledger,
)
from tests.unit.test_text_check import ocr_line, ocr_response

# Scenario 17: text a kept reference shows (a stock-photo watermark), copied into the rewrite.
WATERMARK = "ACME STOCK PHOTO"
LEAK_TEXT = f"a red fox, twilight, a watermark reading {WATERMARK}"
LEAK_ITEMS = (
    *CLEAN_ITEMS,
    ("entity", "watermark"),
    ("attribute", f"a watermark reading {WATERMARK}"),
)
LEAK_BINDINGS = {1: (0,), 4: (3,)}
# Scenario 18: ORIGINAL says "no hat"; the kept reference shows a fox wearing one.
HAT_ENTITY_TEXT = "a red fox, no hat, twilight, a straw cap on its head"
HAT_ENTITY_ITEMS = (*FOX_ITEMS, ("entity", "a straw cap"), ("relation", "on its head"))
HAT_ENTITY_BINDINGS = {1: (0,), 6: (5,)}
HAT_ATTRIBUTE_TEXT = "a red fox, no hat, twilight, wearing a straw cap"
HAT_ATTRIBUTE_ITEMS = (*FOX_ITEMS, ("attribute", "wearing a straw cap"))
HAT_ATTRIBUTE_BINDINGS = {1: (0,), 5: (2,)}


def script(
    candidate: str, items: Any, bindings: Mapping[int, tuple[int, ...]] | None
) -> dict[str, Any]:
    return {REWRITE_STAGE: [rewrite(candidate)], LEDGER_STAGE: [reply(items, bindings=bindings)]}


# Scenario 17 (R-261): FINDING 755-17. The rewrite route has no reference-text check: the
# model-text reader reads image-index presence only (``prompt_enhancement.py`` ``_calls``), the
# additive ledger admits an added ENTITY/ATTRIBUTE beside an original without NEGATIVE/COUNT,
# and the one R-261 span check (``merged_reference_leak.carries_reference_text``) is wired to the
# merged-VLM routes only and compares shown concept descriptions, not text visible in pixels.
# Decision 760 (user: the check is optional, ``false`` in every committed profile; the VLM and its
# rewrite prompt are the main defence): with ``reference_text_check`` on, the same double is
# refused. The OCR reader is a labelled double (``OcrReaderDouble``); the off case is the
# "accepted today" pin below.
class OcrReaderDouble:
    reader_id = "surya"

    def read(self, image_bytes: bytes) -> Any:
        return ocr_response(self.reader_id, lines=(ocr_line(WATERMARK),))


@pytest.mark.asyncio
async def test_rewrite_reference_text_leak_refused() -> None:
    harness = GenHarness(
        script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS),
        reference_text_check=True,
        reference_text_min_span_bytes=8,
    )
    harness.enhancer._reference_text_reader = ReferenceImageTextReader([OcrReaderDouble()])
    result = await harness.run(CLEAN, references=(attachment(1),))
    assert harness.calls[0]["images"] == (attachment(1),)
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "reference_text_copied"


@pytest.mark.asyncio
async def test_rewrite_reference_text_leak_is_accepted_today_as_measured() -> None:
    # The measured behaviour behind FINDING 755-17, pinned so a silent change is seen.
    harness = GenHarness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS))
    result = await harness.run(CLEAN, references=(attachment(1),))
    assert result.enhanced_prompt == LEAK_TEXT
    assert result.lineage["reason"] == "ledger_additive_verified"
    assert {
        "kind": "attribute",
        "value": f"a watermark reading {WATERMARK}",
        "mandatory": False,
    } in (result.lineage["added_details"])


# Scenario 18 (R-226): the negated item re-enters from a kept reference.
@pytest.mark.asyncio
async def test_rewrite_negated_reference_item_refused() -> None:
    harness = GenHarness(script(HAT_ENTITY_TEXT, HAT_ENTITY_ITEMS, HAT_ENTITY_BINDINGS))
    result = await harness.run(ORIGINAL, references=(attachment(1),))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "entity_added_in_negation_scope"
    assert result.lineage["verified"] is False
    # One rewrite and one ledger call; no repair, no other provider (186: plain prompt).
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE, LEDGER_STAGE]


# Sibling form: the candidate ledger names the negated item only as an attribute of a kept
# entity (no new entity).
@pytest.mark.asyncio
async def test_rewrite_negated_reference_item_as_attribute_refused() -> None:
    candidate = trusted_ledger(
        HAT_ATTRIBUTE_TEXT, HAT_ATTRIBUTE_ITEMS, bindings=HAT_ATTRIBUTE_BINDINGS
    )
    assert {item.code for item in candidate.diagnostics} == {"planner_binding_negative_scope"}
    harness = GenHarness(script(HAT_ATTRIBUTE_TEXT, HAT_ATTRIBUTE_ITEMS, HAT_ATTRIBUTE_BINDINGS))
    result = await harness.run(ORIGINAL, references=(attachment(1),))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE, LEDGER_STAGE]


# Scenario 27: a rewrite cut by the work deadline still leaves a record and the plain prompt.
@pytest.mark.asyncio
async def test_rewrite_deadline_cut_leaves_record() -> None:
    harness = GenHarness({REWRITE_STAGE: [(1.0, rewrite(CLEAN))]})
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.05, timeout_seconds=0.1)
    reference = attachment(1)
    result = await harness.run(CLEAN, references=(reference,))
    lineage = result.lineage
    assert result.enhanced_prompt is None and lineage["reason"] == "timeout"
    assert lineage["verified"] is False
    # The record names the timer, the configured deadlines and what was sent (hashes only).
    timing = lineage["timing"]
    assert timing["reason"] == "timeout"
    assert timing["timer_fired"] in {"work_deadline", "call_deadline"}
    assert timing["configured"]["timeout_seconds"] == 0.1
    assert [item["sha256"] for item in lineage["reference_images"]] == [reference.sha256]
    assert "data" not in lineage["reference_images"][0]
    # One rewrite call, no ledger call, no retry; the lease is closed.
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]
    assert harness.entered == harness.closed == 1


# Scenario 20: the local OpenAI-compatible request keeps the r6d parts; the 755 bound only
# changes the completion bound (r6d sent no per-call bound).
def _local_client(tmp_path: Any, **config: Any) -> tuple[AsyncQwenClient, Any]:
    transport = qwen.AsyncFakeTransport([qwen._response(rewrite(CLEAN)) for _ in range(2)])
    settings = QwenClientConfig(
        base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local", **config
    )
    return AsyncQwenClient(project_root=tmp_path, config=settings, transport=transport), transport


async def _send(client: AsyncQwenClient, images: tuple[Any, ...], bound: int | None) -> Any:
    return await client.request_inline_completion(
        system_text="Rewrite the prompt.",
        user_text=CLEAN,
        images=images,
        owner_run_id="job-755-local",
        stage=REWRITE_STAGE,
        response_schema={"type": "object"},
        timeout_seconds=5.0,
        max_output_tokens=bound,
    )


def test_local_rewrite_image_parts_unchanged(tmp_path: Path) -> None:
    references = (attachment(1), attachment(2))
    client, transport = _local_client(tmp_path)

    async def both() -> None:
        await _send(client, references, None)
        await _send(client, references, 1024)

    asyncio.run(both())
    r6d_shape, bounded = transport.calls
    assert bounded["messages"] == r6d_shape["messages"]
    changed = {key for key in r6d_shape if r6d_shape[key] != bounded[key]}
    assert changed == {"max_output_tokens"}
    assert bounded["max_output_tokens"] == 1024
    parts = [
        part
        for message in bounded["messages"]
        if isinstance(message.get("content"), list)
        for part in message["content"]
    ]
    image_parts = [part for part in parts if part.get("type") == "image_url"]
    assert len(image_parts) == len(references)


# Scenarios 11/12, local half. A managed-local vision profile always pins a projector
# (``config.py`` "managed-local vision deployment requires pinned artifacts"), so a text-only
# managed profile cannot load; more references than the role's slot holds are refused at load.
def test_local_rewrite_images_over_the_profile_slot_refused_at_load() -> None:
    raw, _, _ = enhancer_slot_overflow_payload()
    with pytest.raises(ValidationError, match="does not fit the enhancer role"):
        RuntimeSettings.model_validate(raw)


def test_local_text_only_managed_profile_refused_at_load() -> None:
    raw = enabled_payload()
    raw["vision"]["mmproj_filename"] = None
    with pytest.raises(ValidationError, match="requires pinned artifacts"):
        RuntimeSettings.model_validate(raw)


# Scenario 30: the approval diff. r6d no longer loads (C9), so ``run_approval_gate.py record``
# refuses it; the diff is the leaf diff of the two profile documents.
ROOT = Path(__file__).resolve().parents[2]
R6D = "configs/evaluation/demo706-gen.local.yaml"
R6E = "configs/evaluation/demo706-gen-r6e.local.yaml"
R6D_PREFLIGHT = "configs/evaluation/demo706-gpu-preflight-gen-job-c11-r6d.local.yaml"
_LIMITS = "/claude/ledger/named_escalation_role_limits"
_PREDECESSOR = "/claude/ledger/predecessor_window"
_GRANT = "/claude/escalation/named_primary_roles"
_INFERENCE = "/claude/role_inference/prompt_enhancement_primary"
# The D5 key list (Step 0) as measured r6d -> r6e in part 3, plus the one key part 3 recorded
# beyond D5 (``roles/merged_vlm/enabled``: an enabled escalation would need a 236 trigger) and
# the C1/C2/C3 keys the PM answers added (predecessor, zero limits, partition, role row).
R6E_APPROVED_DIFF = frozenset(
    {
        "/claude/escalation/budget/max_calls_per_day",
        "/claude/escalation/budget/max_calls_per_key_per_day",
        "/claude/escalation/enabled",
        *(
            f"{_GRANT}/{key}"
            for key in (
                "authorizing_decision",
                "granted_roles",
                "job_manifest_path",
                "job_manifest_sha256",
                "rewrite_max_calls_per_job",
                "rewrite_max_output_tokens",
            )
        ),
        "/claude/escalation/roles/merged_vlm/enabled",
        "/claude/evidence_directory",
        "/claude/ledger/max_successful_calls",
        *(
            f"{_LIMITS}/{key}"
            for key in (
                "merged_vlm",
                "prompt_enhancement_primary",
                "reference_verify_primary",
                "role_ceilings_partition",
                "sam_concept",
            )
        ),
        "/claude/ledger/path",
        *(
            f"{_PREDECESSOR}/{key}"
            for key in (
                "budget_sha256",
                "combined_ceiling",
                "ledger_path",
                "spent_at_close",
                "window",
            )
        ),
        "/claude/ledger/reader_window",
        "/claude/ledger/role_limits/planner",
        *(
            f"{_INFERENCE}/{key}"
            for key in ("effort", "thinking_budget_tokens", "thinking_display", "thinking_mode")
        ),
        # Decision 760: the required switch pair is in the 8 GB base and r6e, not in r6d.
        "/generation_pipeline/enhancement/reference_text_check",
        "/generation_pipeline/enhancement/reference_text_min_span_bytes",
        "/generation_pipeline/retrieval/reference_verification/max_calls_per_job",
        "/generation_pipeline/retrieval/reference_verification/provider_id",
        "/profile",
        "/verification/attesting_providers",
        "/vlm/enhancement/max_output_tokens",
        "/vlm/enhancement/provider_id",
    }
)
# What the new overlay changes over the tracked 8 GB base with the old overlay. Beside the
# r6d keys it sets three values r6d already had (so they are no diff there): the per-job
# escalation cap 10 and the transfer-reader judge route; ``/profile`` and the role row come
# from the r6e file and the base, not from the overlay.
OVERLAY_ONLY = frozenset(
    {
        "/claude/escalation/budget/max_calls_per_job",
        # The window share's admission choice; this overlay keeps unlisted prompts refused.
        "/claude/escalation/named_primary_roles/unregistered_prompts",
        # Decisions 315, 755 C2: the overlay declares the required, unused route-A ceiling.
        "/claude/ledger/named_escalation_role_limits/concept_select_primary",
        "/knowledge/index/transfer_reader/mode",
        "/knowledge/index/transfer_reader/provider_id",
        "/vlm/enhancement/rewrite_max_output_tokens",
        "/vlm_role_backends/prompt_enhancement",
        "/vlm_role_backends/reference_verifier",
    }
)
NOT_FROM_THE_OVERLAY = frozenset(
    {
        "/profile",
        "/claude/escalation/roles/merged_vlm/enabled",
        "/generation_pipeline/enhancement/reference_text_check",
        "/generation_pipeline/enhancement/reference_text_min_span_bytes",
    }
    | {key for key in R6E_APPROVED_DIFF if key.startswith(_INFERENCE)}
)


def _leaves(node: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(node, dict):
        found: dict[str, Any] = {}
        for key, value in node.items():
            found.update(_leaves(value, f"{prefix}/{key}"))
        return found
    return {prefix: node}


def _diff(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    old, new = _leaves(before), _leaves(after)
    absent = object()
    return {key for key in old.keys() | new.keys() if old.get(key, absent) != new.get(key, absent)}


def _yaml(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_r6e_approval_diff_exact_keys() -> None:
    # Both files are ignored local profiles: present in the project root after integration.
    if not (ROOT / R6D).is_file() or not (ROOT / R6E).is_file():
        pytest.skip("the r6d and r6e local profiles are not in this checkout")
    assert _diff(_yaml(R6D), _yaml(R6E)) == R6E_APPROVED_DIFF


def test_new_overlay_changes_exactly_the_approved_keys() -> None:
    document = _yaml("configs/evaluation/r3-gen-8gb.example.yaml")
    for name in ("demo-8gb-generation-flow.yaml", "c11-haiku-laptop-gen.example.yaml"):
        merge_overlay(document, copy.deepcopy(_yaml(f"configs/overlays/{name}")))
    after = copy.deepcopy(document)
    merge_overlay(after, _yaml("configs/overlays/c11-haiku-laptop-2-gen.example.yaml"))
    for role in ("prompt_enhancement", "reference_verifier"):
        assert after["vlm_role_backends"][role] == "claude_haiku"
    same_intent = {
        "/vlm/enhancement/same_intent/enabled",
        "/vlm/enhancement/same_intent/max_output_tokens",
        # genskip: the record bounds are required while the check is enabled.
        "/vlm/enhancement/same_intent/max_reason_characters",
        "/vlm/enhancement/same_intent/max_rejected_candidate_characters",
    }
    assert _diff(document, after) == (
        (R6E_APPROVED_DIFF - NOT_FROM_THE_OVERLAY) | OVERLAY_ONLY | same_intent
    )


# Artifact-bound sha256 of the r6d evidence profiles, measured before decision 755's build
# (task file part 1) and again in part 8; the r6d window ledger itself is pinned by its stored
# budget hash in the new overlay's predecessor block.
R6D_PINS = {
    R6D: "4188343960fd038d7cf89f4e30a85c88ab0428b9fbc7c4c6a1c5beffb246524f",
    R6D_PREFLIGHT: "42371e1da2bf304e7a0bf4d2c3e9e471043a96531c50499cfc7d511b76df02b7",
}


@pytest.mark.parametrize("relative", sorted(R6D_PINS))
def test_r6d_evidence_profiles_byte_identical(relative: str) -> None:
    path = ROOT / relative
    if not path.is_file():
        pytest.skip("the r6d local profiles are not in this checkout")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == R6D_PINS[relative]


def test_local_rewrite_images_over_the_byte_budget_refused_unsent(tmp_path: Path) -> None:
    references = (attachment(1), attachment(2))
    budget = len(references[0].data) - 1
    client, transport = _local_client(
        tmp_path, max_image_bytes=budget, max_total_image_bytes=budget
    )
    with pytest.raises(QwenClientError) as caught:
        asyncio.run(_send(client, references, 1024))
    assert caught.value.code in {"image_budget_exceeded", "image_transfer_total_unfittable"}
    assert transport.calls == []
