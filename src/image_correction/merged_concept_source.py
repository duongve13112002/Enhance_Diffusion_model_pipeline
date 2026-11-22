"""Execute the knowledge concept route only after a model supplies source quotations.

The configured client and deadline remain bounded. Returned spans must be the exact NFC
quote spans supplied in the request. Edit ownership uses exact excerpt identity with one
owner; polarity uses existing model fields at the identical evidence span, without overlap
inference. Missing fields or bindings remain failed/unverified. Generation asset ownership
uses structured catalogue/record IDs. No retrieval result attests a reference by itself.
"""

from __future__ import annotations

import asyncio
import logging
import math
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from pydantic import ValidationError

from image_correction.concept_authority import LEDGER_NEGATIVE, STRUCTURAL_FAILED
from image_correction.concept_mentions import normalize_query, word_windows
from image_correction.concept_retrieval_client import (
    IDENTITY_UNBOUND,
    ConceptRetrievalClientError,
    KnowledgeConceptClient,
)
from image_correction.concept_retrieval_contracts import (
    CONCEPT_RETRIEVAL_CONTRACT_VERSION,
    ConceptEvidenceWire,
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
)
from image_correction.generation_references import reference_record_ids
from image_correction.merged_vlm_contract import (
    MergedRequestError,
    MergedVlmLimits,
    RetrievedConcept,
)
from image_correction.merged_vlm_references import ConceptBinding
from image_correction.merged_vlm_service import ConceptInputs
from image_correction.prompts import PromptEnvelope

if TYPE_CHECKING:
    from image_correction.generation_references import GenerationReferenceBundle
    from image_correction.requirement_ledger import RequirementLedger

_LOGGER = logging.getLogger(__name__)
# Protocol-bound rule reason (merged concept evidence vocabulary) of a failed negation check.
# Protocol-bound failure codes of this module, beside the client's and the route's codes.
RESPONSE_REFUSED: Final = "response_refused"
REQUEST_REFUSED: Final = "request_refused"
UNEXPECTED_FAILURE: Final = "unexpected_failure"
CLIENT_UNAVAILABLE: Final = "client_unavailable"
# Protocol-bound: the client's closed code of a retrieval that outlived its deadline.
DEADLINE_EXCEEDED: Final = "knowledge_timeout"


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievedConceptEvidence(RetrievedConcept):
    """A retrieved concept plus the evidence of how it was found and checked.

    The request renders only ``concept_id``, ``name`` and ``description``; the rest stays on the
    host for the binding, the rule net and the record. ``mention_spans`` are half-open spans of
    ``normalize_query(prompt).text`` and ``mention_texts`` their text.
    """

    origin: str
    rank: int
    rerank_probability: float
    raw_cosine: float
    mention_spans: tuple[tuple[int, int], ...]
    mention_texts: tuple[str, ...]
    asset_ids: tuple[str, ...]
    # Legacy evidence may omit the raw frame only when normalized and raw offsets coincide.
    frame_exact: bool = True
    # Application-owned request data, never a peer's statement about the prompt frame.
    raw_prompt: str | None = None

    def __post_init__(self) -> None:
        # Explicit parent call: ``slots=True`` rebuilds the class, which breaks zero-argument super.
        RetrievedConcept.__post_init__(self)
        if len(self.mention_spans) != len(self.mention_texts):
            raise ValueError("every mention span has its text")


@dataclass(frozen=True, slots=True)
class RetrievalSummary:
    """What the record keeps of one retrieval: its status and the identity that produced it."""

    status: Literal["ok", "failed"]
    failure: str | None
    identity: Mapping[str, str] | None
    sent: int
    seconds: float

    def record(self) -> dict[str, object]:
        """Payload-free job-record form: closed codes, counts, the identity digests, the seconds."""

        return {
            "status": self.status,
            "failure": self.failure,
            "identity": None if self.identity is None else dict(self.identity),
            "sent": self.sent,
            "seconds": round(self.seconds, 6),
        }


