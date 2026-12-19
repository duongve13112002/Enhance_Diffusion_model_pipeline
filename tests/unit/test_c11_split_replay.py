"""C11 fix round (Codex F1-F4, Gemini P3): the edit-path split repair replays from stored bytes.

R-261. The real ``AutoReferenceStage.run`` with labelled doubles only (planner payload, splitter,
negation judge, knowledge service): no GPU, provider or network call, and no number here is live
inference evidence. The invariant under test: every stored split keyword is replay-verifiable from
the stored prompt bytes alone (subject == prompt[start:end], offsets == the stored split reply's,
verdict == the stored re-judge reply's), and anything else is refused.
"""

from __future__ import annotations

import dataclasses
import functools
import inspect
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import auto_reference_stage as stage_module
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    RegionSelection,
    RequirementStatus,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoExcludedRequirement,
    AutoKeywordOutcome,
    AutoMixedSpanOutcome,
    AutoMixedSpanRepair,
    AutoReferenceEvidence,
    cap_reasons_for,
    split_key,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.config import LanguageFieldsSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.knowledge_auto_bundles import normalize_ingress_text
from image_correction.mixed_span_repair import SplitLimits
from image_correction.observation_audit import EditProposal, ObservationVerdict, assemble_audit_plan
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from tests.support.generation_polarity import stated_ledger
from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
from tests.support.reviewed_fork_profile import required_language_fields
from tests.unit.auto_reference_doubles import NOW, Ref, ScriptedJudge, build_bundle
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import PLANNER, _references, _request, _source
from tests.unit.test_c11_e3_split_repair import IDENTITY, _reply, _SyncSplitter
from tests.unit.test_c11_round2_sub_span_references import C11, C11_SPLIT, _editor_references
from tests.unit.test_correction_negation_judgement import VLM, NegationDouble

# Protocol-bound wire value (a literal here so the reproductions collect at the pre-fix commit).
AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION = "auto-reference-evidence-v2"
BOTH = {"Cô gái": "affirmed", "áo dài đỏ": "affirmed"}
C11_QUERIES = ((1, "Cô gái"), (2, "áo dài đỏ"))
CAT_DOG = "cat dog"
CAT_DOG_SPLIT = [("cat", "entity", "affirmative", -1), ("dog", "entity", "affirmative", -1)]


class _CallSplitter(_SyncSplitter):
    """Labelled double: split call ``k`` returns ``replies[k]`` (one reply per sent call); an
    exception instance there is raised instead (timeout, provider failure)."""

    def __init__(self, replies: list[Any], identity: tuple[str, str] = IDENTITY) -> None:
        super().__init__(None)
        self.replies = replies
        self._identity = identity

    @property
    def identity(self) -> tuple[str, str]:
        return self._identity

    def split(self, request: Any, *, owner_run_id: str, timeout_seconds: float) -> Any:
        self.calls += 1
        reply = self.replies[self.calls - 1]
        if isinstance(reply, BaseException):
            raise reply
        return reply


def records(result: Any) -> tuple[Any, ...]:
    """Every record the stage stores for the replay: the replies and the call records."""

    return (*result.replies, *getattr(result, "calls", ()))


def _replay(records_format: str = "call-v1") -> Any:
    # Imported in the test body so the reproductions collect at the pre-fix commit too.
    from image_correction.auto_reference_split_replay import replay_split_repair

    # The labelled planner identity the harness gives the ledger (``_ledger_identity`` double);
    # the job's record format is what the store stamps on a job this code creates (round 4).
    # A pre-round-4 replay has no format parameter (before/after measurement only).
    if "records_format" not in inspect.signature(replay_split_repair).parameters:
        return functools.partial(replay_split_repair, identity=IDENTITY)
    return functools.partial(
        replay_split_repair,
        identity=IDENTITY,
        records_format=records_format,
        # test-only: the committed profiles' split and stated item bounds
        limits=SplitLimits(64, 64),
    )


