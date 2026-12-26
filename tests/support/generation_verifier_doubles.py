"""Shared Claude generation-verification doubles (the decision 236/248 escalation is retired).

Decision 1011 removed the generation verification fallback: every candidate is verified by the one
backend the generation verifier role binds, and no second model re-judges it. Its tests are gone
with it; this module keeps only the labelled doubles other tests import (a Claude verifier
settings object, a scripted Claude reply, a verification request and an automatic reference).
CPU only; nothing here is live evidence. The PM renames or removes it with git mv.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from image_correction.auto_reference_access import AutomaticReferenceImage, AutoReferenceBlob
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.config import (
    GenerationAcceptanceSettings,
)
from image_correction.editor_contracts import (
    ImageRole,
)
from image_correction.generation_acceptance import (
    GenerationCandidate,
    GenerationReferenceItem,
    build_generation_verification_request,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.visual_verifier import (
    GenerationVerificationProvenance,
    GenerationVerificationRequest,
    VisualVerifierSettings,
    generation_row_label,
)
from tests.config_factories import generation_acceptance_payload
from tests.unit.claude_fixtures import (
    message,
)
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    image_payload,
    tags_ledger,
)

PROMPT, LEDGER = tags_ledger()


CLAUDE_MODEL = "claude-haiku-5-5"
SATISFIED = "yes - clearly shown"
NEGATIVE_SATISFIED = "yes - forbidden item absent"
NEGATIVE_VIOLATED = "no - forbidden item present"
# A candidate whose requirements stay unverified is routed to review, never to a pass.
UNVERIFIED = FinalResultStatus.NEEDS_REVIEW


# --- doubles and builders ------------------------------------------------------------------


def claude_settings() -> VisualVerifierSettings:
    return VisualVerifierSettings(
        independence_scope="trust_all",
        verifier_provider_id="claude",
        verifier_model_id=CLAUDE_MODEL,
        verifier_runtime_revision=CLAUDE_RUNTIME_REVISION,
        protocol="observation_first_v1",
        timeout_seconds=60.0,
        max_response_bytes=1048576,
        max_prompt_bytes=294912,
        max_images=66,
    )


def claude_reply(
    request: GenerationVerificationRequest,
    answers: Mapping[str, str] | None = None,
    *,
    counts: Mapping[str, Mapping[str, Any]] | None = None,
    damage: str = "no other damage",
) -> Any:
    """The Claude Messages reply of an honest verifier for exactly ``request``."""

    keys = {f"r{index}" for index in range(len(request.requirements))}
    count_keys = {
        f"r{index}" for index, item in enumerate(request.requirements) if item.kind.value == "count"
    }
    if set(answers or {}) - keys or set(counts or {}) - count_keys:
        raise ValueError("scripted reply keys must name declared wire requirements")
    reply: dict[str, Any] = {}
    for index, item in enumerate(request.requirements):
        key = f"r{index}"
        default = NEGATIVE_SATISFIED if item.kind.value == "negative" else SATISFIED
        reply[key] = {
            "requirement": generation_row_label(item),
            "evidence": f"The image shows {key}.",
            "answer": (answers or {}).get(key, default),
        }
        if item.kind.value == "count":
            if counts is None or key not in counts:
                raise ValueError("COUNT reply requires an explicit model count response")
            reply[key].pop("answer")
            reply[key].update(counts[key])
    reply["other"] = {"evidence": "Nothing else is visibly wrong.", "answer": damage}
    return message(json.dumps(reply, ensure_ascii=False))


def request_for(
    candidate: GenerationCandidate,
    *,
    ledger: Any = LEDGER,
    prompt: str = PROMPT,
    references: Sequence[GenerationReferenceItem] = (),
    allow_cloud: bool = True,
    job_id: str = JOB_ID,
) -> GenerationVerificationRequest:
    return build_generation_verification_request(
        job_id=job_id,
        candidate=candidate,
        ledger=ledger,
        original_prompt=prompt,
        references=references,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        allow_cloud=allow_cloud,
    )


def acceptance_settings(**overrides: object) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**overrides))


# --- 248.1: every candidate local first, Claude only for the top-ranked one that needs it --


# --- 248.3 and 2.1-2.3: the stricter verdict wins, Claude never upgrades a local failure ---


# --- 248.4: no cloud release for automatic references -------------------------------------


def automatic_reference() -> GenerationReferenceItem:
    base = image_payload("ref-auto", ImageRole.REFERENCE, "#445566")
    carrier = AutomaticReferenceImage(
        descriptor=base.descriptor,
        blob=AutoReferenceBlob(
            job_id=JOB_ID,
            bundle_id="bundle-1",
            artifact_id="artifact-1",
            sha256=base.descriptor.sha256,
            media_type="image/png",
            width=base.descriptor.size.width,
            height=base.descriptor.size.height,
            byte_count=base.descriptor.byte_count,
            authorization_id="auth-1",
            route="local",
        ),
    )
    return GenerationReferenceItem(
        keyword_id="auto-1",
        description="a horse",
        image=carrier,
        requirement_ids=(LEDGER.requirements[0].id,),
    )


# --- 248.5 and 245: one shared cap and day share, atomic under concurrency ----------------


# --- triggers: per request after the local failure, or the failure-rate window ------------


# --- failure paths: a failed escalation never becomes a pass ------------------------------


# --- identity, binding and trust (1.1-1.4, 8.1-8.2) ---------------------------------------


# --- the label contract is an allowlist ---------------------------------------------------


_MATERIAL: list[GenerationVerificationProvenance] = []


# --- display, composition and configuration -----------------------------------------------
