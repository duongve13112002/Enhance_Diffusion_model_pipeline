"""Replay of the C11 edit-path split repair from stored bytes (R-261; Codex F1, F2, delta A).

The evidence model checks shape only: it has no prompt and no reply text. This module is the
binding check. It is pure (no I/O) and runs the same renderers and binders the stage used.

Allowlist invariant (v2): a recorded split repair stands only if the ledger, the stored prompt
bytes and the stored call records produce it again. Replay inputs are the ledger and the stored
records alone; every evidence field (outcome order, call numbers, called flags, request and
reply digests, sub-spans, verdicts, keywords) is only compared with what the replay rebuilds:

* outcomes follow the ledger order, and each parent span is its ledger requirement's span;
* a parent's split reply is the stored call record that names that parent as its owner and the
  digest of the request rendered for that parent (the pipeline writes both with the reply, so
  equal bytes of two parents stay two calls and a reply never moves to another parent);
* call numbers are the order of the sent calls, and each call's request and reply digests are
  the rebuilt ones;
* each recorded sub-span (admitted or unsupported) is exactly what its stored reply binds;
* the re-judge questions are rebuilt in ledger order from those sub-spans, and the re-judge
  reply is the stored call record of exactly that rebuilt request, so a verdict is read only by
  the wire id of the question it answered;
* each sub-span keyword's subject is exactly ``prompt[start:end]`` (no normalization or case
  folding) and its query and stated attributes are the rebuilt ones.

A v1 (base) repair has no call record, so a v1 repair that admitted a keyword cannot be bound
and is refused (Q2); a coded-only v1 repair keeps the base shape checks. Anything else raises
``SplitReplayError``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_artifacts import StoredReply
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION,
    AutoMixedSpanOutcome,
    AutoReferenceEvidence,
    split_key,
    split_number,
)
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    negation_request_text,
    negation_wire_ids,
    parse_negation_verdicts,
)
from image_correction.mixed_span_repair import (
    MAX_SPLIT_KEY_CHARACTERS,
    SPLIT_IDENTITY_MISMATCH,
    SPLIT_REJUDGE_FAILED,
    SPLIT_STAGE,
    BoundSplitItem,
    SplitQuery,
    SplitRepairError,
    SplitReply,
    bind_split_reply,
    render_split_request,
    split_queries,
)
from image_correction.requirement_ledger import RequirementLedger

# Protocol-bound: the stored reply stage of the re-judge (the negation judge's stage).
_REJUDGE_STAGE = "negation_judgement"
_CLOSED_VERDICTS = frozenset({"affirmed", "negated"})


class SplitReplayError(ValueError):
    """The recorded split repair is not what its stored bytes produce."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def admitted_sub_spans(
    items: Sequence[BoundSplitItem], prompt: str, parent_id: str
) -> tuple[tuple[SplitQuery, ...], tuple[tuple[int, int], ...]]:
    """The sub-span queries that become keywords, and the offsets of those that cannot.

    Source order. Sub-span ``n`` is the n-th admitted query (its key ``split_key(parent, n)``).
    A query is refused when ``split_queries`` cannot support it or its key would exceed the
    registry id bound; a refused sub-span is recorded by the caller, never dropped (Q5).
    """

    admitted: list[SplitQuery] = []
    refused: list[tuple[int, int]] = []
    for query in sorted(split_queries(items, prompt), key=lambda item: item.start):
        key = split_key(parent_id, len(admitted) + 1)
        if query.supported and len(key) <= MAX_SPLIT_KEY_CHARACTERS:
            admitted.append(query)
        else:
            refused.append((query.start, query.end))
    return tuple(admitted), tuple(refused)


def _proven(replies: Iterable[StoredReply]) -> tuple[StoredReply, ...]:
    kept = tuple(replies)
    for item in kept:
        if not isinstance(item, StoredReply) or _sha256(item.content) != item.sha256:
            raise SplitReplayError("a stored reply does not prove its digest")
    return kept


