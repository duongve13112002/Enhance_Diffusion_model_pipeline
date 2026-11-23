"""Replay of the C11 edit-path split repair from stored bytes (R-261; Codex F1, F2).

The evidence model checks shape only: it has no prompt and no reply text. This module is the
binding check. It is pure (no I/O) and runs the same renderers and binders the stage used.

Allowlist invariant: a recorded split repair stands only if the stored prompt bytes, the ledger's
parent spans, the stored split replies and the stored re-judge reply produce it again:

* each parent span is the ledger requirement's source span;
* each split call's request digest is the digest of the request rendered for that parent
  (v2: of its own call index, so equal bytes of two parents stay two calls);
* each recorded sub-span's offsets are exactly the offsets its stored split reply binds;
* each recorded verdict is the stored re-judge reply's verdict for that sub-span's question
  (v2: and the re-judge request digest is the digest of the rebuilt request);
* each sub-span keyword's subject is exactly ``prompt[start:end]`` (no normalization or case
  folding) and its query and stated attributes are the rebuilt ones;
* a v1 (base) repaired keyword's query is its one affirmed sub-span's query.

Anything else raises ``SplitReplayError``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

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
    SPLIT_IDENTITY_MISMATCH,
    SPLIT_REJUDGE_FAILED,
    SPLIT_STAGE,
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


def _stored(replies: Iterable[StoredReply]) -> dict[tuple[str, str], str]:
    contents: dict[tuple[str, str], str] = {}
    for item in replies:
        if not isinstance(item, StoredReply) or _sha256(item.content) != item.sha256:
            raise SplitReplayError("a stored reply does not prove its digest")
        contents[(item.stage, item.sha256)] = item.content
    return contents


def _outcome_queries(
    outcome: AutoMixedSpanOutcome,
    *,
    prompt: str,
    ledger: RequirementLedger,
    requests: tuple[str, ...],
    contents: dict[tuple[str, str], str],
    per_call: bool,
    identity: tuple[str, str] | None,
) -> tuple[SplitQuery, ...]:
    """The sub-span queries the outcome's stored split reply binds (``()`` when none)."""

    parent = next((item for item in ledger.requirements if item.id == outcome.requirement_id), None)
    if parent is None or parent.kind is not RequirementKind.ENTITY:
        raise SplitReplayError("a disputed requirement is a ledger ENTITY")
    start, end = parent.source.start, parent.source.end
    if (outcome.parent_start, outcome.parent_end) != (start, end):
        raise SplitReplayError("a disputed requirement's span is its ledger span")
    called = outcome.split_call is not None or outcome.split_reply_sha256 is not None
    if not called:
        return ()
    if start is None or end is None:
        raise SplitReplayError("a split call needs its bound parent span")
    try:
        request = render_split_request(prompt, (start, end))
    except SplitRepairError as error:
        raise SplitReplayError("a recorded split request does not render") from error
    digest = _sha256(request.user_text)
    if per_call:
        if outcome.split_call is None or requests[outcome.split_call] != digest:
            raise SplitReplayError("a split call's request is not its parent's request")
    elif digest not in requests:
        raise SplitReplayError("a split reply has no recorded request")
    if outcome.split_reply_sha256 is None:
        return ()
    content = contents.get((SPLIT_STAGE, outcome.split_reply_sha256))
    if content is None:
        raise SplitReplayError("a split reply digest has no stored reply")
    # A split call is made only by the ledger's own planner identity (the stage refuses any
    # other); the stored record keeps the text, so the replay binds it under that identity.
    if identity is None:
        raise SplitReplayError("a split call needs the ledger's planner identity")
    try:
        items = bind_split_reply(
            SplitReply(content, outcome.split_reply_sha256, *identity),
            prompt=prompt,
            span=(start, end),
            request_sha256=request.request_sha256,
        )
    except SplitRepairError:
        return ()
    return tuple(
        sorted(
            (query for query in split_queries(items, prompt) if query.supported),
            key=lambda query: query.start,
        )
    )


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
    prompt_sha256 = _sha256(prompt)
    if prompt_sha256 != ledger.original_prompt_sha256 or evidence.ledger_sha256 != ledger.sha256:
        raise SplitReplayError("a split repair replays against its own prompt and ledger")
    contents = _stored(replies)
    v2 = evidence.schema_version == AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION
    queries_of: dict[str, tuple[SplitQuery, ...]] = {}
    pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]] = []
    for outcome in repair.outcomes:
        queries = _outcome_queries(
            outcome,
            prompt=prompt,
            ledger=ledger,
            requests=repair.split_request_sha256s,
            contents=contents,
            per_call=v2,
            identity=identity,
        )
        if outcome.sub_spans:
            recorded = tuple((item.start, item.end) for item in outcome.sub_spans)
            if recorded != tuple((query.start, query.end) for query in queries):
                raise SplitReplayError("recorded sub-spans are the stored split reply's sub-spans")
            queries_of[outcome.requirement_id] = queries
            pending.extend((outcome, number, query) for number, query in enumerate(queries, 1))
        elif queries and outcome.code != SPLIT_IDENTITY_MISMATCH:
            raise SplitReplayError("a bound split reply's sub-spans are recorded")
    _replay_rejudge(
        repair_pending=pending, evidence=evidence, prompt=prompt, ledger=ledger, contents=contents
    )
    for keyword in evidence.keywords:
        if keyword.ledger_requirement_id is not None:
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
        elif not v2 and keyword.requirement_id in queries_of:
            outcome = next(
                item for item in repair.outcomes if item.requirement_id == keyword.requirement_id
            )
            if outcome.code is not None:
                continue
            pairs = zip(queries_of[keyword.requirement_id], outcome.sub_spans, strict=True)
            affirmed = [query for query, span in pairs if span.verdict == "affirmed"]
            if len(affirmed) != 1 or keyword.query != affirmed[0].query:
                raise SplitReplayError("a v1 repaired keyword is its affirmed sub-span's query")


