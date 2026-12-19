"""Labelled doubles for generation keyword admission under ``language_fields.mode: required``.

T-LANG-MODEL-FIRST G5 (decisions 576, 577): a trusted generation ledger earns keywords only when
its checked language record shows the ENTITY's segment affirmative, one listed planner identity
produced it, and a second reader affirms the keyword. The committed profiles keep ``off``, so a
test of the keyword path builds a ``required`` planner profile that lists ``PLANNER_IDENTITY`` and
a ledger that carries the structure record of a hand-written planner reply. Nothing here is live
evidence: the reply and the judge are doubles that never speak for a model.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.config import LanguageFieldAuthorityIdentity, RequirementPlannerSettings
from image_correction.generation_reference_verification import VerifierReply
from image_correction.language_fields import attach_language_record
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    LanguageFieldsRecord,
    LanguageItemRecord,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerRequirementItem,
    RequirementLedger,
    RequirementPlannerPayload,
)

PLANNER_IDENTITY = ("local", "planner-double-model")
FIELDS_QUOTE_LIMIT = 64
# Test-only ``vlm`` negation-judge stand-in (same shape as the judgement tests' ``VLM``).
EDIT_JUDGE_STAND_IN = {"mode": "vlm", "timeout_seconds": 30}
# The load refusal for any listed authority beside edit ``auto`` + ``ledger`` (decision 706).
EDIT_LEDGER_AUTHORITY_CAUSE = (
    "negation_judgement.mode ledger admits a keyword on the planner's checked item alone"
)


def required_planner(settings: RequirementPlannerSettings) -> RequirementPlannerSettings:
    """``settings`` with ``language_fields.mode: required`` listing ``PLANNER_IDENTITY``."""

    fields = settings.language_fields.model_copy(
        update={
            "mode": "required",
            "max_quote_characters": FIELDS_QUOTE_LIMIT,
            "authority": (
                LanguageFieldAuthorityIdentity(
                    provider_id=PLANNER_IDENTITY[0],
                    model=PLANNER_IDENTITY[1],
                    report_path="runs/double.json",
                    report_sha256="0" * 64,
                ),
            ),
        }
    )
    return settings.model_copy(update={"language_fields": fields})


def with_test_authority(data: dict[str, Any]) -> dict[str, Any]:
    """A profile dict whose ``language_fields`` lists the test-only LMF-1 authority stand-in.

    Labelled test double (C11 e1, edit-path Q5): an ``auto`` references fixture that can never
    admit is refused at load, so a fixture testing something else lists ``PLANNER_IDENTITY``. The
    report path and digest are placeholders; no planner composition verifies them here.
    """

    fields = data["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    # Test-only C11 e3 keys (required under mode required): no split call.
    fields.setdefault("mixed_span_repair_max_calls", 0)
    fields.setdefault("mixed_span_repair_timeout_seconds", 30.0)
    fields.setdefault("mixed_span_repair_max_split_items", 64)
    # C11 fix D and the producer check: the stand-in lists the actual intent-ledger writer,
    # including the merged backend where active. Older fixture shapes use the local planner
    # descriptor as before. No composition verifies the stand-in report.
    merged = data.get("merged_vlm") or {}
    role = "merged_vlm" if merged.get("mode") == "on" else "edit_planner"
    name = (data.get("vlm_role_backends") or {}).get(role)
    backend = (data.get("vlm_backends") or {}).get(name) if isinstance(name, str) else None
    if isinstance(backend, Mapping):
        identity = (backend["provider"], backend["model_id"])
    else:
        identity = configured_local_planner(data) or PLANNER_IDENTITY
    identities = [identity]
    # Decisions 697, 706 (PM ruling 2): an edit composition with ``auto`` references and the
    # ``ledger`` negation judgement may list NO authority, so the stand-in lists none there and
    # the load refuses with the named cause; a test that needs an admitting edit path calls
    # ``with_edit_judge`` first (the ``vlm`` judge decides the clause itself).
    if edit_ledger_composition(data):
        identities = []
    fields["authority"] = [
        {
            "provider_id": provider,
            "model": model,
            "report_path": "runs/double.json",
            "report_sha256": "0" * 64,
        }
        for provider, model in identities
    ]
    return data


def with_generation_admission(data: dict[str, Any]) -> dict[str, Any]:
    """``with_test_authority`` plus the ``judge`` second reader that admits a generation keyword.

    Labelled test double (C11 e1): ``generation_pipeline.retrieval.mode: auto`` is refused at load
    unless ``language_fields`` is ``required``, lists a configured planner identity and has a
    ``judge`` second reader. The split-call pair stays at 0 calls (the committed overlays' value);
    the reader's per-job cap is 2, the value ``configs/overlays/vast-generation.yaml`` names for
    the day a split call is enabled (a judge reader requires its own cap at load).
    """

    with_test_authority(data)
    reader = data["requirement_planner"]["language_fields"]["reviewed_second_reader"]
    reader.update(mode="judge", max_calls_per_job=2)
    return data


def edit_ledger_composition(data: Mapping[str, Any]) -> bool:
    """Whether a profile dict's edit references are ``auto`` with the ``ledger`` judgement."""

    correction = data.get("correction")
    references = correction.get("references") if isinstance(correction, Mapping) else None
    if not isinstance(references, Mapping) or references.get("mode") != "auto":
        return False
    judgement = references.get("negation_judgement")
    return isinstance(judgement, Mapping) and judgement.get("mode") == "ledger"


def with_edit_judge(data: dict[str, Any]) -> dict[str, Any]:
    """A profile dict whose edit references use the labelled ``vlm`` negation-judge stand-in.

    Labelled test double (decisions 697, 706): under ``ledger`` no authority may reach the edit
    path, so a fixture that needs an admitting edit path asks the configured VLM to judge each
    clause. ``EDIT_JUDGE_STAND_IN`` is the shape the judgement tests use; no call is made at load.
    Only ``auto`` references change (the load refuses ``vlm`` unless the mode is ``auto``); any
    other dict is returned as it is.
    """

    correction = data.get("correction")
    references = correction.get("references") if isinstance(correction, dict) else None
    if isinstance(references, dict) and references.get("mode") == "auto":
        references["negation_judgement"] = dict(EDIT_JUDGE_STAND_IN)
    return data


def with_renderer_reuse_stand_in(data: dict[str, Any]) -> dict[str, Any]:
    """LABELLED TEST-ONLY BYPASS of edit C11, for coverage of other values only (PM ruling R1).

    Under decisions 697, 700 and 706 an edit flow with ``auto`` references has NO admitting
    composition: ``ledger`` with an authority is refused (706), ``ledger`` without one can never
    admit (e1), and ``vlm`` is refused beside ``merged_vlm.mode on``. A test whose subject is the
    renderer's OTHER values (not negation) may load such a flow only through this stand-in, and
    so may a configuration test whose profile refuses ``vlm`` (merged or Gemini edit planner) or
    whose subject is the ``ledger`` mode's own call accounting (the R2 table names each one): the
    decision-683 frozen-bundle reuse ``allow`` and an empty authority list. It proves nothing
    about keyword admission; every edit-flow renderer test also asserts that the real composition
    is refused by name. No committed profile or example sets ``allow`` (checked: 0 matches under
    ``configs/``). ``data`` is a full profile dict or an overlay dict that carries the edit
    ``references`` block; it is changed in place and returned.
    """

    references = data["correction"]["references"]
    if references.get("mode") != "auto":
        raise ValueError("the renderer reuse stand-in applies to auto edit references only")
    references["frozen_reuse_unproven_negation"] = "allow"
    planner = data.setdefault("requirement_planner", {})
    planner.setdefault("language_fields", {})["authority"] = []
    return data


def configured_local_planner(data: Mapping[str, Any]) -> tuple[str, str] | None:
    """The ``("local", model_id)`` a profile dict's ``vlm.roles.planner`` names, else ``None``."""

    vlm = data.get("vlm")
    if not isinstance(vlm, Mapping):
        return None
    key = (vlm.get("roles") or {}).get("planner")
    provider = (vlm.get("providers") or {}).get(key) if isinstance(key, str) else None
    model = provider.get("model_id") if isinstance(provider, Mapping) else None
    return ("local", model) if isinstance(model, str) else None


def planner_attempt() -> PlannerAttemptEvidence:
    """The one attempt of the double: the identity that produced the reply."""

    return PlannerAttemptEvidence(
        provider_id=PLANNER_IDENTITY[0],
        model_id=PLANNER_IDENTITY[1],
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256="a" * 64,
    )


def with_fields(
    entries: Sequence[dict[str, Any]],
    *,
    negation_quotes: Mapping[int, str] | None = None,
) -> list[dict[str, Any]]:
    """Declare atomic fixture items from structured fields, without reading prose.

    Negative items require explicit quote evidence. Participant IDs are supplied explicitly;
    an empty list states none. No excerpt becomes a default negation quotation.
    """

    quotes = {} if negation_quotes is None else negation_quotes
    result: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        entry = {"atomic": True, **entry}
        if entry["kind"] == RequirementKind.ENTITY.value:
            entry = {"plain_noun_phrase": True, **entry}
        if entry["kind"] not in {"entity", "global"}:
            entry = {"depends_on": [], **entry}
        if "polarity" in entry:
            if entry["polarity"] == "negative" and "negation_quote" not in entry:
                if index not in quotes:
                    raise ValueError("negative fixture requires an explicit negation quote")
                entry = {**entry, "negation_quote": quotes[index]}
            result.append(entry)
        elif entry["kind"] == RequirementKind.NEGATIVE.value:
            if index not in quotes:
                raise ValueError("negative fixture requires an explicit negation quote")
            quote = quotes[index]
            result.append({**entry, "polarity": "negative", "negation_quote": quote})
        else:
            result.append({**entry, "polarity": "affirmative"})
    return result


def carry(
    ledger: RequirementLedger,
    payload: RequirementPlannerPayload,
    original: PromptEnvelope,
) -> RequirementLedger:
    """Attach the structure record of ``payload`` and the double's one attempt to ``ledger``."""

    carried = attach_language_record(
        ledger, payload, original, max_quote_characters=FIELDS_QUOTE_LIMIT
    )
    return carried.model_copy(update={"planner_attempts": (planner_attempt(),)})


def stated_ledger(
    ledger: RequirementLedger, *, negative_ids: Collection[str] = ()
) -> RequirementLedger:
    """``ledger`` plus a labelled planner record: every requirement has one checked item stating
    its polarity and a plain noun phrase, produced by the double's one listed attempt.

    A NEGATIVE requirement, or one whose ID is in ``negative_ids``, is stated negative, as a
    served planner would state the polarity of a denial typed as an ENTITY; every other item is
    affirmative. The correction path earns authority only from such an item (decisions 576,
    589); a ledger a caller typed by tags, keys or JSON does not. The statement is the double's,
    never a model's.
    """

    if isinstance(negative_ids, str | bytes) or any(
        not isinstance(value, str) for value in negative_ids
    ):
        raise ValueError("negative fixture IDs must be an explicit collection")
    declared = frozenset(negative_ids)
    if not declared <= {entry.id for entry in ledger.requirements}:
        raise ValueError("negative fixture ID is outside the ledger")
    items = tuple(
        LanguageItemRecord(
            item=index,
            segment=0,
            status="ok",
            polarity=(
                "negative"
                if entry.kind is RequirementKind.NEGATIVE or entry.id in declared
                else "affirmative"
            ),
            start=entry.source.start,
            end=entry.source.end,
            plain_noun_phrase=True,
        )
        for index, entry in enumerate(ledger.requirements)
    )
    record = LanguageFieldsRecord(max_quote_characters=FIELDS_QUOTE_LIMIT, items=items, shapes=())
    return ledger.model_copy(
        update={"language_fields": record, "planner_attempts": (planner_attempt(),)}
    )


def planner_items(payload: RequirementPlannerPayload) -> Sequence[PlannerRequirementItem]:
    return payload.requirements


class JudgeDouble:
    """A labelled reader with declared segment-ID verdicts; no prompt classifier callback."""

    def __init__(self, verdict_for: Mapping[str, str]) -> None:
        if not isinstance(verdict_for, Mapping) or any(
            not isinstance(key, str) or value not in {"affirmed", "negated", "unknown"}
            for key, value in verdict_for.items()
        ):
            raise ValueError("explicit segment-ID verdict mapping required")
        self._verdict = dict(verdict_for)
        self.calls = 0
        self.payloads: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> VerifierReply:
        import hashlib
        import json

        self.calls += 1
        payload = json.loads(kwargs["user_text"])
        self.payloads.append(payload)
        verdicts = []
        for segment in payload["segments"]:
            answer = self._verdict.get(segment["id"], "unknown")
            verdicts.append({"id": segment["id"], "verdict": answer})
        content = json.dumps({"request_sha256": payload["request_sha256"], "verdicts": verdicts})
        return VerifierReply(
            content=content,
            sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            model="judge-double",
        )