def split_run(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    lines: tuple[str, ...],
    items: list[tuple[str, str, str, int]],
    rejudge: dict[str, str],
    answered: tuple[tuple[int, str], ...],
    splits: list[list[tuple[str, str, str, int]]] | None = None,
    rejudge_key: Callable[[int, int, str], str] | None = None,
    repair_max_calls: int | None = None,
    raw_splits: list[Any] | None = None,
    splitter_identity: tuple[str, str] = IDENTITY,
    no_splitter: bool = False,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[Any, Any, str, Service]:
    """Run the real stage; one disputed affirmative ENTITY per line (one prompt segment each).

    Every line is judged ``negated`` as a whole, split by the same labelled reply ``items``
    (bound inside each parent's own span; ``splits`` gives call ``k`` its own items instead) and
    re-judged per sub-span by ``rejudge`` (by object text) or ``rejudge_key`` (by split key and
    object text). The service double answers ``answered`` ((split number, query)) for every
    parent. ``repair_max_calls`` is the split budget (default: one call per line).
    ``raw_splits`` gives call ``k`` a raw reply or an exception to raise; ``splitter_identity``
    is the identity the splitter names; ``no_splitter`` runs with no splitter (route refused).
    """

    root.mkdir(parents=True, exist_ok=True)
    prompt = "\n".join(lines)
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = stated_ledger(
        ledger_from_planner_payload(
            original=original,
            enhanced=None,
            payload=RequirementPlannerPayload.model_validate(
                {
                    "contract_version": "3",
                    "coverage_complete": True,
                    "requirements": [
                        {"segment": index, "kind": "entity", "excerpt": line, "atomic": True}
                        for index, line in enumerate(lines)
                    ],
                }
            ),
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="local",
            attempts=(),
            edit_instruction=False,
            order_verdicts=None,
        )
    )
    ids = [item.id for item in ledger.requirements]

    def answer(item: str) -> str:
        return "negated" if len(double.calls) == 1 else rejudge.get(item, "unknown")

    def by_key(body: dict[str, Any]) -> dict[str, Any]:
        if rejudge_key is None or len(double.calls) == 1:
            return body
        asked = {item["keyword_id"]: item for item in double.calls[-1]["payload"]["keywords"]}
        verdicts = []
        for entry in body["verdicts"]:
            item = asked[entry["keyword_id"]]
            parent, _, number = item["requirement_id"].rpartition(".split")
            verdict = rejudge_key(ids.index(parent), int(number), item["object"])
            verdicts.append({**entry, "verdict": verdict})
        return {**body, "verdicts": verdicts}

    double = NegationDouble(answer=answer, mutate=by_key)
    entries = [
        (
            split_key(parent, number),
            normalize_ingress_text(query, field="keyword"),
            [Ref(f"{parent}-{number}", raw=0.9)],
        )
        for parent in ids
        for number, query in answered
    ]
    # Nothing answered: a never-called service (the bundle double needs one keyword).
    unused = [("req_unused", "unused", [Ref("unused", raw=0.9)])]
    service = Service(
        # The stage states k = 2 (decision 740): the double must echo the same request k.
        build_bundle(entries or unused, job_id="auto-job", ledger_sha256=ledger.sha256, request_k=2)
    )
    fields = LanguageFieldsSettings.model_validate(
        required_language_fields(
            repair_max_calls=len(lines) if repair_max_calls is None else repair_max_calls,
            reader_max_calls=2,
        )
    )
    policy = CorrectionPolicy(max_extra_vlm_calls=len(lines) + 1)
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=tuple(
            ObservationVerdict(RequirementStatus.VIOLATED, ObservationType.VISIBLE, "Seen.")
            for _ in ids
        ),
        proposals={
            index: EditProposal(
                "existing_object",
                "person",
                EditOperationKind.ATTRIBUTE,
                "Correct it.",
                selection=RegionSelection.ONE,
            )
            for index in range(len(ids))
        },
    )
    for index, edit in enumerate(payload["edits"], start=1):
        edit["id"] = f"edit-{index}"
    context = AuditPlanValidationContext(original_prompt=prompt, policy=policy)
    stage = AutoReferenceStage(
        settings=_references(
            negation_judgement=VLM,
            trigger="always",
            frozen_reuse_unproven_negation="refuse",
            # Profile values sized to the run (2 per C11 line), as a deployment would set them.
            max_audit_reference_images=2 * len(lines),
            total_reference_limit=2 * len(lines),
        ),
        planner_settings=PLANNER.model_copy(update={"language_fields": fields}),
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="mismatch"),
        negation_judge=double,
        project_root=root,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=(
            None
            if no_splitter
            else _CallSplitter(raw_splits, splitter_identity)
            if raw_splits is not None
            else _SyncSplitter(_reply(prompt, items))
            if splits is None and splitter_identity == IDENTITY
            else _CallSplitter(
                [_reply(prompt, call) for call in (splits or [items] * len(lines))],
                splitter_identity,
            )
        ),
        model_text_reader=clear_reader(),  # type: ignore[no-untyped-call]
    )
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: dict.fromkeys(ids, "ok"))
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    with reading_job(prompt):
        result = stage.run(
            request=_request(original_prompt=prompt, policy=policy),
            original=original,
            source=_source(root),
            explicit_references=False,
            frozen=None,
            ledger=ledger,
            plan=AuditPlan.validate_payload(payload, context=context),
            context=context,
            model_writer=FIXTURE_WRITER,
            **({} if cancelled is None else {"cancelled": cancelled}),
        )
    return result, ledger, prompt, service


