"""Every plan-less dispatch kind on every prompt form, for the editor text tests (decision 1064).

``golden_digests`` compiles the whole matrix and hashes it once per dispatch kind and once per
prompt form, so a changed case is named by the two digests that moved. The checklist digests in
``tests/fixtures/unplanned_checklist_golden.json`` were captured with the code of commit fbce9545,
before the direct form reached the plan-less path. The images are fixed bytes, so no digest depends
on an image library. The builder and the compilers are the production ones.
"""

from __future__ import annotations

import base64
import enum
import hashlib
import json
from collections.abc import Callable
from typing import Any

from image_correction import planning_dispatch as pd
from image_correction.editor_contracts import EditRequest, MaskTransport, ReferenceSupport
from image_correction.openai_images_editor import compile_images_edit_instruction
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from tests.unit.test_support_assembly import _capabilities

SHA = "a" * 64
SENTENCE = "Đổi màu áo sang đỏ, do not touch exactly two buttons"
# 4 x 4 PNG files: an RGB source, two RGB references, an L mask (white = editable) and full white.
SOURCE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAE0lEQVR4nGPUCKhggAEmOAsvBwAvlAD4BXOeoAAA"
    "AABJRU5ErkJggg=="
)
REFERENCES = (
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAE0lEQVR4nGM8ISLHAANMcBZeDgAyggECPWkiRwAA"
        "AABJRU5ErkJggg=="
    ),
    base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAE0lEQVR4nGMUkTvBAANMcBZeDgAxJAECfCQF0gAA"
        "AABJRU5ErkJggg=="
    ),
)
MASK = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAAAAACMmsGiAAAAEklEQVR4nGP4/5+BgYmBAZkAACUrAgXBehWXAAAA"
    "AElFTkSuQmCC"
)
FULL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAAAAACMmsGiAAAAEUlEQVR4nGP8z8DAwMSAQgAAE1EBB4BOjR4AAAAA"
    "SUVORK5CYII="
)

# One plan-less dispatch per configuration key and scope: the arguments of ``unplanned_descriptor``.
DISPATCHES: dict[str, dict[str, Any]] = {
    "user_mask": {"trigger": "planner_execution_failed", "user_mask": True},
    "global_edit": {"trigger": "planner_execution_failed", "global_grant": True},
    "open_questions_without_edits": {"trigger": pd.PLAN_OPEN_QUESTIONS_REASON, "user_mask": True},
    "after_unobserved_target": {"trigger": "observation_unresolved", "user_mask": True},
    "carry_unsent_inputs": {
        "trigger": "audit_execution_failed",
        "user_mask": True,
        "unsent_inputs": ("enhanced_prompt", "user_selections"),
    },
    "unplanned_from_generation": {
        "trigger": "placement_not_permitted",
        "leg_scope": "global_edit",
        "references": True,
    },
    "implied_whole_image_scope": {
        "trigger": "observation_unresolved",
        "leg_scope": "implied",
        "references": True,
    },
    "after_unplanned_violation": {
        "trigger": "verifier_violation_unplanned",
        "leg_scope": "implied",
    },
    "after_unusable_planner_reply": {
        "trigger": "prior_ledger_untrusted",
        "leg_scope": "implied",
        "references": True,
        "planner_stop": pd.PLANNER_STOP_UNUSABLE_REPLY,
    },
}
# Prompt form, reference tag style and the mask transport of the route that uses it.
FORMS: dict[str, tuple[str, str | None, MaskTransport]] = {
    "flux": ("flux_reference_compact_v2", None, MaskTransport.NONE),
    "flux-native-mask": ("flux_reference_compact_v2", None, MaskTransport.NATIVE_MASK),
    "qwen-angle": ("qwen_image_indexed_v1", "qwen_angle", MaskTransport.NONE),
    "qwen-picture": ("qwen_image_indexed_v1", "picture_n", MaskTransport.NATIVE_MASK),
    "flux-compact": ("flux_correction_compact_v1", None, MaskTransport.NATIVE_MASK),
    "sdxl": ("sdxl_clip_v1", None, MaskTransport.NATIVE_MASK),
    "v06": ("edit_instruction_v06", None, MaskTransport.NATIVE_MASK),
    "gemini": ("gemini", None, MaskTransport.VISUAL_HINT),
}


