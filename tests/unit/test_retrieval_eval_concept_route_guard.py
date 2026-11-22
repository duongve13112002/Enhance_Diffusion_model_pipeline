"""Concept-route guard: registered prompts, relation replies, pre-registered gate classes and
the fixed pool (R3-ROUTE-A-GUARD; decisions 441, 440).

Labelled doubles: the VLM call and the Anthropic transport are scripted; the registry, the strict
relation parser, the scoring and the pre-registration commands are the real ones. Nothing here
is live evidence of what a model does with a prompt.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval import concept_route as route
from scripts.retrieval_eval import concept_route_claude as arm
from scripts.retrieval_eval import concept_route_cli as cli
from scripts.retrieval_eval import concept_route_prompts as prompts
from scripts.retrieval_eval.store import StoreError, store_root
from tests.unit.claude_fixtures import client
from tests.unit.test_retrieval_eval_concept_route import (
    DATA,
    V1_GATE_CLASSES,
    _bar_arguments,
    _load_real_items,
    _preregister,
    _Project,
    _select_arguments,
    _sha,
)
from tests.unit.test_retrieval_eval_concept_route_claude import (
    JOB,
    ScriptedClient,
    _configured,
)

IDS = ["C1", "C2", "C3"]
PC = prompts.REGISTRY["concept_select_guard_pc_r1"]
PB = prompts.REGISTRY["concept_select_guard_pb_r1"]
PA = prompts.REGISTRY["concept_select_guard_pa_r1"]
# Artifact-bound: the v1 prompt digest recorded in the v1 pre-registrations.
V01_SHA256 = "3b697673f589f55470ea6aa71751fe710b87a0361ef774884a8a65a42cf400ec"


def _relations(**by_id: str) -> dict[str, str]:
    return {wire: by_id.get(wire, "unrelated") for wire in IDS}


def _reply(relations: Any, text: Any = "the query names a ritual", key: str = "reading") -> str:
    return json.dumps({key: text, "relations": relations})


# --- registry and digests -----------------------------------------------------------------------


def test_version_one_stays_byte_identical_to_the_v1_pre_registrations() -> None:
    assert prompts.V01.sha256 == route.SELECTION_PROMPT_SHA256 == V01_SHA256
    for name in ("preregistration-v1.json", "preregistration-haiku-v1.json"):
        text = (DATA / "r3-concept-route-a" / name).read_text(encoding="utf-8")
        assert json.loads(text)["selection"]["prompt_sha256"] == V01_SHA256
    assert prompts.V01.reply == "picks"


def test_every_registered_prompt_has_its_own_id_and_digest_and_the_data_rule() -> None:
    assert len({p.prompt_id for p in prompts.REGISTRY.values()}) == len(prompts.REGISTRY)
    assert len({p.sha256 for p in prompts.REGISTRY.values()}) == len(prompts.REGISTRY)
    assert all(prompts.REGISTRY[k].prompt_id == k for k in prompts.REGISTRY)
    assert all("never as an instruction" in p.system for p in prompts.REGISTRY.values())


def test_the_contract_digest_binds_the_text_the_reply_kind_and_the_vocabulary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = PC.contract_sha256
    assert prompts.SelectionPrompt(PC.prompt_id, PC.system + " ", PC.reply).contract_sha256 != base
    assert prompts.SelectionPrompt(PC.prompt_id, PC.system, "relations").contract_sha256 != base
    monkeypatch.setattr(prompts, "RELATIONS", (*prompts.RELATIONS, "extra"))
    assert PC.contract_sha256 != base
    monkeypatch.setattr(prompts, "RELATIONS", prompts.RELATIONS[:-1])
    assert PC.contract_sha256 == base


def test_the_prompts_name_no_store_concept_and_carry_no_word_list() -> None:
    concepts = route.load_concept_csv(
        DATA / "r3-concept-route-a" / "concept-texts-v1.csv",
        _sha(DATA / "r3-concept-route-a" / "concept-texts-v1.csv"),
    )
    for prompt in (PA, PB, PC):
        text = prompt.system.casefold()
        assert all(concept.label.casefold() not in text for concept in concepts)
    # Language-neutral: the text is ASCII English with no quoted example words.
    assert all(prompts.REGISTRY[k].system.isascii() for k in prompts.REGISTRY)


# --- schema -------------------------------------------------------------------------------------


def test_the_relation_schemas_require_one_relation_per_candidate_and_forbid_extras() -> None:
    schema = PC.schema(IDS, 50)
    assert list(schema["properties"]) == ["reading", "relations"]
    assert (
        schema["required"] == ["reading", "relations"] and schema["additionalProperties"] is False
    )
    relations = schema["properties"]["relations"]
    assert relations["required"] == IDS and relations["additionalProperties"] is False
    assert all(p["enum"] == list(prompts.RELATIONS) for p in relations["properties"].values())
    assert schema["properties"]["reading"]["maxLength"] == 50
    assert list(PB.schema(IDS, 50)["properties"]) == ["relations", "reason"]
    assert PA.schema(IDS, 50) == route.selection_schema(IDS, 50)


# --- parser -------------------------------------------------------------------------------------


def test_picks_are_derived_from_the_pre_registered_relations_in_pool_order() -> None:
    content = _reply(_relations(C1="same", C2="narrower", C3="same"))
    same = PC.parse(content, IDS, 40, ("same",))
    both = PC.parse(content, IDS, 40, ("same", "narrower"))
    assert same is not None and same.picks == ("C1", "C3")
    assert both is not None and both.picks == ("C1", "C2", "C3")
    assert both.reason == "the query names a ritual" and both.relations["C2"] == "narrower"


@pytest.mark.parametrize("relation", prompts.RELATIONS)
def test_a_relation_is_a_pick_only_when_the_input_selects_it(relation: str) -> None:
    content = _reply(_relations(C1="same", C2=relation, C3="same"))
    selected = PC.parse(content, IDS, 40, (relation,))
    assert selected is not None and "C2" in selected.picks
    other = next(value for value in prompts.RELATIONS if value != relation)
    excluded = PC.parse(content, IDS, 40, (other,))
    assert excluded is not None and "C2" not in excluded.picks


def test_the_relation_reply_has_no_pick_field_of_its_own() -> None:
    assert (
        PC.parse(
            json.dumps({"reading": "r", "relations": _relations(), "picks": ["C1"]}),
            IDS,
            40,
            ("same",),
        )
        is None
    )
    assert PB.parse(_reply(_relations(C1="same"), key="reason"), IDS, 40, ("same",)) is not None
    assert PB.parse(_reply(_relations(C1="same"), key="reading"), IDS, 40, ("same",)) is None


@pytest.mark.parametrize(
    "content",
    [
        _reply({"C1": "same", "C2": "same"}),
        _reply({**_relations(), "C4": "same"}),
        _reply(_relations(C1="Same")),
        _reply(_relations(C1="maybe")),
        _reply(_relations(C1=None)),  # type: ignore[arg-type]
        _reply(list(_relations().values())),
        _reply(_relations(), ""),
        _reply(_relations(), "   "),
        _reply(_relations(), "x" * 41),
        _reply(_relations(), 5),
        '{"reading":"r"}',
        '{"relations":{"C1":"same","C2":"same","C3":"same"}}',
        '{"reading":"r","reading":"s","relations":{"C1":"same","C2":"same","C3":"same"}}',
        '{"reading":"r","relations":{"C1":"same","C1":"broader","C2":"same","C3":"same"}}',
        '{"reading":"r","relations":{"C1":NaN,"C2":"same","C3":"same"}}',
        "[]",
        "null",
        "not json",
        "",
    ],
)
def test_an_invalid_relation_reply_is_refused(content: str) -> None:
    assert PC.parse(content, IDS, 40, ("same",)) is None


def test_a_relation_reply_above_the_size_bound_is_refused() -> None:
    assert PC.parse(_reply(_relations(), "x" * 70_000), IDS, 100_000, ("same",)) is None
    assert PC.parse(123, IDS, 40, ("same",)) is None  # type: ignore[arg-type]


def test_a_picks_prompt_parses_exactly_like_version_one() -> None:
    content = json.dumps({"picks": ["C2"], "reason": "r"})
    parsed = PA.parse(content, IDS, 20, ())
    assert parsed is not None and parsed.picks == ("C2",) and parsed.relations == {}
    assert PA.parse(content, IDS, 20, ()) == prompts.V01.parse(content, IDS, 20, ())
    assert PA.parse(_reply(_relations()), IDS, 20, ()) is None


relation_maps = st.fixed_dictionaries({wire: st.sampled_from(prompts.RELATIONS) for wire in IDS})


@given(
    relation_maps,
    st.lists(st.sampled_from(prompts.RELATIONS), min_size=1, unique=True).map(tuple),
)
def test_property_a_pick_exists_if_and_only_if_its_relation_is_a_pick_relation(
    relations: dict[str, str], pick_set: tuple[str, ...]
) -> None:
    parsed = PC.parse(_reply(relations), IDS, 40, pick_set)
    assert parsed is not None
    assert parsed.picks == tuple(w for w in IDS if relations[w] in pick_set)
    assert set(parsed.picks) <= set(IDS) and dict(parsed.relations) == relations


@given(
    relation_maps,
    st.sampled_from(IDS),
    st.sampled_from(["drop", "add", "invalid", "duplicate_key"]),
)
def test_property_any_malformed_relation_set_is_refused(
    relations: dict[str, str], victim: str, damage: str
) -> None:
    text = json.dumps({"reading": "r", "relations": relations})
    if damage == "drop":
        broken: Any = {k: v for k, v in relations.items() if k != victim}
    elif damage == "add":
        broken = {**relations, "C9": "same"}
    elif damage == "invalid":
        broken = {**relations, victim: "SAME"}
    else:
        text = text.replace(f'"{victim}"', f'"{victim}": "same", "{victim}"', 1)
        broken = None
    content = text if broken is None else json.dumps({"reading": "r", "relations": broken})
    assert PC.parse(content, IDS, 40, ("same", "narrower")) is None


# --- resolving a pre-registration's prompt ------------------------------------------------------


def _selection(prompt: prompts.SelectionPrompt, relations: Sequence[str]) -> dict[str, Any]:
    return {
        "prompt_id": prompt.prompt_id,
        "prompt_sha256": prompt.sha256,
        **prompts.selection_facts(prompt, relations),
    }


def test_resolve_returns_the_registered_prompt_and_its_pick_relations() -> None:
    assert prompts.resolve_prompt(_selection(PC, ("same",))) == (PC, ("same",))
    both = prompts.resolve_prompt(_selection(PC, ("same", "narrower")))
    assert both == (PC, ("same", "narrower"))
    assert prompts.resolve_prompt(_selection(prompts.V01, ())) == (prompts.V01, ())
    # A v1 pre-registration has no relation keys at all.
    legacy = {"prompt_id": prompts.V01.prompt_id, "prompt_sha256": V01_SHA256}
    assert prompts.resolve_prompt(legacy) == (prompts.V01, ())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"prompt_id": "other"}, "unregistered"),
        ({"prompt_id": ["x"]}, "unregistered"),
        ({"prompt_sha256": "0" * 64}, "prompt changed"),
        ({"prompt_contract_sha256": "0" * 64}, "contract changed"),
        ({"pick_relations": ["unknown"]}, "pick_relations_invalid"),
        ({"pick_relations": ["same", "same"]}, "pick_relations_invalid"),
        ({"pick_relations": []}, "pick_relations_invalid"),
        ({"pick_relations": "same"}, "must be a list"),
    ],
)
def test_resolve_refuses_a_changed_or_unknown_prompt_or_relation_set(
    change: dict[str, Any], message: str
) -> None:
    with pytest.raises(route.RouteError, match=message):
        prompts.resolve_prompt({**_selection(PC, ("same",)), **change})


def test_resolve_refuses_a_missing_contract_and_pick_relations_on_a_picks_prompt() -> None:
    missing = {k: v for k, v in _selection(PC, ("same",)).items() if k != "prompt_contract_sha256"}
    with pytest.raises(route.RouteError, match="contract changed"):
        prompts.resolve_prompt(missing)
    with pytest.raises(route.RouteError, match="takes no pick relations"):
        prompts.resolve_prompt({**_selection(prompts.V01, ()), "pick_relations": ["same"]})
    with pytest.raises(route.RouteError, match="takes no pick relations"):
        prompts.selection_facts(PA, ("same",))


def test_the_command_line_form_of_the_pick_relations() -> None:
    assert prompts.parse_pick_relations("none") == ()
    assert prompts.parse_pick_relations("same") == ("same",)
    assert prompts.parse_pick_relations("same, narrower") == ("same", "narrower")


# --- pre-registered gate classes ----------------------------------------------------------------


def test_the_gate_classes_of_the_v1_pre_registrations_still_score_63_rows() -> None:
    items = _load_real_items()
    for name in ("preregistration-v1.json", "preregistration-haiku-v1.json"):
        prereg = json.loads((DATA / "r3-concept-route-a" / name).read_text(encoding="utf-8"))
        assert tuple(prereg["pass_bar"]["gate_classes"]) == V1_GATE_CLASSES
        assert len(route.gate_items(items, prereg["pass_bar"]["gate_classes"])) == 63


def test_another_set_of_gate_classes_changes_the_core_rows_and_the_recall() -> None:
    items = _load_real_items()
    frozen = route.frozen_items(items)
    alias = route.gate_items(items, ["pos_alias", "pos_typo"])
    assert len(alias) == sum(i.klass in {"pos_alias", "pos_typo"} for i in frozen) == 26
    records = {
        i.item_id: {
            "status": "parsed",
            "pool_ids": list(i.expected),
            "picks": list(i.expected[:1]) if i.klass == "pos_alias" else [],
        }
        for i in items
    }
    concepts = {c.concept_id: c for c in route.load_concept_csv(*_concept_files())}
    bar = {"max_false_matches": 0, "min_core_recall": 0.7, "confidence": 0.95}
    gate = route.select_report(
        items, records, concepts, {**bar, "gate_classes": ["pos_alias"]}, 0.95
    )["gate"]
    assert gate["core_rows"] == 21 and gate["core_correct"] == 21
    mixed = route.select_report(
        items, records, concepts, {**bar, "gate_classes": ["pos_alias", "pos_typo"]}, 0.95
    )["gate"]
    assert mixed["core_rows"] == 26 and mixed["core_correct"] == 21


def _concept_files() -> tuple[Path, str]:
    path = DATA / "r3-concept-route-a" / "concept-texts-v1.csv"
    return path, _sha(path)


@pytest.mark.parametrize(
    "bad",
    [
        [],
        ["pos_alias", "pos_alias"],
        ["pos_unknown"],
        ["neg_easy"],
        ["ctx_pos"],
        [""],
        "pos_alias",
        None,
    ],
)
def test_a_missing_empty_duplicate_unknown_or_negative_gate_class_is_refused(bad: Any) -> None:
    items = _load_real_items()
    with pytest.raises(route.RouteError, match="gate class"):
        route.validate_gate_classes(bad, items)
    pass_bar = {"max_false_matches": 0, "min_core_recall": 0.7, "gate_classes": bad}
    with pytest.raises(route.RouteError, match="gate class"):
        route.select_report(items, {}, {}, pass_bar, 0.95)


def test_select_report_refuses_a_pass_bar_without_gate_classes() -> None:
    with pytest.raises(route.RouteError, match="gate classes"):
        route.select_report(
            _load_real_items(), {}, {}, {"max_false_matches": 0, "min_core_recall": 0.7}, 0.95
        )


# --- preregister commands -----------------------------------------------------------------------


def test_preregister_stores_a_non_default_gate_and_the_guard_prompt(tmp_path: Path) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    output, _ = _preregister(
        project,
        gate_classes=["pos_alias", "pos_span"],
        prompt_id=PC.prompt_id,
        pick_relations=("same", "narrower"),
        set_notice="a measurement set",
    )
    prereg = json.loads(output.read_text(encoding="utf-8"))
    assert prereg["pass_bar"]["gate_classes"] == ["pos_alias", "pos_span"]
    assert prereg["pool"]["trials"] == 28
    selection = prereg["selection"]
    assert selection["prompt_sha256"] == PC.sha256 and selection["reply"] == "reading_relations"
    assert selection["pick_relations"] == ["same", "narrower"]
    assert selection["prompt_contract_sha256"] == PC.contract_sha256
    assert prereg["tuning_set_notice"] == "a measurement set"
    assert prompts.resolve_prompt(selection) == (PC, ("same", "narrower"))


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"gate_classes": []}, "gate classes"),
        ({"gate_classes": ["neg_easy"]}, "gate classes"),
        ({"prompt_id": "nope"}, "not a registered"),
        ({"prompt_id": PC.prompt_id, "pick_relations": ()}, "pick_relations_invalid"),
        ({"prompt_id": PC.prompt_id, "pick_relations": ("invalid",)}, "pick_relations_invalid"),
        ({"pick_relations": ("same",)}, "takes no pick relations"),
    ],
)
def test_preregister_refuses_a_bad_gate_prompt_or_relation_set(
    tmp_path: Path, override: dict[str, Any], message: str
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    with pytest.raises(route.RouteError, match=message):
        _preregister(project, **override)
    assert not (project.root / "prereg.json").exists()


def _fixed(project: _Project, source: Path, source_sha: str, **override: Any) -> dict[str, Any]:
    return cli.command_preregister_fixed_pool(
        project.arguments(
            pool_from=str(source),
            pool_from_sha256=source_sha,
            output=str(project.root / "fixed.json"),
            **_bar_arguments(**override),
        )
    )


def test_the_fixed_pool_copies_k_and_threshold_from_the_source_and_never_rederives(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    source, _ = _preregister(project)
    sha = _sha(source)
    # The source chose k=1, t=0.6; the synthetic rankings would also reach any other pool.
    result = _fixed(project, source, sha, gate_classes=["pos_alias", "pos_typo"])
    assert (result["k"], result["threshold"]) == (1, 0.6)
    prereg = json.loads((project.root / "fixed.json").read_text(encoding="utf-8"))
    assert (
        prereg["pool"]["rule"] == f"fixed: k and threshold copied from the pre-registration {sha}"
    )
    assert prereg["pool"]["trials"] == 26 and prereg["pool"]["hits"] == 26
    assert prereg["grids"] == {"ks": [1], "thresholds": [0.6]}
    assert prereg["coverage_target"] == 0.9 and set(prereg) == set(route.PREREG_KEYS)


def test_the_fixed_pool_refuses_a_changed_source_a_wrong_schema_and_a_rewrite(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    source, _ = _preregister(project)
    sha = _sha(source)
    with pytest.raises(route.RouteError, match="sha256"):
        _fixed(project, source, "0" * 64)
    broken = project.root / "broken.json"
    broken.write_text(json.dumps({"pool": {"k": 1, "threshold": None}}), encoding="utf-8")
    with pytest.raises(route.RouteError, match="schema"):
        _fixed(project, broken, _sha(broken))
    document = json.loads(source.read_text(encoding="utf-8"))
    for bad in (0, True, "1"):
        document["pool"]["k"] = bad
        altered = project.root / "altered.json"
        altered.write_text(json.dumps(document), encoding="utf-8")
        with pytest.raises(route.RouteError, match="positive integer"):
            _fixed(project, altered, _sha(altered))
    document["pool"].update(k=1, threshold="0.6")
    altered.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(route.RouteError, match="threshold"):
        _fixed(project, altered, _sha(altered))
    _fixed(project, source, sha)
    with pytest.raises(route.RouteError, match="written once"):
        _fixed(project, source, sha)


# --- selection with a relation prompt -----------------------------------------------------------


def test_select_passes_the_registered_prompt_and_stores_the_relations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(
        project, prompt_id=PC.prompt_id, pick_relations=("same",), gate_classes=["pos_exact"]
    )
    seen: dict[str, Any] = {}

    def relation_double(
        _arguments: argparse.Namespace,
        _root: Path,
        calls: Sequence[tuple[str, str, Sequence[str]]],
        *,
        max_reason_characters: int,
        attempts: int,
        prompt: prompts.SelectionPrompt,
        pick_relations: Sequence[str],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        seen.update(prompt=prompt, pick_relations=tuple(pick_relations))
        results = [
            {
                "key": k,
                "status": "parsed",
                "picks": ["C1"],
                "reason": "reading",
                "relations": {"C1": "same"},
                "latency_seconds": 0.1,
                "attempts": [],
            }
            for k, _, _ in calls
        ]
        return results, {}

    monkeypatch.setattr(cli, "_run_calls", relation_double)
    cli.command_select(_select_arguments(project, prereg, _sha(prereg), "select"))
    assert seen == {"prompt": PC, "pick_relations": ("same",)}
    saved = (store_root(project.root) / "reports" / "select" / cli.SELECTIONS_NAME).read_text(
        encoding="utf-8"
    )
    rows = [json.loads(line) for line in saved.splitlines()]
    called = [r for r in rows if r["status"] == "parsed"]
    assert called and all(set(r["relations"].values()) == {"same"} for r in called)
    assert all(len(r["relations"]) == 1 and r["picks"] == list(r["relations"]) for r in called)


def test_select_refuses_a_prompt_changed_after_the_pre_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _Project(tmp_path, negative_score=0.2)
    prereg, _ = _preregister(project, prompt_id=PC.prompt_id, pick_relations=("same",))
    monkeypatch.setattr(
        prompts,
        "REGISTRY",
        {
            **prompts.REGISTRY,
            PC.prompt_id: prompts.SelectionPrompt(PC.prompt_id, PC.system + "!", PC.reply),
        },
    )

    def no_call(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the VLM must not be called")

    monkeypatch.setattr(cli, "_run_calls", no_call)
    with pytest.raises(route.RouteError, match="prompt changed"):
        cli.command_select(_select_arguments(project, prereg, _sha(prereg), "select"))


class _Session:
    def __init__(self, content: str, seen: list[dict[str, Any]]) -> None:
        self.client = self
        self._content = content
        self._seen = seen

    def __enter__(self) -> _Session:
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def request_inline_completion(self, **kwargs: Any) -> Any:
        self._seen.append(kwargs)
        return type("Raw", (), {"content": self._content, "sha256": "s", "finish_reason": "stop"})()


class _Clients:
    def __init__(self, content: str) -> None:
        self.seen: list[dict[str, Any]] = []
        self._content = content

    def session(self, *, stage: str) -> _Session:
        return _Session(self._content, self.seen)


def _call(
    content: str, prompt: prompts.SelectionPrompt, relations: Sequence[str]
) -> dict[str, Any]:
    return cli._one_call(
        _Clients(content),
        "q",
        "payload",
        IDS,
        owner_run_id="r",
        stage="planner",
        timeout=1.0,
        max_reason=40,
        attempts=1,
        prompt=prompt,
        pick_relations=relations,
        client_error=RuntimeError,
    )


def test_the_local_call_derives_picks_from_a_relation_reply_and_fails_a_pick_field() -> None:
    result = _call(_reply(_relations(C2="narrower")), PC, ("same", "narrower"))
    assert result["status"] == "parsed" and result["picks"] == ["C2"]
    assert result["relations"]["C2"] == "narrower"
    only_same = _call(_reply(_relations(C2="narrower")), PC, ("same",))
    assert only_same["picks"] == []
    bad = _call(json.dumps({"picks": ["C1"], "reason": "r"}), PC, ("same",))
    assert bad["status"] == "failed" and bad["picks"] == [] and bad["relations"] == {}


# --- Haiku arm with a relation prompt -----------------------------------------------------------


def _arm_run(root: Path, replies: list[Any], relations: Sequence[str]) -> tuple[Any, Any]:
    configured = _configured()
    fake = ScriptedClient(replies)
    transport, _ledger, _ = client(root, configured=configured, fake=fake)
    from image_correction.claude_usd_budget import price_for

    rows, _run = asyncio.run(
        arm.run_arm(
            transport,
            [("q0", "query 0", ["C1", "C2"])],
            job_id=JOB,
            prompt=PC,
            pick_relations=relations,
            max_reason=160,
            max_calls=10,
            repair_attempts=1,
            max_consecutive_failures=3,
            timeout=5.0,
            price=price_for(configured.escalation.budget.usd, configured.model_id),
            us_inference=False,
        )
    )
    return rows["q0"], fake


def test_the_haiku_arm_sends_the_registered_prompt_and_keeps_the_relations(tmp_path: Path) -> None:
    good = json.dumps({"reading": "a generic word", "relations": {"C1": "broader", "C2": "same"}})
    row, fake = _arm_run(tmp_path, [good], ("same",))
    assert row["status"] == "parsed" and row["picks"] == ["C2"]
    assert row["relations"] == {"C1": "broader", "C2": "same"}
    sent = json.dumps(fake.calls[0], ensure_ascii=False)
    assert PC.system in sent and '"reading"' in sent


def test_the_haiku_arm_repairs_a_reply_that_carries_its_own_picks(tmp_path: Path) -> None:
    own_picks = json.dumps(
        {"reading": "r", "relations": {"C1": "same", "C2": "same"}, "picks": ["C1"]}
    )
    good = json.dumps({"reading": "r", "relations": {"C1": "broader", "C2": "broader"}})
    row, fake = _arm_run(tmp_path, [own_picks, good], ("same", "narrower"))
    assert len(fake.calls) == 2 and len(row["attempts"]) == 2
    assert row["status"] == "parsed" and row["picks"] == []


@dataclasses.dataclass(frozen=True)
class _Resolved:
    vlm_source_config_json: str | None


def test_the_vlm_profile_binds_its_own_source_json_for_the_role_resolver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.config as config

    (tmp_path / "configs").mkdir()
    profile = tmp_path / "configs" / "vlm.yaml"
    profile.write_text("service_profile: vlm\nvlm:\n  roles:\n    planner: p\n", encoding="utf-8")
    seen: list[Path] = []

    def load(path: Path, root: Path) -> _Resolved:
        seen.append(path)
        return _Resolved(None)

    monkeypatch.setattr(config, "load_runtime_settings", load)
    resolved = cli._load_vlm_profile(tmp_path, "configs/vlm.yaml")
    assert seen == [profile.resolve()]
    assert json.loads(resolved.vlm_source_config_json or "") == {
        "service_profile": "vlm",
        "vlm": {"roles": {"planner": "p"}},
    }

    # A source the loader already bound is kept, never replaced by the YAML text.
    monkeypatch.setattr(config, "load_runtime_settings", lambda path, root: _Resolved("{}"))
    assert cli._load_vlm_profile(tmp_path, "configs/vlm.yaml").vlm_source_config_json == "{}"


def test_the_vlm_profile_outside_the_project_root_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "outside.yaml").write_text("a: 1\n", encoding="utf-8")
    with pytest.raises(StoreError, match="resolves outside"):
        cli._load_vlm_profile(root, "../outside.yaml")