def _c11(root: Path, monkeypatch: pytest.MonkeyPatch, rejudge: dict[str, str] = BOTH) -> Any:
    return split_run(
        root, monkeypatch, lines=(C11,), items=C11_SPLIT, rejudge=rejudge, answered=C11_QUERIES
    )


def _sent(evidence: Any) -> list[tuple[str, str | None]]:
    return [
        (item.requirement_id, item.subject)
        for item in evidence.keywords
        if item.decision == "reference_edit"
    ]


def _keyword(document: dict[str, Any], index: int, **update: Any) -> dict[str, Any]:
    keywords = [dict(item) for item in document["keywords"]]
    keywords[index].update(update)
    return {**document, "keywords": keywords}


def _sub_span(document: dict[str, Any], index: int, **update: Any) -> dict[str, Any]:
    repair = dict(document["mixed_span_repair"])
    outcome = dict(repair["outcomes"][0])
    spans = [dict(item) for item in outcome["sub_spans"]]
    spans[index].update(update)
    repair["outcomes"] = [{**outcome, "sub_spans": spans}, *repair["outcomes"][1:]]
    return {**document, "mixed_span_repair": repair}


def _refused(document: dict[str, Any], prompt: str, ledger: Any, replies: Any) -> bool:
    """Refused by the evidence model (shape) or by the replay of the stored bytes."""

    try:
        evidence = AutoReferenceEvidence.model_validate(document)
    except ValidationError:
        return True
    try:
        _replay()(evidence, prompt=prompt, ledger=ledger, replies=replies)
    except ValueError:
        return True
    return False


def test_f1_a_same_length_negated_subject_or_moved_offsets_never_replay(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, prompt, _ = _c11(project_tmp, monkeypatch)
    document = result.evidence.model_dump(mode="json")
    replies = records(result)
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=replies)
    negated = prompt.index("nón lá")
    parent = ledger.requirements[0].id
    assert len("nón lá") == len("Cô gái") == len("áo dài")  # the Codex same-length forgery
    rows = {
        # Codex F1 (a): the negated phrase in place of an equally long affirmed subject.
        "same_length_subject": _keyword(document, 0, subject="nón lá"),
        # Codex F1 (b): offsets moved onto the negated phrase, plan and receipt intact.
        "moved_offsets": _keyword(
            _sub_span(document, 1, start=negated, end=negated + 6), 1, subject="nón lá"
        ),
        "casefold": _keyword(document, 0, subject="cô gái"),
        "nfd": _keyword(document, 0, subject=unicodedata.normalize("NFD", "Cô gái")),
        "swapped_numbers": _keyword(
            _keyword(document, 0, requirement_id=split_key(parent, 2), subject="áo dài"),
            1,
            requirement_id=split_key(parent, 1),
            subject="Cô gái",
        ),
        "query": _keyword(document, 1, query="nón lá"),
        "stated_attributes": _keyword(document, 1, stated_attributes=["xanh"]),
    }
    refused = {name: _refused(row, prompt, ledger, replies) for name, row in rows.items()}
    assert refused == dict.fromkeys(rows, True)
    # The stored bytes are required: without the split reply or the re-judge reply nothing binds.
    for stage in ("requirement_split_span", "negation_judgement"):
        # The call records stay: only the reply bytes are missing.
        kept = tuple(item for item in replies if getattr(item, "stage", None) != stage)
        assert _refused(document, prompt, ledger, kept), stage