def replay_split_repair(
    evidence: AutoReferenceEvidence,
    *,
    prompt: str,
    ledger: RequirementLedger,
    replies: Iterable[StoredReply],
    identity: tuple[str, str] | None,
) -> None:
    """Refuse a split repair (and its sub-span keywords) the stored bytes do not reproduce.

    ``identity`` is the ledger's planner identity (``ledger_planner_identity``), the only
    identity the stage lets split a requirement.
    """

    repair = evidence.mixed_span_repair
    if repair is None:
        return
    if _sha256(prompt) != ledger.original_prompt_sha256 or evidence.ledger_sha256 != ledger.sha256:
        raise SplitReplayError("a split repair replays against its own prompt and ledger")
    stored = _proven(replies)
    if evidence.schema_version != AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION:
        _replay_v1(evidence, prompt=prompt, ledger=ledger, stored=stored, identity=identity)
        return
    position = {item.id: index for index, item in enumerate(ledger.requirements)}
    ranks = [position.get(item.requirement_id, -1) for item in repair.outcomes]
    if ranks != sorted(set(ranks)) or -1 in ranks:
        raise SplitReplayError("disputed requirements follow the ledger order")
    queries_of: dict[str, tuple[SplitQuery, ...]] = {}
    pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]] = []
    sent = 0
    for outcome in repair.outcomes:
        queries, refused, request = _rebuild_outcome(
            outcome, prompt=prompt, ledger=ledger, stored=stored, identity=identity
        )
        if outcome.split_call is not None:
            # Calls are numbered in the order they were sent (ledger order); a call's request
            # and reply digests are the rebuilt ones (``None``: the call kept no reply).
            if (
                outcome.split_call != sent
                or request is None
                or repair.split_request_sha256s[sent] != request
                or repair.split_reply_sha256s[sent] != outcome.split_reply_sha256
            ):
                raise SplitReplayError("a split call is the rebuilt call of its parent")
            sent += 1
        elif outcome.split_reply_sha256 is not None:
            raise SplitReplayError("a split reply belongs to a sent call")
        recorded = tuple((item.start, item.end) for item in outcome.sub_spans)
        if recorded != tuple((query.start, query.end) for query in queries):
            raise SplitReplayError("recorded sub-spans are the stored split reply's sub-spans")
        if tuple((item.start, item.end) for item in outcome.unsupported_sub_spans) != refused:
            raise SplitReplayError("unsupported sub-spans are the stored split reply's")
        queries_of[outcome.requirement_id] = queries
        pending.extend((outcome, number, query) for number, query in enumerate(queries, 1))
    if sent != repair.split_calls:
        raise SplitReplayError("every split call is a rebuilt call")
    _replay_rejudge(pending, evidence=evidence, prompt=prompt, ledger=ledger, stored=stored)
    for keyword in evidence.keywords:
        if keyword.ledger_requirement_id is None:
            continue
        queries = queries_of.get(keyword.ledger_requirement_id, ())
        number = split_number(keyword.requirement_id, keyword.ledger_requirement_id)
        if number is None or not 1 <= number <= len(queries):
            raise SplitReplayError("a sub-span keyword names a replayed sub-span")
        query = queries[number - 1]
        if (
            keyword.subject != prompt[query.start : query.end]
            or keyword.query != query.query
            or keyword.stated_attributes != query.stated_attributes
        ):
            raise SplitReplayError("a sub-span keyword is its own prompt slice and query")


def _parent_span(
    outcome: AutoMixedSpanOutcome, ledger: RequirementLedger
) -> tuple[int, int] | None:
    parent = next((item for item in ledger.requirements if item.id == outcome.requirement_id), None)
    if parent is None or parent.kind is not RequirementKind.ENTITY:
        raise SplitReplayError("a disputed requirement is a ledger ENTITY")
    start, end = parent.source.start, parent.source.end
    if (outcome.parent_start, outcome.parent_end) != (start, end):
        raise SplitReplayError("a disputed requirement's span is its ledger span")
    return None if start is None or end is None else (start, end)


def _rebuild_outcome(
    outcome: AutoMixedSpanOutcome,
    *,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
    identity: tuple[str, str] | None,
) -> tuple[tuple[SplitQuery, ...], tuple[tuple[int, int], ...], str | None]:
    """The admitted and refused sub-spans of one parent's stored call, and its request digest."""

    span = _parent_span(outcome, ledger)
    if span is None:
        if outcome.split_call is not None or outcome.split_reply_sha256 is not None:
            raise SplitReplayError("a split call needs its bound parent span")
        return (), (), None
    try:
        request = render_split_request(prompt, span)
    except SplitRepairError:
        if outcome.split_call is not None or outcome.split_reply_sha256 is not None:
            raise SplitReplayError("a recorded split request does not render") from None
        return (), (), None
    digest = _sha256(request.user_text)
    if outcome.split_reply_sha256 is None:
        return (), (), digest
    # The call record of THIS parent: written by the pipeline with the reply, naming the parent
    # it split and the digest of the request it sent. Equal reply bytes of another parent are
    # another record (another owner), so a reply never moves between parents.
    record = next(
        (
            item
            for item in stored
            if item.stage == SPLIT_STAGE
            and item.owner == outcome.requirement_id
            and item.sha256 == outcome.split_reply_sha256
            and item.request_sha256 == digest
        ),
        None,
    )
    if record is None:
        raise SplitReplayError("a split reply is the stored call record of its own parent")
    # A split call is made only by the ledger's own planner identity (the stage refuses any
    # other); the stored record keeps the text, so the replay binds it under that identity.
    if identity is None:
        raise SplitReplayError("a split call needs the ledger's planner identity")
    try:
        items = bind_split_reply(
            SplitReply(record.content, record.sha256, *identity),
            prompt=prompt,
            span=span,
            request_sha256=request.request_sha256,
        )
    except SplitRepairError:
        return (), (), digest
    queries, refused = admitted_sub_spans(items, prompt, outcome.requirement_id)
    return queries, refused, digest


