"""Labelled doubles for the GEN-SELECT-ACCEPT tests (no network, model, GPU or credential).

The verifier transport, the identity judge and the DINO backend here are scripted test
doubles; nothing in this module is live inference. Images are tiny synthetic PNGs, ledgers
come from the real structured-tags ledger builder or the real planner-payload binder (with a
scripted planner reply), and reports are assembled by the real
``assemble_generation_verification_payload`` so they pass the same strict validation as a
served reply.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from PIL import Image

from image_correction.audit_plan import RequirementKind
from image_correction.config import RequirementPlannerSettings, load_runtime_settings
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.generation_acceptance import (
    GenerationCandidate,
    GenerationCountGate,
    GenerationReferenceItem,
    IdentityEvidence,
    IdentityItemVerdict,
    build_generation_verification_request,
    candidate_request_id,
    references_sha256,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.language_fields import CountReading
from image_correction.observation_verify import (
    assemble_generation_verification_payload,
    generation_revision,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import InlineImageAttachment
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from image_correction.verification_contracts import (
    VerificationEvidenceSource,
    VerificationPayload,
)
from image_correction.visual_verifier import (
    GenerationVerificationProvenance,
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierSettings,
    _count_readings,
    generation_prompt_sha256,
    generation_references_sha256,
    generation_requirements_sha256,
    generation_row_label,
    scoped_text,
)
from tests.support.count_wire import typed_count_fields
from tests.support.field_readings import fielded_ledger

_ROOT = Path(__file__).resolve().parents[2]
JOB_ID = "gen-job-1"
# Decision 537: a verdict passes only when the profile lists the report's provider. The
# profile these doubles stand for lists the local verifier and the Claude arm; the COUNT
# behaviour is the closed gate's (no route bound, so nothing attests a COUNT row).
LISTED_GATE = GenerationCountGate(
    "qualified_route", "none", attesting_providers=("local", "claude")
)
# No count tag: a structured-tags ledger never binds a COUNT item to an ENTITY, so its count
# is unverifiable (R3-COUNT-READING invariant I3) and the default job could never pass. Count
# behaviour runs on planner-bound ledgers (``COUNT_PROMPT``, ``count_ledger``).
PROMPT_TAGS = "entity:horse, attribute:brown mane, negative:spoon, attribute:black fur"
SATISFIED = "yes - clearly shown"
NEGATIVE_SATISFIED = "yes - forbidden item absent"
NEGATIVE_VIOLATED = "no - forbidden item present"
DIFFERENT = "no - shown but different"
MISSING = "no - missing"
UNCLEAR = "cannot tell - hidden or unclear"


def png_bytes(color: str, size: tuple[int, int] = (8, 6)) -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", size, color).save(output, format="PNG")
        return output.getvalue()


def image_payload(
    image_id: str, role: ImageRole, color: str, size: tuple[int, int] = (8, 6)
) -> ImagePayload:
    data = png_bytes(color, size)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


def tags_ledger(
    text: str = PROMPT_TAGS, *, model_items: Sequence[tuple[str, str]] | None = None
) -> tuple[str, RequirementLedger]:
    """Labelled planner reply; custom prompts must supply their model-declared items."""

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    if model_items is None:
        from tests.support.model_ledger_fixtures import annotated_model_ledger

        return text, annotated_model_ledger(envelope)
    entries = [
        {
            "segment": index,
            "kind": kind,
            "excerpt": quote,
            "atomic": True,
            **({"depends_on": []} if kind not in {"entity", "global"} else {}),
        }
        for index, (kind, quote) in enumerate(model_items)
    ]
    ledger = ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "3",
                "coverage_complete": True,
                "requirements": entries,
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner_double",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    return text, ledger


# A natural-language count job: the COUNT span holds the ENTITY span, so the planner ledger
# binds them by span (``depends_on``) and the count is comparable.
COUNT_PROMPT = "Two horses with black fur."
COUNT_ITEMS = (
    ("entity", "horses"),
    ("count", "Two horses"),
    ("attribute", "horses with black fur"),
)


@functools.cache
def _planner() -> RequirementPlannerSettings:
    planner = load_runtime_settings("configs/dev.yaml", _ROOT).settings.requirement_planner
    assert planner is not None
    return planner


def count_ledger(
    text: str = COUNT_PROMPT,
    items: Sequence[tuple[str, str]] = COUNT_ITEMS,
    *,
    readings: Mapping[int, CountReading] | None,
    tags: tuple[str, ...],
) -> tuple[str, RequirementLedger]:
    """The raw original prompt and its trusted planner ledger (labelled double: the planner
    reply is scripted as ``items``, each ``(kind, excerpt)``; binding and coverage are the real
    ledger code with the dev profile's planner limits).

    ``readings`` names model-declared count positions; ``None`` deliberately leaves the
    ledger unfielded. No count or noun is inferred from ``text`` or an answer.
    """

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = planner_segments(envelope)
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "requirements": [
                {
                    "segment": next(item.index for item in segments if excerpt in item.text),
                    "kind": kind,
                    "excerpt": excerpt,
                    "atomic": True,
                    **({"depends_on": [0]} if kind not in {"entity", "global"} else {}),
                }
                for kind, excerpt in items
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        order_verdicts=None,
    )
    assert is_trusted_generation_ledger(ledger)
    if readings is None:
        return text, ledger
    bound_readings = {}
    for position, reading in readings.items():
        if type(position) is not int or not 0 <= position < len(items):
            raise ValueError("model reading position must name a declared item")
        kind, quote = items[position]
        matches = [
            item for item in ledger.requirements if item.kind.value == kind and item.text == quote
        ]
        if len(matches) != 1:
            raise ValueError("model reading position must bind one declared requirement")
        bound_readings[matches[0].id] = reading
    return text, fielded_ledger(
        ledger,
        tags=tags,
        readings=bound_readings,
        max_quote_characters=_planner().language_fields.max_quote_characters,
    )


INDEX_SEED: Any = object()


def generation_candidate(
    index: int = 0,
    color: str = "red",
    *,
    seed: int | None = INDEX_SEED,
    size: tuple[int, int] = (8, 6),
) -> GenerationCandidate:
    """A candidate whose seed is its index unless ``seed`` (possibly ``None``) is given."""

    image = image_payload(f"cand-{index}", ImageRole.CANDIDATE, color, size)
    return GenerationCandidate(
        index=index,
        seed=index if seed is INDEX_SEED else seed,
        image=image,
        expected_sha256=image.descriptor.sha256,
    )


def reference_item(
    keyword_id: str,
    color: str,
    requirement_ids: Sequence[str],
    description: str = "a horse",
    size: tuple[int, int] = (8, 6),
) -> GenerationReferenceItem:
    return GenerationReferenceItem(
        keyword_id=keyword_id,
        description=description,
        image=image_payload(f"ref-{keyword_id}", ImageRole.REFERENCE, color, size),
        requirement_ids=tuple(requirement_ids),
    )


def verifier_settings(**overrides: Any) -> VisualVerifierSettings:
    values: dict[str, Any] = {
        "independence_scope": "trust_all",
        "verifier_provider_id": "local",
        "verifier_model_id": "qwen-model",
        "protocol": "observation_first_v1",
        "timeout_seconds": 30.0,
    }
    values.update(overrides)
    values.setdefault("max_response_bytes", 1048576)
    values.setdefault("max_prompt_bytes", 294912)
    values.setdefault("max_images", 66)
    return VisualVerifierSettings(**values)


def observation_reply(
    call: VisualVerifierCall,
    answers: Mapping[str, str] | None = None,
    *,
    counts: Mapping[str, Mapping[str, Any]] | None = None,
    damage: str = "no other damage",
) -> str:
    """A reply that restates every requested item with a scripted answer.

    ``answers`` maps a wire requirement-key (``r0``) to the answer; the
    default is the satisfying answer of the item's kind.
    """

    schema = call.response_schema
    keys = set(schema["properties"]) - {"other"}
    count_keys = {key for key in keys if "counted" in schema["properties"][key]["properties"]}
    if set(answers or {}) - keys or set(counts or {}) - count_keys:
        raise ValueError("scripted replies require declared wire keys")
    reply: dict[str, Any] = {}
    for key, prop in schema["properties"].items():
        if key == "other":
            reply[key] = {"evidence": "Nothing else is visibly wrong.", "answer": damage}
            continue
        label = prop["properties"]["requirement"]["const"]
        if "counted" in prop["properties"]:
            # A blind count row (decision 940) has no answer: the application decides.
            if counts is None or key not in counts:
                raise ValueError("COUNT reply requires an explicit model count response")
            reply[key] = {
                "requirement": label,
                "evidence": f"The image shows it ({key}).",
                **typed_count_fields(counts[key]),
            }
            continue
        options = prop["properties"]["answer"]["enum"]
        negative = "yes - forbidden item absent" in options
        default = NEGATIVE_SATISFIED if negative else SATISFIED
        chosen = (answers or {}).get(key, default)
        reply[key] = {
            "requirement": label,
            "evidence": f"The image shows it ({key}).",
            "answer": chosen,
        }
    return json.dumps(reply, ensure_ascii=False)


class ScriptedTransport:
    """A labelled verifier transport double: scripted answers, recorded calls."""

    def __init__(
        self,
        answers: Mapping[str, str] | None = None,
        *,
        counts: Mapping[str, Mapping[str, Any]] | None = None,
        damage: str = "no other damage",
        raw: object | None = None,
        per_call: Callable[[VisualVerifierCall], str] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.answers = answers
        self.counts = counts
        self.damage = damage
        self.raw = raw
        self.per_call = per_call
        self.error = error
        self.calls: list[VisualVerifierCall] = []

    async def __call__(self, call: VisualVerifierCall) -> object:
        self.calls.append(call)
        if self.error is not None:
            raise self.error
        if self.per_call is not None:
            return self.per_call(call)
        if self.raw is not None:
            return self.raw
        return observation_reply(call, self.answers, counts=self.counts, damage=self.damage)


def real_verifier(transport: ScriptedTransport, **overrides: Any) -> VisualVerifier:
    return VisualVerifier(".", verifier_settings(**overrides), transport)


def make_report(
    ledger: RequirementLedger,
    candidate: GenerationCandidate,
    *,
    original_prompt: str,
    counts: Mapping[str, Mapping[str, Any]] | None = None,
    statuses: Mapping[str, str] | None = None,
    damage: str = "no other damage",
    job_id: str = JOB_ID,
    independence_scope: str = "trust_all",
    planner_model: str = "qwen-planner",
    verifier_model: str = "qwen-model",
    references: Sequence[GenerationReferenceItem] = (),
) -> GenerationVerificationReport:
    """Assemble a report through the real strict path; ``statuses`` maps ``rN`` to an answer."""

    request = build_generation_verification_request(
        job_id=job_id,
        candidate=candidate,
        ledger=ledger,
        original_prompt=original_prompt,
        references=references,
        planner_provider_id="qwen",
        planner_model_id=planner_model,
    )
    return report_for_request(
        request,
        statuses=statuses,
        counts=counts,
        damage=damage,
        independence_scope=independence_scope,
        planner_model=planner_model,
        verifier_model=verifier_model,
    )


def report_for_request(
    request: GenerationVerificationRequest,
    *,
    counts: Mapping[str, Mapping[str, Any]] | None = None,
    statuses: Mapping[str, str] | None = None,
    damage: str = "no other damage",
    independence_scope: str = "trust_all",
    planner_model: str = "qwen-planner",
    verifier_model: str = "qwen-model",
) -> GenerationVerificationReport:
    """The report an honest verifier returns for exactly ``request`` (whatever it contains).

    The provenance digests are computed from the request's own rows and prompt, the way
    ``verify_generation_live`` does; a test builds a request with other rows or another
    prompt to produce a report that judged something else.
    """

    reply: dict[str, Any] = {}
    keys = {f"r{index}" for index in range(len(request.requirements))}
    count_keys = {
        f"r{index}"
        for index, item in enumerate(request.requirements)
        if item.kind is RequirementKind.COUNT
    }
    if set(statuses or {}) - keys or set(counts or {}) - count_keys:
        raise ValueError("scripted reports require declared wire keys")
    for index, item in enumerate(request.requirements):
        key = f"r{index}"
        negative = item.kind.value == "negative"
        default = NEGATIVE_SATISFIED if negative else SATISFIED
        if item.kind is RequirementKind.COUNT:
            if counts is None or key not in counts:
                raise ValueError("COUNT report requires an explicit model count response")
            # Decision 940: a blind count row shows its counted thing and carries no answer.
            reply[key] = {
                "requirement": generation_row_label(item),
                "evidence": f"The image shows {key}.",
                **typed_count_fields(counts[key]),
            }
            continue
        reply[key] = {
            "requirement": item.text,
            "evidence": f"The image shows {key}.",
            "answer": (statuses or {}).get(key, default),
        }
    reply["other"] = {"evidence": "Nothing else is visibly wrong.", "answer": damage}
    rows = tuple(
        (
            item.requirement_id,
            generation_row_label(item),
            item.mandatory,
            item.applicable,
            item.kind,
        )
        for item in request.requirements
    )
    assembled = assemble_generation_verification_payload(
        reply,
        requirements=rows,
        count_texts={
            item.requirement_id: item.count_text
            for item in request.requirements
            if item.kind is RequirementKind.COUNT and item.count_text is not None
        },
        count_entities={
            item.requirement_id: item.count_entities
            for item in request.requirements
            if item.count_entities
        },
        # As the live verifier passes them: the checked readings the request rows carry.
        count_readings=_count_readings(request.requirements),
    )
    payload = VerificationPayload.validate_payload(assembled, context=request.validation_context())
    return GenerationVerificationReport(
        payload=payload,
        provenance=GenerationVerificationProvenance(
            independence_scope=independence_scope,  # type: ignore[arg-type]
            relation=_relation(planner_model, verifier_model),
            request_id=request.request_id,
            verifier_provider_id="local",
            verifier_model_id=verifier_model,
            planner_provider_id="qwen",
            planner_model_id=planner_model,
            evidence_source=VerificationEvidenceSource.LIVE_SERVICE,
            prompt_revision=generation_revision(
                tuple((text, applicable, kind) for _, text, _, applicable, kind in rows),
                scoped=any(item.count_scope is not None for item in request.requirements),
            ),
            prompt_sha256="a" * 64,
            ledger_sha256=request.ledger_sha256,
            requirements_sha256=generation_requirements_sha256(
                (item.requirement_id, item.kind.value, scoped_text(item.text, item.count_scope))
                for item in request.requirements
            ),
            original_prompt_sha256=generation_prompt_sha256(request.original_prompt),
            references_sha256=generation_references_sha256(
                (
                    item.reference_id,
                    item.image.descriptor.sha256,
                    item.role_description,
                    item.requirement_ids,
                )
                for item in request.references
            ),
            candidate_sha256=request.candidate.descriptor.sha256,
        ),
    )


def _relation(planner_model: str, verifier_model: str) -> Any:
    return "same_model" if planner_model == verifier_model else "same_provider_different_model"


def identity_evidence(
    candidate: GenerationCandidate,
    references: Sequence[GenerationReferenceItem],
    verdicts: Mapping[str, tuple[str, str]] | None = None,
    *,
    job_id: str = JOB_ID,
) -> IdentityEvidence:
    """Identity entries of ``candidate`` in reference order; default ``match``/``consistent``."""

    values = verdicts or {}
    return IdentityEvidence(
        items=tuple(
            IdentityItemVerdict(
                keyword_id=item.keyword_id,
                verdict=values.get(
                    item.keyword_id,
                    ("match", "consistent"),
                )[0],  # type: ignore[arg-type]
                consistency=values.get(
                    item.keyword_id,
                    ("match", "consistent"),
                )[1],  # type: ignore[arg-type]
                reference_sha256=item.image.descriptor.sha256,
            )
            for item in references
        ),
        template_sha256="b" * 64,
        response_sha256s=(),
        calls=1,
        candidate_sha256=hashlib.sha256(candidate.image.data).hexdigest(),
        owner_run_id=candidate_request_id(job_id, candidate.index),
        references_sha256=references_sha256(references),
    )


class ScriptedJudge:
    """A labelled identity-judge double (sync ``JudgeCallable``): scripted verdicts."""

    def __init__(
        self,
        verdicts: Mapping[str, tuple[str, str]] | None = None,
        *,
        content: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.verdicts = verdicts or {}
        self.content = content
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
    ) -> tuple[str, str]:
        self.calls.append(
            {"images": tuple(images), "owner_run_id": owner_run_id, "user_text": user_text}
        )
        if self.error is not None:
            raise self.error
        if self.content is not None:
            content = self.content
        else:
            ids = response_schema["properties"]["verdicts"]["items"]["properties"]["keyword_id"][
                "enum"
            ]
            content = json.dumps(
                {
                    "verdicts": [
                        {
                            "keyword_id": keyword_id,
                            "reference_consistency": self.verdicts.get(
                                keyword_id, ("match", "consistent")
                            )[1],
                            "verdict": self.verdicts.get(keyword_id, ("match", "consistent"))[0],
                        }
                        for keyword_id in ids
                    ]
                }
            )
        return content, hashlib.sha256(content.encode("utf-8")).hexdigest()