def test_f1_a_forged_affirmed_verdict_never_replays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The re-judge negated ``Cô gái``; forging it affirmed with its keyword is refused.
    rejudge = {"Cô gái": "negated", "áo dài đỏ": "affirmed"}
    result, ledger, prompt, _ = _c11(project_tmp, monkeypatch, rejudge)
    document = result.evidence.model_dump(mode="json")
    parent = ledger.requirements[0].id
    [kept] = document["keywords"]
    forged_keyword = {
        **kept,
        "requirement_id": split_key(parent, 1),
        "subject": "Cô gái",
        "query": "Cô gái",
        "stated_attributes": [],
    }
    keywords = [
        {**forged_keyword, "keyword_id": "K1"},
        {**kept, "keyword_id": "K2"},
    ]
    forged = _sub_span({**document, "keywords": keywords}, 0, verdict="affirmed")
    assert _refused(forged, prompt, ledger, records(result))


def _admitted_bindings(
    result: Any, ledger: Any, prompt: str, service: Service, document: Any
) -> int:
    """Editor bindings of ``document`` after replay (0 when the replay refuses it)."""

    evidence = AutoReferenceEvidence.model_validate(document)
    try:
        _replay()(evidence, prompt=prompt, ledger=ledger, replies=records(result))
    except ValueError:
        return 0
    forged = dataclasses.replace(result, evidence=evidence)
    _, bound = _editor_references(forged, service)
    return len(bound) if isinstance(bound, tuple) else 0


def test_f2_two_parents_with_equal_text_each_bind_their_own_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Codex F2: equal parent text gives byte-identical split requests and replies; before this
    # fix the reply-digest uniqueness check refused the whole repair (0 references).
    result, ledger, prompt, service = split_run(
        project_tmp,
        monkeypatch,
        lines=(C11, C11),
        items=C11_SPLIT,
        rejudge=BOTH,
        answered=C11_QUERIES,
    )
    evidence = result.evidence
    first, second = (item.id for item in ledger.requirements)
    assert _sent(evidence) == [
        (split_key(first, 1), "Cô gái"),
        (split_key(first, 2), "áo dài"),
        (split_key(second, 1), "Cô gái"),
        (split_key(second, 2), "áo dài"),
    ]
    repair = evidence.mixed_span_repair
    assert evidence.schema_version == AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION
    assert [item.split_call for item in repair.outcomes] == [0, 1]
    assert repair.split_reply_sha256s[0] == repair.split_reply_sha256s[1]
    assert repair.split_request_sha256s[0] == repair.split_request_sha256s[1]
    _replay()(evidence, prompt=prompt, ledger=ledger, replies=records(result))
    document = evidence.model_dump(mode="json")
    assert _admitted_bindings(result, ledger, prompt, service, document) == 4
    # Siblings: one call named by both parents, or a call named by none, is refused.
    outcomes = [dict(item) for item in document["mixed_span_repair"]["outcomes"]]
    for calls in ((0, 0), (1, 1), (0, None)):
        rows = [{**item, "split_call": call} for item, call in zip(outcomes, calls, strict=True)]
        if calls[1] is None:
            rows[1] = {**rows[1], "split_reply_sha256": None}
        forged = {
            **document,
            "mixed_span_repair": {**document["mixed_span_repair"], "outcomes": rows},
        }
        with pytest.raises(ValidationError):
            AutoReferenceEvidence.model_validate(forged)
    # The second sub-span of the second parent sits in the second line: offsets bind per call.
    second_spans = repair.outcomes[1].sub_spans
    assert prompt[second_spans[0].start : second_spans[0].end] == "Cô gái"
    assert second_spans[0].start > len(C11)


