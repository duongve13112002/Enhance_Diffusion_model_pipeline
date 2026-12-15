"""Replay of the C11 edit-path split repair from stored bytes (R-261; Codex F1, F2, delta A, A2).

The evidence model checks shape only: it has no prompt and no reply text. This module is the
binding check. It is pure (no I/O) and runs the same renderers and binders the stage used.

Allowlist invariant (v2): the disputed outcomes, every call (split and re-judge) with its order,
its outcome (bound, closed code, no reply) and every verdict are rebuilt from the ledger, the
stored prompt bytes and the stored records alone; every evidence field is only compared with
them, and any missing, extra, duplicated or reordered record is refused:

* the pipeline writes one call record per disputed requirement (also one never called) and one
  per re-judge (``AutoReferenceCallRecord``); the call records are the call list, so a call the
  evidence adds or removes has no record or an unmatched one;
* outcomes follow the ledger order, each parent span is its ledger requirement's span, and each
  outcome has exactly one call record (its owner);
* a sent call's number is its order among sent calls, and its request digest is re-rendered;
  every stored split reply is the reply of exactly one call record and names the same parent
  and request (one source of each fact per record kind, cross-checked);
* a call's outcome is rebuilt where the stored bytes decide it (the reply's own identity
  against the ledger's planner identity, the bind result, no keyword, the re-judge result) and
  compared with the record where only the pipeline saw it (budget, route, cancellation,
  timeout, provider failure), with ledger-derived limits on those (an unbound parent, a parent
  with dependants, no ledger identity, a call after the budget ran out);
* each recorded sub-span (admitted or unsupported) is exactly what its stored reply binds;
* the re-judge questions are rebuilt in ledger order from those sub-spans, and the re-judge
  reply is the stored reply of exactly that rebuilt request, so a verdict is read only by
  the wire id of the question it answered;
* each sub-span keyword's subject is exactly ``prompt[start:end]`` (no normalization or case
  folding) and its query and stated attributes are the rebuilt ones.

Every outcome the stage records replays as that outcome; ``SplitReplayError`` means the
evidence or the records disagree (fail closed). A v1 (base) repair has no call record, so a v1
repair that admitted a keyword cannot be bound and is refused (Q2); a coded-only v1 repair
keeps the base shape checks.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_artifacts import (
    AutoReferenceCallRecord,
    AutoReferenceRecord,
    StoredReply,
    call_records_digest,
)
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
from image_correction.correction_jobs import (
    AUTO_REFERENCE_RECORDS_CURRENT,
    AUTO_REFERENCE_RECORDS_LEGACY,
)
from image_correction.count_reader import COUNT_REPLY_FIELDS
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.mixed_span_repair import (
    MAX_SPLIT_KEY_CHARACTERS,
    SPLIT_BUDGET_EXHAUSTED,
    SPLIT_CANCELLED,
    SPLIT_DEPENDANTS,
    SPLIT_IDENTITY_MISMATCH,
    SPLIT_NO_KEYWORD,
    SPLIT_NOT_AFFIRMED,
    SPLIT_PARENT_UNBOUND,
    SPLIT_PROVIDER_FAILURE,
    SPLIT_REJUDGE_FAILED,
    SPLIT_REPLY_UNBOUND,
    SPLIT_ROUTE_UNSUPPORTED,
    SPLIT_STAGE,
    SPLIT_TIMEOUT,
    BoundSplitItem,
    SplitLimits,
    SplitQuery,
    SplitRepairError,
    SplitReply,
    bind_split_reply,
    identity_matches,
    render_split_request,
    split_queries,
)
from image_correction.requirement_ledger import RequirementLedger

# Protocol-bound: the stored reply stage of the re-judge (the negation judge's stage).
_REJUDGE_STAGE = "negation_judgement"
_CLOSED_VERDICTS = frozenset({"affirmed", "negated"})
# Protocol-bound closed outcomes only the pipeline observes (compared with the call record):
# of a call never sent (besides the identity refusal), and of a sent call that kept no reply.
_RUNTIME_NOT_SENT = frozenset({SPLIT_BUDGET_EXHAUSTED, SPLIT_ROUTE_UNSUPPORTED})
_NO_REPLY = frozenset({SPLIT_TIMEOUT, SPLIT_PROVIDER_FAILURE, SPLIT_REPLY_UNBOUND})


class SplitReplayError(ValueError):
    """The recorded split repair is not what its stored bytes produce."""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def admitted_sub_spans(
    items: Sequence[BoundSplitItem], prompt: str, parent_id: str, limits: SplitLimits
) -> tuple[tuple[SplitQuery, ...], tuple[tuple[int, int], ...]]:
    """The sub-span queries that become keywords, and the offsets of those that cannot.

    Source order. Sub-span ``n`` is the n-th admitted query (its key ``split_key(parent, n)``).
    A query is refused when ``split_queries`` cannot support it or its key would exceed the
    registry id bound; a refused sub-span is recorded by the caller, never dropped (Q5).
    """

    admitted: list[SplitQuery] = []
    refused: list[tuple[int, int]] = []
    for query in sorted(split_queries(items, prompt, limits), key=lambda item: item.start):
        key = split_key(parent_id, len(admitted) + 1)
        if query.supported and len(key) <= MAX_SPLIT_KEY_CHARACTERS:
            admitted.append(query)
        else:
            refused.append((query.start, query.end))
    return tuple(admitted), tuple(refused)


def _partition(
    records: Iterable[AutoReferenceRecord],
) -> tuple[tuple[StoredReply, ...], tuple[AutoReferenceCallRecord, ...]]:
    replies: list[StoredReply] = []
    calls: list[AutoReferenceCallRecord] = []
    for item in records:
        if isinstance(item, AutoReferenceCallRecord):
            calls.append(item)
        elif isinstance(item, StoredReply) and _sha256(item.content) == item.sha256:
            replies.append(item)
        else:
            raise SplitReplayError("a stored reply does not prove its digest")
    return tuple(replies), tuple(calls)


def replay_split_repair(
    evidence: AutoReferenceEvidence,
    *,
    prompt: str,
    ledger: RequirementLedger,
    replies: Iterable[AutoReferenceRecord],
    identity: tuple[str, str] | None,
    records_format: str | None,
    limits: SplitLimits | None,
) -> None:
    """Refuse a split repair (and its sub-span keywords) the stored records do not reproduce.

    ``limits`` is the profile's split item bound (``None``: the profile declares none, so a job
    that recorded a split repair cannot be replayed under it).

    ``replies`` is every stored record of the job: the replies and the call records.
    ``identity`` is the ledger's planner identity (``ledger_planner_identity``), the only
    identity the stage lets split a requirement. ``records_format`` is the job's
    ``auto_reference_records`` field, written by the store at job creation (round 4, F2): it
    alone selects the legacy reader; a job without it is refused, never read as legacy.
    """

    if records_format not in (AUTO_REFERENCE_RECORDS_LEGACY, AUTO_REFERENCE_RECORDS_CURRENT):
        raise SplitReplayError("a job names the format of its stored auto-reference records")
    strict = records_format == AUTO_REFERENCE_RECORDS_CURRENT
    repair = evidence.mixed_span_repair
    stored, calls = _partition(replies)
    if _sha256(prompt) != ledger.original_prompt_sha256 or evidence.ledger_sha256 != ledger.sha256:
        raise SplitReplayError("a split repair replays against its own prompt and ledger")
    if repair is None:
        if calls:
            raise SplitReplayError("a stored call record needs its recorded split repair")
        if strict and any(_split_class(item) for item in stored):
            raise SplitReplayError("a stored split or re-judge reply needs its recorded repair")
        if strict:
            _replay_first_negation(
                evidence,
                prompt=prompt,
                ledger=ledger,
                stored=stored,
            )
        return
    if limits is None:
        raise SplitReplayError("a split repair replays under the profile's split item bound")
    if evidence.schema_version != AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION:
        if calls:
            raise SplitReplayError("a v1 split repair has no call record")
        if strict:
            raise SplitReplayError("a call-record job records its split repair as v2")
        _replay_v1(
            evidence, prompt=prompt, ledger=ledger, stored=stored, identity=identity, limits=limits
        )
        return
    if (strict or repair.call_records_sha256 is not None) and (
        repair.call_records_sha256 != call_records_digest(calls)
    ):
        raise SplitReplayError("the evidence binds every stored call record")
    if strict:
        _replay_first_negation(
            evidence,
            prompt=prompt,
            ledger=ledger,
            stored=stored,
        )
    if any(item.ledger_sha256 != ledger.sha256 for item in calls):
        raise SplitReplayError("a call record belongs to the evidence's ledger")
    position = {item.id: index for index, item in enumerate(ledger.requirements)}
    ranks = [position.get(item.requirement_id, -1) for item in repair.outcomes]
    if ranks != sorted(set(ranks)) or -1 in ranks:
        raise SplitReplayError("disputed requirements follow the ledger order")
    split_records = [item for item in calls if item.kind == "split"]
    owners = [item.owner for item in split_records]
    if len(set(owners)) != len(owners) or set(owners) != {
        item.requirement_id for item in repair.outcomes
    }:
        raise SplitReplayError("every disputed requirement has exactly one call record")
    _match_replies(
        stored,
        SPLIT_STAGE,
        [
            (item.owner, item.request_sha256, item.reply_sha256)
            for item in split_records
            if item.reply_sha256 is not None
        ],
        lambda item: (item.owner, item.request_sha256, item.sha256),
        call_bound_only=False,
    )
    by_owner = {item.owner: item for item in split_records}
    queries_of: dict[str, tuple[SplitQuery, ...]] = {}
    pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]] = []
    sent = 0
    exhausted = False
    for outcome in repair.outcomes:
        record = by_owner[outcome.requirement_id]
        if exhausted and record.code != SPLIT_BUDGET_EXHAUSTED:
            raise SplitReplayError("no split call follows an exhausted split budget")
        code, queries, refused = _rebuild_outcome(
            outcome,
            record,
            prompt=prompt,
            ledger=ledger,
            stored=stored,
            identity=identity,
            sent=sent,
            limits=limits,
        )
        exhausted = code == SPLIT_BUDGET_EXHAUSTED
        if record.call is not None:
            # Calls are numbered in the order they were sent (ledger order); the evidence's
            # call number and digests are compared with the call record.
            if (
                outcome.split_call != sent
                or len(repair.split_request_sha256s) <= sent
                or len(repair.split_reply_sha256s) <= sent
                or repair.split_request_sha256s[sent] != record.request_sha256
                or repair.split_reply_sha256s[sent] != record.reply_sha256
            ):
                raise SplitReplayError("a split call is the rebuilt call of its parent")
            sent += 1
        elif outcome.split_call is not None:
            raise SplitReplayError("a split call is a sent call of its call record")
        if outcome.split_reply_sha256 != record.reply_sha256:
            raise SplitReplayError("a split outcome names its call record's reply")
        if record.code != code:
            raise SplitReplayError("a call record's outcome is the rebuilt outcome")
        if code is not None and outcome.code != code:
            raise SplitReplayError("a coded outcome is its call record's outcome")
        recorded = tuple((item.start, item.end) for item in outcome.sub_spans)
        if recorded != tuple((query.start, query.end) for query in queries):
            raise SplitReplayError("recorded sub-spans are the stored split reply's sub-spans")
        if tuple((item.start, item.end) for item in outcome.unsupported_sub_spans) != refused:
            raise SplitReplayError("unsupported sub-spans are the stored split reply's")
        queries_of[outcome.requirement_id] = queries
        pending.extend((outcome, number, query) for number, query in enumerate(queries, 1))
    if (
        sent != repair.split_calls
        or len(repair.split_request_sha256s) != sent
        or len(repair.split_reply_sha256s) != sent
    ):
        raise SplitReplayError("every split call is a rebuilt call")
    _replay_rejudge(
        pending,
        [item for item in calls if item.kind == "rejudge"],
        evidence=evidence,
        prompt=prompt,
        ledger=ledger,
        stored=stored,
    )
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


def _has_count_reply_fields(content: str) -> bool:
    try:
        payload = loads_bounded(content, max_depth=MAX_REQUEST_JSON_DEPTH)
    except (ValueError, RecursionError):
        return False
    return isinstance(payload, dict) and COUNT_REPLY_FIELDS.issubset(payload)


def _replay_first_negation(
    evidence: AutoReferenceEvidence,
    *,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
) -> None:
    """Verify first-judgement stored replies and recorded verdicts (R-261)."""

    # Q3: every request-less re-judge-stage reply is a first-judgement reply the evidence
    # names (a duplicate, missing, or extra copy is refused unconditionally).
    first = evidence.negation_judgement
    first_replies = tuple(
        item for item in stored if item.stage == _REJUDGE_STAGE and item.request_sha256 is None
    )
    named = () if first is None else first.reply_sha256s
    if Counter(item.sha256 for item in first_replies) != Counter(named):
        raise SplitReplayError("every stored first-judgement reply is named by the evidence")
    if first is None or not first.verdicts:
        return
    if first.failure is not None or len(first.reply_sha256s) != 1:
        raise SplitReplayError("a judged first-judgement verdict requires one stored reply")
    reply = next((item for item in first_replies if item.sha256 == first.reply_sha256s[0]), None)
    if reply is None:
        raise SplitReplayError("every stored first-judgement reply is named by the evidence")
    prompt_digest = _sha256(prompt)
    position = {
        item.id: index
        for index, item in enumerate(ledger.requirements)
        if item.kind is RequirementKind.ENTITY
    }
    if not all(item.requirement_id in position for item in first.verdicts):
        raise SplitReplayError("every first-judgement verdict names a ledger ENTITY")
    if first.request_sha256 != prompt_digest or prompt_digest != ledger.original_prompt_sha256:
        raise SplitReplayError("a first-judgement reply answers its own prompt")
    ordered = sorted(first.verdicts, key=lambda item: position[item.requirement_id])
    wire_ids = [f"N{index}" for index in range(1, len(ordered) + 1)]
    count_enabled = first.mode == "second_reader" and _has_count_reply_fields(reply.content)
    parsed = parse_negation_verdicts(
        reply.content,
        wire_ids,
        prompt_digest,
        count_enabled=count_enabled,
    )
    if parsed is None:
        raise SplitReplayError("an answered first-judgement call keeps its parsable reply")
    for item, wire_id in zip(ordered, wire_ids, strict=True):
        if item.verdict != parsed[wire_id]:
            raise SplitReplayError("a first-judgement verdict is the stored reply's verdict")


def _split_class(item: StoredReply) -> bool:
    """A stored split reply or call-bound re-judge reply (only a split repair writes one)."""

    return item.stage == SPLIT_STAGE or (
        item.stage == _REJUDGE_STAGE and item.request_sha256 is not None
    )


def _match_replies(
    stored: tuple[StoredReply, ...],
    stage: str,
    expected: list[tuple[str | None, ...]],
    key: Callable[[StoredReply], tuple[str | None, ...]],
    *,
    call_bound_only: bool,
) -> None:
    """Every stored reply of ``stage`` (``call_bound_only``: every one that names its request)
    is the reply of exactly one call record, and every recorded reply is stored."""

    found = Counter(
        key(item)
        for item in stored
        if item.stage == stage and (item.request_sha256 is not None or not call_bound_only)
    )
    if found != Counter(expected):
        raise SplitReplayError("every stored call reply is the reply of its call record")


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


def _renders(prompt: str, span: tuple[int, int], limits: SplitLimits) -> bool:
    try:
        render_split_request(prompt, span, limits)
    except SplitRepairError:
        return False
    return True


def _not_sent_code(
    code: str | None,
    *,
    span: tuple[int, int] | None,
    dependants: bool,
    identity: tuple[str, str] | None,
    prompt: str,
    limits: SplitLimits,
) -> str:
    """The recorded reason a call was never sent, within what the ledger allows (stage order:
    budget, route, identity, unbound parent, dependants, cancellation, unrenderable span)."""

    if code is None:
        raise SplitReplayError("a call never sent records its reason")
    if code in _RUNTIME_NOT_SENT or code == SPLIT_IDENTITY_MISMATCH:
        return code
    if identity is None:
        raise SplitReplayError("a parent without the ledger's planner identity is never split")
    if span is None:
        if code != SPLIT_PARENT_UNBOUND:
            raise SplitReplayError("an unbound parent span is recorded unbound")
        return code
    if dependants:
        if code != SPLIT_DEPENDANTS:
            raise SplitReplayError("a parent with dependants is recorded so")
        return code
    if code == SPLIT_CANCELLED:
        return code
    if code == SPLIT_PARENT_UNBOUND and not _renders(prompt, span, limits):
        return code
    raise SplitReplayError("a call never sent records its reason")


def _rebuild_outcome(
    outcome: AutoMixedSpanOutcome,
    record: AutoReferenceCallRecord,
    *,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
    identity: tuple[str, str] | None,
    sent: int,
    limits: SplitLimits,
) -> tuple[str | None, tuple[SplitQuery, ...], tuple[tuple[int, int], ...]]:
    """One parent's call outcome, its admitted and its refused sub-spans, from its record."""

    span = _parent_span(outcome, ledger)
    dependants = any(outcome.requirement_id in other.depends_on for other in ledger.requirements)
    if record.request_sha256 is None:
        code = _not_sent_code(
            record.code,
            span=span,
            dependants=dependants,
            identity=identity,
            prompt=prompt,
            limits=limits,
        )
        return code, (), ()
    if record.call != sent:
        raise SplitReplayError("split calls are numbered in the order they were sent")
    if identity is None or span is None or dependants:
        raise SplitReplayError("a split call is sent only for a bound parent")
    try:
        request = render_split_request(prompt, span, limits)
    except SplitRepairError:
        raise SplitReplayError("a recorded split request does not render") from None
    if _sha256(request.user_text) != record.request_sha256:
        raise SplitReplayError("a split call record names the request rendered for its parent")
    if record.reply_sha256 is None:
        if record.code not in _NO_REPLY:
            raise SplitReplayError("a split call with no reply records why")
        return record.code, (), ()
    content = next(
        (
            item.content
            for item in stored
            if item.stage == SPLIT_STAGE
            and item.owner == record.owner
            and item.request_sha256 == record.request_sha256
            and item.sha256 == record.reply_sha256
        ),
        None,
    )
    if content is None or record.provider_id is None or record.model_id is None:
        raise SplitReplayError("a split reply is the stored call record of its own parent")
    # A2: the identity the reply itself named, never the expected one.
    reply = SplitReply(content, record.reply_sha256, record.provider_id, record.model_id)
    if not identity_matches(identity, reply):
        return SPLIT_IDENTITY_MISMATCH, (), ()
    try:
        items = bind_split_reply(
            reply, prompt=prompt, span=span, request_sha256=request.request_sha256, limits=limits
        )
    except SplitRepairError as error:
        return error.code, (), ()
    queries, refused = admitted_sub_spans(items, prompt, outcome.requirement_id, limits)
    return (None if queries else SPLIT_NO_KEYWORD), queries, refused


