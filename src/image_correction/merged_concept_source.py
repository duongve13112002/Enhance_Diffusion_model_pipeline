"""The product ``MergedConceptSource``: concepts from the knowledge service's route (C2).

``KnowledgeConceptSource`` implements the seam of the merged VLM step with a thin client. It owns
no model, no catalogue and no per-job state: the retrieval evidence travels on the returned
``RetrievedConceptEvidence`` objects, and ``edit_inputs`` / ``generation_inputs`` read it back
from the ``concepts`` the planner kept, so overlapping jobs share nothing.

Fail-closed rules (decision 407, M2 survival rule):

* the whole call (the client factory, the exchange and the reply checks) runs under
  ``deadline_seconds``, the profile's ``merged_vlm.concepts.retrieval_seconds``: this is the
  concept sub-budget that the profile validator adds to the merged stage budget, so a late reply
  is never concepts (``knowledge_timeout``);
* any failure of the route (transport, timeout, refusal, a response the contract or this module
  refuses) returns no concepts; every reference of the job then has no concept bound and drops,
  so the job is capped, never passed, and nothing falls back to another model or the cloud;
* an ``ok`` reply whose identity (snapshot and the five component digests) is missing or
  malformed returns no concepts with the failure ``identity_unbound``; the planners read it as an
  untrusted plan (``RetrievedConcepts.identity_unbound``), which is stricter than a plain failure;
* a name is accepted only in the form the catalogue emits (NFC, trimmed). The client holds no
  catalogue (service isolation), so it cannot compare an id with its label; that comparison is
  the service's, whose response is built from one catalogue entry per id;
* a concept without a source span of the original prompt (``whole_only``, ``restored_only``) is
  unbound in an edit and its reference drops;
* ``edit_inputs`` binds a concept to the requirements whose source excerpt contains one of its
  mention texts (both through ``normalize_query``);
* ``generation_inputs`` binds a concept to the records of the frozen bundle whose reference asset
  the catalogue lists for it; an asset of several concepts is ambiguous and drops (M2);
* both flows take the checked ledger: the route is negation-blind, so ``concept_authority`` puts
  a concept the ledger contradicts in the rule net (``ledger_negative`` for a concept with a
  mention span over a non-affirmative item, ``structural_failed`` for a spanless concept without
  a fully affirmative record), and the merged call's own verdict is still required.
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

from image_correction.concept_authority import STRUCTURAL_FAILED, ConceptMention, concept_rule_net
from image_correction.concept_mentions import normalize_query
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
    # True when the spans are also offsets of the raw original prompt (normalisation changed
    # nothing), the frame of the ledger's item spans; else the spans cannot be bound to an item.
    frame_exact: bool = True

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

    async def concepts(self, *, original: PromptEnvelope, job_id: str) -> RetrievedConcepts:
        """The concepts of ``original``; no concepts (and the closed code) on any failure.

        The whole call is bounded by ``deadline_seconds`` on the loop's monotonic clock. A reply
        whose synchronous checks finish after the deadline is late and dropped like a timeout.
        """

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._deadline
        try:
            async with asyncio.timeout_at(deadline):
                found = await self._retrieve(original, job_id)
        except TimeoutError:
            return _none(DEADLINE_EXCEEDED)
        return found if loop.time() <= deadline else _none(DEADLINE_EXCEEDED)

    async def _retrieve(self, original: PromptEnvelope, job_id: str) -> RetrievedConcepts:
        try:
            request = ConceptRetrievalRequest.model_validate(
                {
                    "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
                    "job_id": job_id,
                    "text": original.raw_content,
                }
            )
        except ValidationError:
            return _none(REQUEST_REFUSED)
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
            targets[concept.concept_id] = tuple(
                requirement_id
                for requirement_id, excerpt in excerpts.items()
                if any(text and text in excerpt for text in evidence.mention_texts)
            )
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
    """The concepts the checked ledger does not allow (``concept_authority``, G5g).

    A concept that is not a ``RetrievedConceptEvidence`` carries no mention evidence at all, so it
    is read as a spanless one: it needs a record whose items are all affirmative."""

    mentions: dict[str, ConceptMention] = {}
    for concept in concepts:
        evidence = _evidence(concept)
        mentions[concept.concept_id] = (
            ConceptMention((), False)
            if evidence is None
            else ConceptMention(evidence.mention_spans, evidence.frame_exact)
        )
    return concept_rule_net(ledger, mentions)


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
    normalized = normalize_query(request.text).text
    exact = normalized == request.text
    built = tuple(_hydrate(item, normalized, exact) for item in response.concepts)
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
    item: ConceptEvidenceWire, normalized: str, frame_exact: bool
) -> RetrievedConceptEvidence:
    _check_label(item)
    spans: list[tuple[int, int]] = []
    texts: list[str] = []
    for span in item.mention_spans:
        if span.end > len(normalized):
            raise _RefusedError("a mention span lies outside the prompt")
        text = normalized[span.start : span.end]
        if not any(character.isalnum() for character in text):
            raise _RefusedError("a mention span holds no letter or digit")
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