def test_f2_cat_dog_twice_admits_all_four(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(CAT_DOG, CAT_DOG),
        items=CAT_DOG_SPLIT,
        rejudge={"cat": "affirmed", "dog": "affirmed"},
        answered=((1, "cat"), (2, "dog")),
    )
    assert [subject for _, subject in _sent(result.evidence)] == ["cat", "dog", "cat", "dog"]
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))


def _v1(document: dict[str, Any]) -> dict[str, Any]:
    """The base 63789d52 shape: no per-call field, no re-judge request digest."""

    repair = {
        key: value
        for key, value in document["mixed_span_repair"].items()
        if key not in {"rejudge_request_sha256", "call_records_sha256"}
    }
    repair["outcomes"] = [
        {key: value for key, value in item.items() if key != "split_call"}
        for item in repair["outcomes"]
    ]
    return {
        **document,
        "schema_version": AUTO_REFERENCE_EVIDENCE_VERSION,
        "mixed_span_repair": repair,
    }


def test_f3_base_v1_evidence_still_validates_and_a_repaired_one_never_replays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rejudge = {"Cô gái": "negated", "áo dài đỏ": "affirmed"}
    result, ledger, prompt, _ = _c11(project_tmp, monkeypatch, rejudge)
    document = result.evidence.model_dump(mode="json")
    parent = ledger.requirements[0].id
    # Base v1 (a): the single repaired keyword keyed by its parent, no sub-span fields.
    [keyword] = document["keywords"]
    base_keyword = {
        key: value
        for key, value in keyword.items()
        if key not in {"ledger_requirement_id", "subject"}
    }
    single = _v1({**document, "keywords": [{**base_keyword, "requirement_id": parent}]})
    evidence = AutoReferenceEvidence.model_validate(single)
    # Q2 (fix round 2): the base shape still validates, but no v1 record binds its re-judge to
    # its questions, so the replay refuses the admitted keyword (old evidence never reauthorized).
    # A v1 job stored no call record (old records still read: only the replies). A v1 job is
    # a job the store stamped ``legacy`` (round 4): only that field selects the v1 reader.
    with pytest.raises(ValueError, match="v1 split repair cannot bind"):
        _replay("legacy")(evidence, prompt=prompt, ledger=ledger, replies=result.replies)
    # A v1 evidence next to call records is a downgrade of v2 evidence: refused.
    with pytest.raises(ValueError, match="v1 split repair has no call record"):
        _replay("legacy")(evidence, prompt=prompt, ledger=ledger, replies=records(result))
    # Under the current format, v1 repair evidence is refused whatever the records (F2).
    with pytest.raises(ValueError, match="records its split repair as v2"):
        _replay()(evidence, prompt=prompt, ledger=ledger, replies=result.replies)
    # Base v1 (b): several affirmed sub-spans stay excluded under ``split_several_affirmed``.
    both, _, _, _ = _c11(project_tmp / "both", monkeypatch)
    several = both.evidence.model_dump(mode="json")
    repair = dict(several["mixed_span_repair"])
    repair["outcomes"] = [{**repair["outcomes"][0], "code": "split_several_affirmed"}]
    excluded = [AutoExcludedRequirement(requirement_id=parent, reason="negated")]
    several = {
        **several,
        "keywords": [],
        "excluded": [item.model_dump(mode="json") for item in excluded],
        "plan_synthesis": None,
        "cap_reasons": list(cap_reasons_for((), retrieval_failure=None, excluded=excluded)),
        "bundle_id": None,
        "bundle_sha256": None,
        "threshold_set_digest": None,
        "request_sha256": None,
        "audit_calls": 0,
        "audit_response_sha256s": [],
        "audit_template_sha256": None,
        "model_text_reading": None,
        "mixed_span_repair": repair,
    }
    AutoReferenceEvidence.model_validate(_v1(several))
    # Version rules: each shape is refused under the other version.
    head = result.evidence.model_dump(mode="json")
    refused = {
        "v1_with_sub_span_keyword": {**_v1(head), "keywords": head["keywords"]},
        # One affirmed sub-span (a valid v1 repair) but a v2 sub-span keyword: only the v1
        # reader's own rule refuses it.
        "v1_single_with_sub_span_keyword": _v1(document),
        "v1_with_split_call": {**head, "schema_version": AUTO_REFERENCE_EVIDENCE_VERSION},
        "v2_without_repair": {**head, "mixed_span_repair": None},
        "v2_coded_with_affirmed": {
            **_v1(several),
            "schema_version": AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION,
        },
        "v2_without_calls": {**_v1(head), "schema_version": AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION},
    }
    for name, row in refused.items():
        with pytest.raises(ValidationError):
            AutoReferenceEvidence.model_validate(row)
        assert name