def _replay_rejudge(
    *,
    repair_pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]],
    evidence: AutoReferenceEvidence,
    prompt: str,
    ledger: RequirementLedger,
    contents: dict[tuple[str, str], str],
) -> None:
    """Every recorded verdict is the stored re-judge reply's verdict for its rebuilt question."""

    repair = evidence.mixed_span_repair
    assert repair is not None
    if not repair_pending:
        return
    questions = tuple(
        NegationQuestion(
            requirement_id=split_key(outcome.requirement_id, number),
            text=query.query,
            excerpts=(prompt[query.start : query.end],),
        )
        for outcome, number, query in repair_pending
    )
    if repair.rejudge_request_sha256 is not None and repair.rejudge_request_sha256 != _sha256(
        negation_request_text(questions, request_text=prompt, ledger=ledger)
    ):
        raise SplitReplayError("the re-judge request is the rebuilt request")
    if len(repair.rejudge_reply_sha256s) > 1:
        raise SplitReplayError("one re-judge call keeps at most one reply")
    wire_ids = negation_wire_ids(questions)
    answers: dict[str, str] | None = None
    if repair.rejudge_reply_sha256s:
        content = contents.get((_REJUDGE_STAGE, repair.rejudge_reply_sha256s[0]))
        if content is None:
            raise SplitReplayError("a re-judge reply digest has no stored reply")
        answers = parse_negation_verdicts(content, wire_ids, _sha256(prompt))
    for (outcome, number, _), wire_id in zip(repair_pending, wire_ids, strict=True):
        said = None if answers is None else answers.get(wire_id)
        expected = said if said in _CLOSED_VERDICTS else "unknown"
        recorded = outcome.sub_spans[number - 1].verdict
        # A failed call that still kept a parsable reply is recorded ``unknown`` (fail closed).
        if recorded != expected and not (
            recorded == "unknown" and outcome.code == SPLIT_REJUDGE_FAILED
        ):
            raise SplitReplayError("a recorded verdict is the stored re-judge reply's verdict")


__all__ = ["SplitReplayError", "replay_split_repair"]
