"""Labelled doubles for generation keyword admission under ``language_fields.mode: required``.

T-LANG-MODEL-FIRST G5 (decisions 576, 577): a trusted generation ledger earns keywords only when
its checked language record shows the ENTITY's segment affirmative, one listed planner identity
produced it, and a second reader affirms the keyword. The committed profiles keep ``off``, so a
test of the keyword path builds a ``required`` planner profile that lists ``PLANNER_IDENTITY`` and
a ledger that carries the structure record of a hand-written planner reply. Nothing here is live
evidence: the reply and the judge are doubles that never speak for a model.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.config import LanguageFieldAuthorityIdentity, RequirementPlannerSettings
from image_correction.generation_reference_verification import VerifierReply
from image_correction.language_fields import attach_language_record
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerRequirementItem,
    RequirementLedger,
    RequirementPlannerPayload,
)

PLANNER_IDENTITY = ("local", "planner-double-model")
FIELDS_QUOTE_LIMIT = 64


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
    """Add the model-stated polarity of a hand-written reply: NEGATIVE items are negative and quote
    their first whitespace-separated token unless ``negation_quotes`` (item index) names another;
    every other item is affirmative."""

    quotes = {} if negation_quotes is None else negation_quotes
    result: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if "polarity" in entry:
            result.append(entry)
        elif entry["kind"] == RequirementKind.NEGATIVE.value:
            quote = quotes.get(index, entry["excerpt"].split()[0])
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


def planner_items(payload: RequirementPlannerPayload) -> Sequence[PlannerRequirementItem]:
    return payload.requirements


class JudgeDouble:
    """A labelled second reader: answers one verdict per listed id from a text-keyed table.

    ``verdict_for`` maps a segment text (lower-cased) to ``affirmed``/``negated``/``unknown``;
    a text it does not know is ``unknown``. ``calls`` counts the invocations; ``payloads`` keeps
    each decoded request so a test can check what the model was shown. Never live evidence.
    """

    def __init__(self, verdict_for: Callable[[str], str] | Mapping[str, str]) -> None:
        self._verdict = verdict_for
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
            text = segment["text"].lower()
            answer = (
                self._verdict(text)
                if callable(self._verdict)
                else self._verdict.get(text, "unknown")
            )
            verdicts.append({"id": segment["id"], "verdict": answer})
        content = json.dumps({"request_sha256": payload["request_sha256"], "verdicts": verdicts})
        return VerifierReply(
            content=content,
            sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            model="judge-double",
        )