def test_f3_unrepaired_evidence_stays_v1(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _, _, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(CAT_DOG,),
        items=CAT_DOG_SPLIT,
        rejudge={},
        answered=(),
    )
    # The re-judge leaves both ``unknown``: the repair is recorded (v2), nothing is admitted.
    assert result.evidence.schema_version == AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION
    assert _sent(result.evidence) == []
    no_repair = {**result.evidence.model_dump(mode="json"), "mixed_span_repair": None}
    no_repair["schema_version"] = AUTO_REFERENCE_EVIDENCE_VERSION
    assert AutoReferenceEvidence.model_validate(no_repair).schema_version == (
        AUTO_REFERENCE_EVIDENCE_VERSION
    )


@pytest.mark.parametrize(
    "subject",
    ["a" * 1_025, "á" * 1_025, "mèo" + " " * 1_030 + "đen"],
    ids=["ascii_1025", "accented_1025", "raw_longer_than_query"],
)
def test_f4_a_long_sub_span_subject_builds_its_evidence(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, subject: str
) -> None:
    line = f"{subject}, không đội nón lá"
    items = [
        (subject, "entity", "affirmative", -1),
        ("không đội", "other", "negative", -1),
        ("nón lá", "entity", "negative", -1),
    ]
    query = " ".join(subject.split())
    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(line,),
        items=items,
        rejudge={query: "affirmed"},
        answered=(),
    )
    [keyword] = result.evidence.keywords
    assert keyword.subject == subject and len(subject) > 1_024
    assert keyword.decision != "reference_edit"  # the editor's own subject limit still applies
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))
    from image_correction import auto_reference_evidence

    # The subject is a slice of the admitted prompt; neither record holds a source width.
    assert not hasattr(auto_reference_evidence, "MAX_SUB_SPAN_SUBJECT_CHARACTERS")
    for model, name in (
        (CorrectionRequest, "original_prompt"),
        (type(keyword), "subject"),
    ):
        assert not any(
            getattr(meta, "max_length", None) for meta in model.model_fields[name].metadata
        )


BASE_KEYWORD = {
    "keyword_id": "K1",
    "requirement_id": "req_a",
    "query": "hat",
    "resolution": "no_match_above_threshold",
    "audit_verdict": "not_audited",
    "decision": "no_reference",
    "decision_reason": "no_match_above_threshold",
}


def test_p3_split_shaped_ids_are_never_ledger_ids() -> None:
    refused = [
        lambda: AutoKeywordOutcome.model_validate(
            {**BASE_KEYWORD, "requirement_id": "req_a.split1"}
        ),
        lambda: AutoKeywordOutcome.model_validate(
            {
                **BASE_KEYWORD,
                "requirement_id": "req_a.split1.split1",
                "ledger_requirement_id": "req_a.split1",
                "subject": "hat",
            }
        ),
        lambda: AutoExcludedRequirement(requirement_id="req_a.split12", reason="negated"),
        lambda: AutoMixedSpanOutcome(
            requirement_id="req_a.split2",
            code="split_not_affirmed",
            parent_start=None,
            parent_end=None,
            split_reply_sha256=None,
        ),
    ]
    for build in refused:
        with pytest.raises(ValidationError):
            build()
    # Not split-shaped (no canonical split number): ordinary ids stay ledger ids.
    for name in ("req_a.splitter", "req_a.split0", "req_a.split01", "req_a"):
        AutoKeywordOutcome.model_validate({**BASE_KEYWORD, "requirement_id": name})