def descriptor_for(dispatch: str, sentence: str = SENTENCE) -> pd.UnplannedEditDispatch:
    values = dict(DISPATCHES[dispatch])
    rows = tuple(
        pd.UnplannedReference(sha256=hashlib.sha256(data).hexdigest(), subject=subject)
        for data, subject in zip(REFERENCES, ("red coat", "blue hat"), strict=True)
    )
    return pd.unplanned_descriptor(
        **{
            "request_sha256": SHA,
            "source": SOURCE,
            "instruction": sentence,
            "global_grant": False,
            "policy_sha256": SHA,
            "route_id": "route-1",
            "capability_id": "capability-1",
            **values,
            "user_mask": MASK if values.get("user_mask") else None,
            "references": rows if values.get("references") else (),
        }
    )


def build(
    descriptor: pd.UnplannedEditDispatch,
    transport: MaskTransport,
    *,
    allow_changes: bool = False,
    **extra: Any,
) -> EditRequest:
    """The production request of one dispatch; ``extra`` goes to the builder unchanged."""

    return pd.build_unplanned_edit_request(
        descriptor,
        source_image_id="source-1",
        source=SOURCE,
        support_mask_png=FULL if descriptor.user_mask_sha256 is None else MASK,
        allow_pose_change=allow_changes,
        allow_layout_change=allow_changes,
        capabilities=_capabilities(transport, ReferenceSupport.MULTIPLE),
        max_image_pixels=16,
        reference_images=REFERENCES if descriptor.references else (),
        max_reference_pixels=16,
        **extra,
    )


def compiled(request: EditRequest, form: str) -> Any:
    projection, style, _transport = FORMS[form]
    if projection == "gemini":
        return compile_gemini_instruction(request)
    return compile_images_edit_instruction(
        request, projection=projection, reference_tag_style=style
    )


def request_sha256(request: EditRequest) -> str:
    def plain(value: Any) -> Any:
        if isinstance(value, bytes):
            return hashlib.sha256(value).hexdigest()
        if isinstance(value, enum.Enum):
            return value.value
        return sorted(value)

    document = json.dumps(request.model_dump(), sort_keys=True, default=plain)
    return hashlib.sha256(document.encode("ascii")).hexdigest()


def golden_rows(make: Callable[..., EditRequest]) -> dict[str, list[str]]:
    """Request, text and template hash of each case, or the name of its refusal."""

    rows: dict[str, list[str]] = {}
    for dispatch in DISPATCHES:
        for form, (_projection, _style, transport) in FORMS.items():
            for allowed in (False, True):
                row: list[str] = []
                try:
                    request = make(descriptor_for(dispatch), transport, allow_changes=allowed)
                    row.append(request_sha256(request))
                    text = compiled(request, form)
                    row += [text.prompt_id, text.sha256, text.template_sha256]
                except ValueError as error:
                    row.append(f"{type(error).__name__}: {error}")
                rows[f"{dispatch}/{form}/{'free' if allowed else 'keep'}"] = row
    return rows


def golden_digests(make: Callable[..., EditRequest]) -> dict[str, dict[str, str]]:
    rows = golden_rows(make)

    def digest(position: int, name: str) -> str:
        chosen = {key: row for key, row in rows.items() if key.split("/")[position] == name}
        return hashlib.sha256(json.dumps(chosen, sort_keys=True).encode("ascii")).hexdigest()

    return {
        "dispatch": {name: digest(0, name) for name in DISPATCHES},
        "form": {name: digest(1, name) for name in FORMS},
    }