class RetrievedConcepts(tuple[RetrievedConcept, ...]):
    """The concepts of one job; ``retrieval`` is the summary the planner copies to its plan."""

    retrieval: RetrievalSummary | None

    def __new__(
        cls, concepts: Sequence[RetrievedConcept] = (), retrieval: RetrievalSummary | None = None
    ) -> RetrievedConcepts:
        built = super().__new__(cls, concepts)
        built.retrieval = retrieval
        return built

    @property
    def identity_unbound(self) -> bool:
        """Whether the route answered ok without a complete identity (the plan is untrusted)."""

        return self.retrieval is not None and self.retrieval.failure == IDENTITY_UNBOUND


class KnowledgeConceptSource:
    """``MergedConceptSource`` over the knowledge service's ``concept-retrieval-v2`` route."""

    def __init__(
        self,
        client: KnowledgeConceptClient | Callable[[], KnowledgeConceptClient],
        limits: MergedVlmLimits,
        *,
        deadline_seconds: float,
    ) -> None:
        """``client`` is the client itself or a factory called once per retrieval.

        The production assembly passes a factory, so construction reads no credential and a
        rotated key is picked up by the next job. ``deadline_seconds`` is a profile value (no
        default): the cap on one whole ``concepts`` call.
        """

        if not isinstance(client, KnowledgeConceptClient) and not callable(client):
            raise TypeError("the concept source needs a KnowledgeConceptClient or its factory")
        if not isinstance(limits, MergedVlmLimits):
            raise TypeError("the concept source needs the merged VLM limits")
        if isinstance(deadline_seconds, bool) or not isinstance(deadline_seconds, (int, float)):
            raise TypeError("the concept source deadline must be a number of seconds")
        if not math.isfinite(deadline_seconds) or deadline_seconds <= 0:
            raise ValueError("the concept source deadline must be a positive finite number")
        self._client = client
        self._limits = limits
        self._deadline = float(deadline_seconds)

    def _open_client(self) -> KnowledgeConceptClient:
        if isinstance(self._client, KnowledgeConceptClient):
            return self._client
        client = self._client()
        if not isinstance(client, KnowledgeConceptClient):
            raise TypeError("the concept client factory returned another type")
        return client

    async def concepts(
        self,
        *,
        original: PromptEnvelope,
        job_id: str,
        model_quotes: Sequence[str] | None = None,
    ) -> RetrievedConcepts:
        """The concepts of ``original``; no concepts (and the closed code) on any failure.

        The whole call is bounded by ``deadline_seconds`` on the loop's monotonic clock. A reply
        whose synchronous checks finish after the deadline is late and dropped like a timeout.
        """

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._deadline
        try:
            async with asyncio.timeout_at(deadline):
                found = await self._retrieve(original, job_id, model_quotes)
        except TimeoutError:
            return _none(DEADLINE_EXCEEDED)
        return found if loop.time() <= deadline else _none(DEADLINE_EXCEEDED)

    async def _retrieve(
        self,
        original: PromptEnvelope,
        job_id: str,
        model_quotes: Sequence[str] | None,
    ) -> RetrievedConcepts:
        try:
            request = ConceptRetrievalRequest.model_validate(
                {
                    "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
                    "job_id": job_id,
                    "text": original.raw_content,
                    "model_quotes": model_quotes,
                }
            )
        except ValidationError:
            return _none(REQUEST_REFUSED)
        mentions = word_windows(
            normalize_query(request.text),
            max_windows=max(1, len(model_quotes or ())),
            model_quotes=request.model_quotes,
        )
        if mentions.refusal is not None:
            return _none(mentions.refusal)
        try:
            try:
                client = self._open_client()
            except Exception:
                # A missing or unreadable credential or CA bundle: no concepts, never a raise.
                return _none(CLIENT_UNAVAILABLE)
            response = await client.retrieve(request)
            return rehydrate(response, request, self._limits)
        except asyncio.CancelledError:
            raise
        except ConceptRetrievalClientError as error:
            return _none(error.code)
        except _RefusedError:
            return _none(RESPONSE_REFUSED)
        except Exception:
            # The merged step must never see a raise from retrieval; the job is capped instead.
            _LOGGER.warning("concept retrieval failed unexpectedly", exc_info=False)
            return _none(UNEXPECTED_FAILURE)

    def edit_inputs(
        self, *, ledger: RequirementLedger, concepts: Sequence[RetrievedConcept]
    ) -> ConceptInputs:
        excerpts = {
            item.id: normalize_query(item.source.excerpt).text for item in ledger.requirements
        }
        targets: dict[str, tuple[str, ...]] = {}
        for concept in concepts:
            evidence = _evidence(concept)
            if evidence is None:
                targets[concept.concept_id] = ()
                continue
            matched = tuple(
                requirement_id
                for requirement_id, excerpt in excerpts.items()
                if any(text and text == excerpt for text in evidence.mention_texts)
            )
            targets[concept.concept_id] = matched if len(matched) == 1 else ()
        return ConceptInputs(
            binding=ConceptBinding(targets), rule_net=_ledger_rule_net(ledger, concepts)
        )

    def generation_inputs(
        self,
        *,
        bundle: GenerationReferenceBundle,
        concepts: Sequence[RetrievedConcept],
        ledger: RequirementLedger,
    ) -> ConceptInputs:
        targets: dict[str, tuple[str, ...]] = {}
        for concept in concepts:
            evidence = _evidence(concept)
            if evidence is None:
                targets[concept.concept_id] = ()
                continue
            owned = set(evidence.asset_ids)
            records: set[str] = set()
            for reference in bundle.references:
                if reference.reference_asset_id in owned:
                    records |= reference_record_ids(bundle.allocations, reference)
            targets[concept.concept_id] = tuple(sorted(records))
        return ConceptInputs(
            binding=ConceptBinding(targets), rule_net=_ledger_rule_net(ledger, concepts)
        )