def test_f1_the_authorization_reload_replays_the_split_repair(tmp_path: Path) -> None:
    """The durable reload (``_stored_review_binding``) refuses a repair its bytes cannot replay.

    The forged repair is shape-valid v2 evidence that the gate accepts (it reads no repair), so
    only the replay at the authorization site can refuse it: its split call has no stored
    reply and its parent span is not the ledger's.
    """

    from tests.unit.test_auto_reference_execution import (
        AutoReferenceRevokedError,
        ReviewedAuthorizationError,
        Stored,
        _support,
    )

    def forge(evidence: AutoReferenceEvidence) -> AutoReferenceEvidence:
        repair = AutoMixedSpanRepair(
            template_id="requirement_split_span_v01",
            template_sha256="a" * 64,
            split_calls=1,
            split_request_sha256s=("0" * 64,),
            split_reply_sha256s=("1" * 64,),
            rejudge_calls=0,
            rejudge_reply_sha256s=(),
            outcomes=(
                AutoMixedSpanOutcome(
                    requirement_id="q-disputed",
                    code="split_not_affirmed",
                    parent_start=0,
                    parent_end=1,
                    split_reply_sha256="1" * 64,
                    split_call=0,
                ),
            ),
        )
        return AutoReferenceEvidence.model_validate(
            {
                **evidence.model_dump(mode="python"),
                "schema_version": AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION,
                "mixed_span_repair": repair,
            }
        )

    genuine = Stored(tmp_path / "genuine", _support())
    assert genuine.registry.auto_reference_material(genuine.authorization) is not None
    with pytest.raises((ReviewedAuthorizationError, AutoReferenceRevokedError)):
        stored = Stored(tmp_path / "forged", _support(), forge=forge)
        stored.registry.auto_reference_material(stored.authorization)


def test_f1_the_authorization_reload_takes_the_profile_split_bound(monkeypatch, tmp_path: Path):
    """The reload passes the profile's split bound to the replay, never a source constant.

    The registry is built through its public constructor from a profile resolved with
    ``mixed_span_repair_max_split_items: 2`` (the fixture's value is 64), over the same store as
    the stored authorization. Nothing private is patched; only the replay is wrapped to record
    its ``limits`` argument and still runs for real.
    """

    import image_correction.auto_reference_split_replay as split_replay
    from image_correction.audit_plan import EditOperationKind
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.mixed_span_repair import SplitLimits
    from image_correction.reviewed_authorizations import (
        ReviewedExecutionRegistry,
        runtime_config_sha256,
    )
    from tests.support.generation_polarity import with_edit_judge, with_test_authority
    from tests.support.model_text import enable_fixture_reader
    from tests.support.vlm_backend_profiles import bind_used_roles
    from tests.unit.auto_reference_placement_fixture import addition_fixture, addition_profile_data
    from tests.unit.test_auto_reference_execution import NOW, Stored, _support

    seen: list[SplitLimits | None] = []
    original = split_replay.replay_split_repair

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["limits"])
        return original(*args, **kwargs)

    monkeypatch.setattr(split_replay, "replay_split_repair", spy)
    # REPLACE, not ADD: an ADD job binds a placement proposal to the profile hash, so a profile
    # with another bound is (correctly) refused as a changed binding. A mismatch verdict is the
    # one a REPLACE reference edit may carry (an "absent" verdict allows only ADD).
    stored = Stored(tmp_path / "bound", _support(EditOperationKind.REPLACE), verdict="mismatch")
    root = Path(__file__).resolve().parents[2]
    data = bind_used_roles(
        with_test_authority(
            with_edit_judge(
                enable_fixture_reader(addition_profile_data(addition_fixture()[0].proposal, root))
            )
        )
    )
    # Only the split bound differs from the fixture's profile: with the key at 64 this rebuild
    # has the fixture's exact config hash (measured), so the override is the sole variable.
    assert runtime_config_sha256(
        resolve_runtime_settings(RuntimeSettings.model_validate(data), root)
    ) == runtime_config_sha256(addition_fixture()[1])
    data["requirement_planner"]["language_fields"]["mixed_span_repair_max_split_items"] = 2
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), root)
    registry = ReviewedExecutionRegistry(
        stored.store,
        config_sha256=stored.authorization.config_sha256,
        now=lambda: NOW,
        resolved=resolved,
    )
    assert registry.auto_reference_material(stored.authorization) is not None
    assert seen == [SplitLimits(2, 64)]