def _replay_rejudge(
    pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]],
    *,
    evidence: AutoReferenceEvidence,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
) -> None:
    """Every recorded verdict is the stored re-judge record's verdict for its rebuilt question."""

    repair = evidence.mixed_span_repair
    assert repair is not None
    if not pending:
        if repair.rejudge_calls or repair.rejudge_request_sha256 is not None:
            raise SplitReplayError("a re-judge call needs a rebuilt question")
        return
    questions = tuple(
        NegationQuestion(
            requirement_id=split_key(outcome.requirement_id, number),
            text=query.query,
            excerpts=(prompt[query.start : query.end],),
        )
        for outcome, number, query in pending
    )
    request = _sha256(negation_request_text(questions, request_text=prompt, ledger=ledger))
    if repair.rejudge_request_sha256 not in {None, request}:
        raise SplitReplayError("the re-judge request is the rebuilt request")
    if len(repair.rejudge_reply_sha256s) > 1:
        raise SplitReplayError("one re-judge call keeps at most one reply")
    answers: dict[str, str] | None = None
    wire_ids = negation_wire_ids(questions)
    if repair.rejudge_reply_sha256s:
        # Only the stored call record of exactly the rebuilt request binds a verdict: a reply
        # to another question list (another order, parent set or call) is never read.
        record = next(
            (
                item
                for item in stored
                if item.stage == _REJUDGE_STAGE
                and item.sha256 == repair.rejudge_reply_sha256s[0]
                and item.request_sha256 == request
            ),
            None,
        )
        if record is None:
            raise SplitReplayError("the re-judge reply is the stored reply to the rebuilt request")
        answers = parse_negation_verdicts(record.content, wire_ids, _sha256(prompt))
    for (outcome, number, _), wire_id in zip(pending, wire_ids, strict=True):
        said = None if answers is None else answers.get(wire_id)
        expected = said if said in _CLOSED_VERDICTS else "unknown"
        recorded = outcome.sub_spans[number - 1].verdict
        # A failed call that still kept a parsable reply is recorded ``unknown`` (fail closed).
        if recorded != expected and not (
            recorded == "unknown" and outcome.code == SPLIT_REJUDGE_FAILED
        ):
            raise SplitReplayError("a recorded verdict is the stored re-judge reply's verdict")


def _replay_v1(
    evidence: AutoReferenceEvidence,
    *,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
    identity: tuple[str, str] | None,
) -> None:
    """Base (v1) repair: refused when it admitted a keyword; otherwise the base shape checks.

    No v1 record binds a split reply to its parent or the re-judge reply to its questions, so a
    v1 repaired requirement cannot be proven (Q2, fail closed: old evidence is not reauthorized).
    """

    repair = evidence.mixed_span_repair
    assert repair is not None
    if any(item.code is None for item in repair.outcomes):
        raise SplitReplayError("a v1 split repair cannot bind its re-judge to its questions")
    contents = {(item.stage, item.sha256): item.content for item in stored}
    for outcome in repair.outcomes:
        span = _parent_span(outcome, ledger)
        if outcome.split_reply_sha256 is None:
            if outcome.sub_spans:
                raise SplitReplayError("a v1 sub-span needs its split reply")
            continue
        if span is None:
            raise SplitReplayError("a split call needs its bound parent span")
        try:
            request = render_split_request(prompt, span)
        except SplitRepairError as error:
            raise SplitReplayError("a recorded split request does not render") from error
        if _sha256(request.user_text) not in repair.split_request_sha256s:
            raise SplitReplayError("a split reply has no recorded request")
        content = contents.get((SPLIT_STAGE, outcome.split_reply_sha256))
        if content is None:
            raise SplitReplayError("a split reply digest has no stored reply")
        if identity is None:
            raise SplitReplayError("a split call needs the ledger's planner identity")
        try:
            items = bind_split_reply(
                SplitReply(content, outcome.split_reply_sha256, *identity),
                prompt=prompt,
                span=span,
                request_sha256=request.request_sha256,
            )
        except SplitRepairError:
            items = ()
        queries = tuple(
            sorted(
                (query for query in split_queries(items, prompt) if query.supported),
                key=lambda query: query.start,
            )
        )
        recorded = tuple((item.start, item.end) for item in outcome.sub_spans)
        if recorded and recorded != tuple((query.start, query.end) for query in queries):
            raise SplitReplayError("recorded sub-spans are the stored split reply's sub-spans")
        if not recorded and queries and outcome.code != SPLIT_IDENTITY_MISMATCH:
            raise SplitReplayError("a bound split reply's sub-spans are recorded")


__all__ = ["SplitReplayError", "admitted_sub_spans", "replay_split_repair"]