def _ledger_rule_net(
    ledger: RequirementLedger, concepts: Sequence[RetrievedConcept]
) -> dict[str, str]:
    """Execute only polarity records bound to the exact model-selected source span."""
    record = ledger.language_fields
    net: dict[str, str] = {}
    for concept in concepts:
        evidence = _evidence(concept)
        if (
            record is None
            or evidence is None
            or (not evidence.frame_exact and evidence.raw_prompt is None)
            or not evidence.mention_spans
        ):
            net[concept.concept_id] = STRUCTURAL_FAILED
            continue
        for span, quote in zip(evidence.mention_spans, evidence.mention_texts, strict=True):
            if evidence.raw_prompt is None:
                fields = [item for item in record.items if (item.start, item.end) == span]
            else:
                # Model spans remain in their original raw frame. Compare their complete
                # slices after NFC, without rebasing offsets or intersecting prose windows.
                raw = evidence.raw_prompt
                fields = [
                    item
                    for item in record.items
                    if item.start is not None
                    and item.end is not None
                    and 0 <= item.start < item.end <= len(raw)
                    and unicodedata.normalize("NFC", raw[item.start : item.end]) == quote
                ]
            if not fields or any(
                item.status != "ok" or item.reasons or item.polarity is None for item in fields
            ):
                net[concept.concept_id] = STRUCTURAL_FAILED
                break
            if any(item.polarity != "affirmative" for item in fields):
                net[concept.concept_id] = LEDGER_NEGATIVE
                break
    return net


def positive_requirement_ids(ledger: RequirementLedger) -> frozenset[str]:
    """Bind existing model polarity to exact source evidence; never use span overlap."""
    record = ledger.language_fields
    if record is None:
        return frozenset()
    proven = set()
    for requirement in ledger.requirements:
        span = requirement.source.start, requirement.source.end
        if None in span:
            continue
        fields = [item for item in record.items if (item.start, item.end) == span]
        if fields and all(
            item.status == "ok" and not item.reasons and item.polarity == "affirmative"
            for item in fields
        ):
            proven.add(requirement.id)
    return frozenset(proven)