MUTATIONS = (
    "subject_other_slice",
    "subject_casefold",
    "subject_nfd",
    "offset_shift",
    "verdict_flip",
    "number_swap",
    "query",
    "split_reply_digest",
    "request_digest",
)


def _mutate(
    document: dict[str, Any], prompt: str, name: str, index: int, shift: int
) -> dict[str, Any]:
    keywords = [item for item in document["keywords"] if item.get("ledger_requirement_id")]
    keyword_index = document["keywords"].index(keywords[index % len(keywords)])
    keyword = document["keywords"][keyword_index]
    width = len(keyword["subject"])
    if name == "subject_other_slice":
        start = shift % (len(prompt) - width + 1)
        return _keyword(document, keyword_index, subject=prompt[start : start + width])
    if name == "subject_casefold":
        return _keyword(document, keyword_index, subject=keyword["subject"].casefold())
    if name == "subject_nfd":
        return _keyword(
            document, keyword_index, subject=unicodedata.normalize("NFD", keyword["subject"])
        )
    if name == "offset_shift":
        span = document["mixed_span_repair"]["outcomes"][0]["sub_spans"][index % 2]
        delta = shift % 5 + 1
        return _sub_span(document, index % 2, start=span["start"] + delta, end=span["end"] + delta)
    if name == "verdict_flip":
        return _sub_span(document, index % 2, verdict="negated")
    if name == "number_swap":
        other = split_key(keyword["ledger_requirement_id"], 3 - int(keyword["requirement_id"][-1]))
        return _keyword(document, keyword_index, requirement_id=other)
    if name == "query":
        return _keyword(document, keyword_index, query=prompt[shift % len(prompt) :][:8] or "x")
    repair = dict(document["mixed_span_repair"])
    if name == "split_reply_digest":
        digest = "0" * 64
        repair["split_reply_sha256s"] = [digest]
        repair["outcomes"] = [{**repair["outcomes"][0], "split_reply_sha256": digest}]
    else:
        repair["split_request_sha256s"] = ["1" * 64]
    return {**document, "mixed_span_repair": repair}


def test_property_every_stored_split_keyword_replays_and_every_mutation_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hypothesis property of the replay invariant (``ci`` profile: derandomized).

    The genuine evidence of each prompt form replays; every effective single mutation of a
    subject, offset, verdict, split number, query or digest is refused.
    """

    nfd = unicodedata.normalize("NFD", C11)
    nfd_items = [(unicodedata.normalize("NFD", q), k, p, o) for q, k, p, o in C11_SPLIT]
    runs = [
        _c11(project_tmp / "nfc", monkeypatch),
        split_run(
            project_tmp / "nfd",
            monkeypatch,
            lines=(nfd,),
            items=nfd_items,
            rejudge={unicodedata.normalize("NFC", q): v for q, v in BOTH.items()},
            answered=C11_QUERIES,
        ),
        split_run(
            project_tmp / "cat",
            monkeypatch,
            lines=(CAT_DOG,),
            items=CAT_DOG_SPLIT,
            rejudge={"cat": "affirmed", "dog": "affirmed"},
            answered=((1, "cat"), (2, "dog")),
        ),
    ]
    for result, ledger, prompt, _ in runs:
        assert len([item for item in result.evidence.keywords if item.subject]) == 2
        _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))

    @settings(max_examples=60)
    @given(
        run=st.sampled_from(range(len(runs))),
        name=st.sampled_from(MUTATIONS),
        index=st.integers(0, 1),
        shift=st.integers(0, 200),
    )
    def check(run: int, name: str, index: int, shift: int) -> None:
        result, ledger, prompt, _ = runs[run]
        document = result.evidence.model_dump(mode="json")
        mutated = _mutate(document, prompt, name, index, shift)
        if mutated == document:
            return  # not an effective mutation (e.g. the same slice drawn again)
        assert _refused(mutated, prompt, ledger, records(result)), name

    check()