def _replay_rejudge(
    pending: list[tuple[AutoMixedSpanOutcome, int, SplitQuery]],
    records: list[AutoReferenceCallRecord],
    *,
    evidence: AutoReferenceEvidence,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
) -> None:
    """The re-judge call is its call record; every verdict and re-judged outcome is rebuilt."""

    repair = evidence.mixed_span_repair
    assert repair is not None
    if len(records) > 1:
        raise SplitReplayError("one re-judge call keeps one call record")
    if not pending:
        if records or repair.rejudge_calls or repair.rejudge_request_sha256 is not None:
            raise SplitReplayError("a re-judge call needs a rebuilt question")
        _match_replies(
            stored,
            _REJUDGE_STAGE,
            [],
            lambda item: (item.request_sha256, item.sha256),
            call_bound_only=True,
        )
        return
    if not records:
        raise SplitReplayError("a re-judge call has its call record")
    [record] = records
    questions = tuple(
        NegationQuestion(
            requirement_id=split_key(outcome.requirement_id, number),
            text=query.query,
            excerpts=(prompt[query.start : query.end],),
        )
        for outcome, number, query in pending
    )
    request = _sha256(negation_request_text(questions, request_text=prompt, ledger=ledger))
    if record.request_sha256 not in {None, request}:
        raise SplitReplayError("the re-judge request is the rebuilt request")
    kept = () if record.reply_sha256 is None else (record.reply_sha256,)
    if (
        repair.rejudge_calls != 1
        or repair.rejudge_request_sha256 != record.request_sha256
        or tuple(repair.rejudge_reply_sha256s) != kept
    ):
        raise SplitReplayError("the re-judge call is its call record")
    _match_replies(
        stored,
        _REJUDGE_STAGE,
        [(record.request_sha256, item) for item in kept],
        lambda item: (item.request_sha256, item.sha256),
        call_bound_only=True,
    )
    wire_ids = negation_wire_ids(questions)
    answers: dict[str, str] | None = None
    first = evidence.negation_judgement
    # Q2: no profile key names a separate re-judge model, so an answered re-judge is answered
    # by the model that answered the first judgement; another model is recorded as failed.
    if record.code is None and (first is None or record.model_id != first.model):
        raise SplitReplayError("an answered re-judge names the first judgement's model")
    if record.code is None:
        content = next(
            (
                item.content
                for item in stored
                if item.stage == _REJUDGE_STAGE
                and item.request_sha256 == record.request_sha256
                and item.sha256 == record.reply_sha256
            ),
            None,
        )
        answers = (
            None if content is None else parse_negation_verdicts(content, wire_ids, _sha256(prompt))
        )
        if answers is None:
            raise SplitReplayError("an answered re-judge call keeps its parsable reply")
    elif record.code != SPLIT_REJUDGE_FAILED:
        raise SplitReplayError("a re-judge call record is answered or failed")
    affirmed: dict[str, bool] = {}
    for (outcome, number, _), wire_id in zip(pending, wire_ids, strict=True):
        said = None if answers is None else answers.get(wire_id)
        expected = said if said in _CLOSED_VERDICTS else "unknown"
        if outcome.sub_spans[number - 1].verdict != expected:
            raise SplitReplayError("a recorded verdict is the stored re-judge reply's verdict")
        affirmed[outcome.requirement_id] = (
            affirmed.get(outcome.requirement_id, False) or expected == "affirmed"
        )
    for outcome in {item.requirement_id: item for item, _, _ in pending}.values():
        code = (
            SPLIT_REJUDGE_FAILED
            if answers is None
            else None
            if affirmed[outcome.requirement_id]
            else SPLIT_NOT_AFFIRMED
        )
        if outcome.code != code:
            raise SplitReplayError("a re-judged outcome is its re-judge result")


def _replay_v1(
    evidence: AutoReferenceEvidence,
    *,
    prompt: str,
    ledger: RequirementLedger,
    stored: tuple[StoredReply, ...],
    identity: tuple[str, str] | None,
    limits: SplitLimits,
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
            request = render_split_request(prompt, span, limits)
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
                limits=limits,
            )
        except SplitRepairError:
            items = ()
        queries = tuple(
            sorted(
                (query for query in split_queries(items, prompt, limits) if query.supported),
                key=lambda query: query.start,
            )
        )
        recorded = tuple((item.start, item.end) for item in outcome.sub_spans)
        if recorded and recorded != tuple((query.start, query.end) for query in queries):
            raise SplitReplayError("recorded sub-spans are the stored split reply's sub-spans")
        if not recorded and queries and outcome.code != SPLIT_IDENTITY_MISMATCH:
            raise SplitReplayError("a bound split reply's sub-spans are recorded")


__all__ = ["SplitReplayError", "admitted_sub_spans", "replay_split_repair"]