class _RefusedError(ValueError):
    """The response passed the contract but not this module's checks."""


def _evidence(concept: RetrievedConcept) -> RetrievedConceptEvidence | None:
    return concept if isinstance(concept, RetrievedConceptEvidence) else None


def _none(failure: str) -> RetrievedConcepts:
    return RetrievedConcepts(
        (),
        RetrievalSummary(status="failed", failure=failure, identity=None, sent=0, seconds=0.0),
    )


def rehydrate(
    response: ConceptRetrievalResponse, request: ConceptRetrievalRequest, limits: MergedVlmLimits
) -> RetrievedConcepts:
    """The verified concepts of one response; ``_RefusedError`` for a response this side refuses."""

    if response.status != "ok":
        failure = response.failure or RESPONSE_REFUSED
        identity = None if response.identity is None else response.identity.model_dump()
        return RetrievedConcepts(
            (),
            RetrievalSummary(
                status="failed",
                failure=failure,
                identity=identity,
                sent=0,
                seconds=response.seconds,
            ),
        )
    if len(response.concepts) > limits.max_concepts_per_call:
        raise _RefusedError("more concepts than merged_vlm.max_concepts_per_call")
    mentions = word_windows(
        normalize_query(request.text),
        max_windows=max(1, len(request.model_quotes or ())),
        model_quotes=request.model_quotes,
    )
    if mentions.refusal is not None:
        return _none(mentions.refusal)
    normalized = mentions.query.text
    exact = normalized == request.text
    allowed = frozenset((item.start, item.end) for item in mentions.windows)
    built = tuple(
        _hydrate(item, normalized, exact, allowed, request.text) for item in response.concepts
    )
    assert response.identity is not None
    return RetrievedConcepts(
        built,
        RetrievalSummary(
            status="ok",
            failure=None,
            identity=response.identity.model_dump(),
            sent=len(built),
            seconds=response.seconds,
        ),
    )


def _check_label(item: ConceptEvidenceWire) -> None:
    """Refuse a name in another form than the catalogue emits (NFC, trimmed)."""

    if item.name != unicodedata.normalize("NFC", item.name).strip():
        raise _RefusedError("a concept name is not in the catalogue's canonical form")


def _hydrate(
    item: ConceptEvidenceWire,
    normalized: str,
    frame_exact: bool,
    allowed_spans: frozenset[tuple[int, int]],
    raw_prompt: str,
) -> RetrievedConceptEvidence:
    _check_label(item)
    spans: list[tuple[int, int]] = []
    texts: list[str] = []
    for span in item.mention_spans:
        if span.end > len(normalized):
            raise _RefusedError("a mention span lies outside the prompt")
        text = normalized[span.start : span.end]
        if (span.start, span.end) not in allowed_spans:
            raise _RefusedError("a mention span was not selected by the model")
        spans.append((span.start, span.end))
        texts.append(text)
    try:
        return RetrievedConceptEvidence(
            concept_id=item.concept_id,
            name=item.name,
            description=item.description,
            origin=item.origin,
            rank=item.rank,
            rerank_probability=item.rerank_probability,
            raw_cosine=item.raw_cosine,
            mention_spans=tuple(spans),
            mention_texts=tuple(texts),
            asset_ids=item.asset_ids,
            frame_exact=frame_exact,
            raw_prompt=raw_prompt,
        )
    except (ValueError, MergedRequestError):
        raise _RefusedError("a concept entry is not a valid retrieved concept") from None


__all__ = [
    "CLIENT_UNAVAILABLE",
    "REQUEST_REFUSED",
    "RESPONSE_REFUSED",
    "STRUCTURAL_FAILED",
    "UNEXPECTED_FAILURE",
    "KnowledgeConceptSource",
    "RetrievalSummary",
    "RetrievedConceptEvidence",
    "RetrievedConcepts",
    "rehydrate",
]
