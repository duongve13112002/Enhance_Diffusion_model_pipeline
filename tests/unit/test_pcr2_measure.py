"""R3-PCR2-MEASURE: the pc_r1 / pc_r2 measurement harness (decisions 450-452; R-261).

CPU only. Every provider is a labelled double: the Claude Messages client is ``ScriptedClaude``
over the real SQLite ledger, the local VLM role is a lease double, the knowledge service is the
labelled ``PoolDouble`` (real, validated ``concept-pool-v1`` values), and ``no_network`` fails any
socket. Nothing here is live evidence of what a model does.

Invariants under test:

* a paid call is never one forgotten flag, a wrong window, a stale item file or a spent budget away
  (every guard refuses before the first call);
* the frozen item file is pinned by its digest and refused when it is not the pinned bytes;
* the verdict of an item is a pure function of its gold and the stage's outcome (a negative item is
  never correct on a pick; a pick outside the gold is a false pick);
* the run-439 overlay keeps its values (512-byte excerpt, window 439) and only the rerun and the
  measurement overlays carry the 16 KiB measurement mode (decision 452).
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_arm_manifest import (
    ArmJobManifest,
    load_arm_job_manifest,
)
from image_correction.claude_call_ledger import ArmWindowStatus, ClaudeCallLedger
from image_correction.claude_settings import ArmLimits
from image_correction.concept_pool_client import ConceptPoolClientError
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolRequest,
    failed_pool_response,
)
from image_correction.concept_selection_schema import REPLY_FAILURE_CODES
from image_correction.config import RuntimeSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.paths import ProjectPaths
from image_correction.route_a_provider import ClaudeSelectionProvider, VlmRoleSelectionProvider
from scripts.r3_e2e import pcr2_items as items
from scripts.r3_e2e import pcr2_measure as measure
from scripts.r3_e2e.tool_config import ToolError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, credited_example_clock, message, paths
from tests.unit.route_a_doubles import (
    PoolDouble,
    controller_for,
    overlay_file_values,
    overlay_values,
    reply,
)
from tests.unit.test_claude_escalation import Clock
from tests.unit.test_route_a_config import stack
from tests.unit.test_route_a_provider import Lease, VlmClientDouble, owned

pytestmark = pytest.mark.usefixtures("no_network")

SPEC_PATH = ROOT / "evaluation-data/r3-pcr2/item-spec-v1.json"
HARNESS_PROFILE = ROOT / "configs/evaluation/r3-pcr2-measure.example.yaml"
MANIFEST_FILE = ROOT / "configs/evaluation/pcr2-measure-jobs-451.json"
KB_MAP = ROOT / "evaluation-data/r3-a0/kb-keyword-map-v1.json"
CONCEPT_TEXTS = ROOT / "evaluation-data/r3-concept-route-a/concept-texts-v1.csv"
BASE = (
    "merged-concepts",
    "claude-haiku-primary-arm",
    "claude-haiku-primary-verifier",
    "route-a-generation",
)
PC_R1 = (*BASE, "route-a-measurement")
PC_R2 = (*BASE, "route-a-generation-context", "route-a-measurement")
LOCAL = ("merged-concepts", "route-a-generation", "route-a-local-vlm")
DISTRACTOR_A = "concept-00000000000000a1"
DISTRACTOR_B = "concept-00000000000000b2"


@pytest.fixture(autouse=True)
def measurement_ledger_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        measure, "ClaudeCallLedger", partial(ClaudeCallLedger, clock=credited_example_clock)
    )


SPEC_BYTES = SPEC_PATH.read_bytes()
SPEC = items.parse_spec(SPEC_BYTES)

# The run-439 overlay, key for key (decision 441/446/450 values); a change to any of them is a
# change of the run and must be a deliberate edit of this literal.
RUN_439_BLOCK = {
    "batch": None,  # required compatibility key; null preserves the single chooser path
    "label": "experimental_claude_route_a",
    "provider_id": "claude-api",
    "model_id": "claude-haiku-5-5",
    "arm_role": "concept_select_primary",
    "window_key": "439",
    "vlm_stage": None,
    "prompt_id": "concept_select_guard_pc_r1",
    "prompt_sha256": "f9e0d77664933467b515e638baf7ba630520274bcabc11f734bde644c2ee6f0c",
    "pick_relations": ["same"],
    "max_calls_per_job": 3,
    "max_reason_characters": 200,
    "max_pool_candidates": 32,
    "call_timeout_seconds": 60.0,
    "pool_timeout_seconds": 105.0,  # decision 1071; run 439 itself used 90.0
    "pool_retry_interval_seconds": 5.0,  # poolfix; run 439 asked each pool once
    "catalogue_wait_seconds": 900.0,  # decision 1075; run 439 did not wait for a build
    "stage_seconds": 1500,  # decision 1075 added the wait; run 439 itself used 600
    "max_pool_response_bytes": 1048576,
    "order_policy": "planner_order",
    "context_mode": "none",
    "context_max_characters": 400,
    "missing_context": "keyword_only",
    "pool_concurrency": 1,
    "reply_excerpt_bytes": 512,
}


def overlay(name: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / f"configs/overlays/{name}.example.yaml").read_text("utf-8"))


def entries_of(spec: items.Spec) -> dict[str, list[tuple[str, str, tuple[str, ...]]]]:
    """A pool per keyword: every concept an item of that keyword accepts, then two distractors."""

    pools: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {}
    for item in spec.items:
        entries = pools.setdefault(item.keyword, [])
        for folder in item.accepted:
            entry = (spec.concepts[folder], folder, (f"asset-{folder}",))
            if entry not in entries:
                entries.append(entry)
    for entries in pools.values():
        entries.append((DISTRACTOR_A, "Distractor A", ("asset-da",)))
        entries.append((DISTRACTOR_B, "Distractor B", ("asset-db",)))
    return pools


def frozen(spec: items.Spec = SPEC, spec_bytes: bytes = SPEC_BYTES) -> tuple[items.ItemSet, bytes]:
    double = PoolDouble(pools=entries_of(spec))

    async def fetch() -> dict[str, Any]:
        return {
            keyword: await double.pool(
                ConceptPoolRequest(
                    contract_version=CONCEPT_POOL_CONTRACT_VERSION,
                    job_id=f"pcr2-build-{index:02d}",
                    text=keyword,
                )
            )
            for index, keyword in enumerate(sorted({i.keyword for i in spec.items}), start=1)
        }

    document = items.build_items_document(spec_bytes, spec, asyncio.run(fetch()))
    data = items.items_bytes(document)
    return items.parse_items(data, items.sha256_hex(data)), data


ITEMSET, ITEMS_BYTES = frozen()
ITEMS_SHA = items.sha256_hex(ITEMS_BYTES)


# The spec: the PM-confirmed mix and its honest label.


def test_the_spec_has_the_pm_confirmed_mix() -> None:
    kinds = [item.kind for item in SPEC.items]
    gated_dependent = [i for i in SPEC.items if i.context_dependent and i.kind != "optional"]

    assert len(SPEC.items) == 20
    assert (kinds.count("positive"), kinds.count("optional"), kinds.count("negative")) == (15, 1, 4)
    assert len(gated_dependent) >= 6
    assert len({item.prompt for item in SPEC.items}) == 17


def test_the_gold_source_is_labelled_as_pm_confirmed_and_not_user_labelled() -> None:
    assert "PM-confirmed" in SPEC.gold_source and "kb-keyword-map-v1.json" in SPEC.gold_source
    assert "not user-labelled" in SPEC.gold_source


def test_every_item_prompt_holds_its_keyword_at_the_frozen_span() -> None:
    for item in SPEC.items:
        assert item.prompt[item.start : item.end] == item.keyword
        assert item.keyword.strip() == item.keyword


def test_the_spec_concept_ids_are_the_catalogue_ids_of_the_concept_texts() -> None:
    catalogue = {line.split(",", 1)[0] for line in CONCEPT_TEXTS.read_text("utf-8").splitlines()}

    assert set(SPEC.concepts.values()) <= catalogue
    assert len(SPEC.concepts) == 16


def _folders(text: str) -> set[str]:
    return {part.strip() for group in text.split(",") for part in group.split("|")}


def test_every_gold_label_is_in_the_pm_confirmed_keyword_map() -> None:
    cases = json.loads(KB_MAP.read_text("utf-8"))["cases"]
    for item in SPEC.items:
        case = cases[item.case]
        allowed = _folders(case["gold"]) | set(case.get("optional", [])) - {"none"}
        assert set(item.accepted) <= allowed, item.item_id
        assert set(item.tolerated) <= allowed, item.item_id
        if item.kind == "optional":
            assert set(item.tolerated) == set(case["optional"]), item.item_id


def test_the_manifest_file_admits_exactly_the_item_prompts_and_matches_the_overlay_digest() -> None:
    jobs = {("generate", items.sha256_hex(item.prompt.encode("utf-8"))) for item in SPEC.items}
    data = MANIFEST_FILE.read_bytes()
    document = json.loads(data)

    assert {(entry["mode"], entry["original_sha256"]) for entry in document["jobs"]} == jobs
    # The committed 451 manifest is the legacy v1 file (it binds no limits; byte-identical
    # since decision 451): same canonical layout as today's writer, minus the limit table.
    legacy = {
        "schema": "r3-haiku-arm-manifest-v1",
        "authorizing_decision": "451",
        "jobs": [{"mode": mode, "original_sha256": digest} for mode, digest in sorted(jobs)],
    }
    assert data == (json.dumps(legacy, indent=2, sort_keys=True) + "\n").encode("utf-8")
    assert document["schema"] == "r3-haiku-arm-manifest-v1" and "limits" not in document
    arm = overlay("route-a-measurement")["claude"]["escalation"]["primary_vlm_arm"]
    assert hashlib.sha256(data).hexdigest() == arm["job_manifest_sha256"]
    assert arm["authorizing_decision"] == "451" and arm["max_window_calls"] == 1000


def _mutated(path: tuple[Any, ...], value: Any, *, drop: bool = False) -> bytes:
    document = json.loads(SPEC_BYTES)
    node = document
    for part in path[:-1]:
        node = node[part]
    if drop:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return json.dumps(document).encode("utf-8")


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_mutated(("schema",), "other"), id="schema"),
        pytest.param(_mutated(("extra",), 1), id="extra-key"),
        pytest.param(_mutated(("items", 0, "keyword"), "absent words"), id="keyword-absent"),
        pytest.param(_mutated(("items", 0, "occurrence"), 5), id="occurrence-too-high"),
        pytest.param(_mutated(("items", 0, "occurrence"), True), id="occurrence-bool"),
        pytest.param(_mutated(("items", 0, "occurrence"), -1), id="occurrence-negative"),
        pytest.param(_mutated(("items", 0, "kind"), "maybe"), id="kind"),
        pytest.param(_mutated(("items", 0, "accepted"), []), id="positive-without-gold"),
        pytest.param(_mutated(("items", 0, "accepted"), ["nope"]), id="unknown-folder"),
        pytest.param(_mutated(("items", 16, "tolerated"), ["pho_bo"]), id="negative-tolerates"),
        pytest.param(_mutated(("items", 0, "tolerated"), ["Vinh_ha_long"]), id="overlap"),
        pytest.param(_mutated(("items", 1, "item_id"), "pcr2-01"), id="repeated-id"),
        pytest.param(_mutated(("items", 0, "item_id"), "x"), id="id-grammar"),
        pytest.param(_mutated(("items", 0, "case"), ""), id="empty-case"),
        pytest.param(_mutated(("items", 0, "context_dependent"), 1), id="flag-not-bool"),
        pytest.param(_mutated(("items", 0, "case"), None, drop=True), id="missing-key"),
        pytest.param(_mutated(("concepts", "pho_bo"), "concept-zz"), id="concept-id-grammar"),
        pytest.param(_mutated(("items",), []), id="no-items"),
        pytest.param(b"[1]", id="not-an-object"),
        pytest.param(b'{"schema": "r3-pcr2-item-spec-v1", "schema": 1}', id="duplicate-key"),
    ],
)
def test_a_spec_that_breaks_a_rule_is_refused(data: bytes) -> None:
    with pytest.raises(ToolError):
        items.parse_spec(data)


# The frozen item file.


def test_the_item_file_round_trips_with_resolved_concept_ids() -> None:
    parsed = items.parse_items(ITEMS_BYTES, ITEMS_SHA)

    assert parsed.sha256 == ITEMS_SHA and len(parsed.items) == 20
    assert parsed.spec_sha256 == items.sha256_hex(SPEC_BYTES)
    first = parsed.items[0]
    assert first.accepted == (SPEC.concepts["Vinh_ha_long"],) and first.gated
    optional = next(i for i in parsed.items if i.kind == "optional")
    assert not optional.gated and optional.tolerated == (SPEC.concepts["pho_bo"],)
    assert set(parsed.pools) == {i.keyword for i in parsed.items}


@pytest.mark.parametrize("pinned", [None, "", "0" * 63, "g" * 64, "0" * 64, "A" * 64, 7])
def test_an_item_file_is_refused_unless_its_digest_is_the_pinned_one(pinned: Any) -> None:
    with pytest.raises(ToolError):
        items.parse_items(ITEMS_BYTES, pinned)


def _item_document() -> dict[str, Any]:
    return json.loads(ITEMS_BYTES)


def _reencoded(document: dict[str, Any]) -> tuple[bytes, str]:
    data = items.items_bytes(document)
    return data, items.sha256_hex(data)


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda d: d.update(extra=1), id="extra-key"),
        pytest.param(lambda d: d.update(schema="r3-pcr2-items-v0"), id="schema"),
        pytest.param(lambda d: d["items"][0].update(prompt_sha256="0" * 64), id="prompt-digest"),
        pytest.param(lambda d: d["items"][0].update(keyword="unpooled"), id="keyword-unpooled"),
        pytest.param(lambda d: d["items"][0].update(start=0), id="span"),
        pytest.param(
            lambda d: d["items"][0].update(accepted=["concept-ffffffffffffffff"]), id="id"
        ),
        pytest.param(lambda d: d["items"][0].update(kind="negative"), id="kind-vs-gold"),
        pytest.param(lambda d: d["items"][1].update(item_id="pcr2-01"), id="repeated-id"),
        pytest.param(lambda d: d["pools"]["landmark81"].pop("identity"), id="pool-key"),
        pytest.param(
            lambda d: d["pools"]["landmark81"].update(live_pool_sha256="x"), id="pool-sha"
        ),
        pytest.param(lambda d: d.update(items=[]), id="no-items"),
    ],
)
def test_a_tampered_item_file_is_refused_even_with_its_new_digest_pinned(edit: Any) -> None:
    document = _item_document()
    edit(document)
    data, digest = _reencoded(document)

    with pytest.raises(ToolError):
        items.parse_items(data, digest)


def test_build_refuses_a_pool_that_failed_or_a_pool_set_that_is_not_the_keyword_set() -> None:
    request = ConceptPoolRequest(
        contract_version=CONCEPT_POOL_CONTRACT_VERSION, job_id="pcr2-build-01", text="x"
    )
    failed = failed_pool_response(request, "internal_error", seconds=0.0)
    pools = {i.keyword: failed for i in SPEC.items}

    with pytest.raises(ToolError, match="pool_not_ok"):
        items.build_items_document(SPEC_BYTES, SPEC, pools)
    with pytest.raises(ToolError, match="pool_set"):
        items.build_items_document(SPEC_BYTES, SPEC, {})


def test_the_replay_rebuilds_a_validated_pool_bound_to_the_replayed_job() -> None:
    replay = items.ReplayPoolClient(ITEMSET.pools)
    keyword = ITEMSET.items[0].keyword

    def ask(job: str) -> Any:
        request = ConceptPoolRequest(
            contract_version=CONCEPT_POOL_CONTRACT_VERSION, job_id=job, text=keyword
        )
        return asyncio.run(replay.pool(request))

    one, two = ask("pcr2-pc_r1-pcr2-01"), ask("pcr2-pc_r2-pcr2-01")
    frozen_pool = ITEMSET.pools[keyword]

    assert [c.concept_id for c in one.pool] == [c.concept_id for c in frozen_pool.concepts]
    assert one.pool == two.pool and one.pool_sha256 != two.pool_sha256
    assert replay() is replay and len(replay.requests) == 2


def test_the_replay_refuses_a_keyword_it_never_froze() -> None:
    request = ConceptPoolRequest(
        contract_version=CONCEPT_POOL_CONTRACT_VERSION, job_id="pcr2-x", text="never frozen"
    )

    with pytest.raises(ConceptPoolClientError) as raised:
        asyncio.run(items.ReplayPoolClient(ITEMSET.pools).pool(request))

    assert raised.value.code == "replay_pool_missing"


# Verdicts: a pure function of the gold and the stage's outcome.

ACCEPTED, TOLERATED_ID, OTHER = "concept-a", "concept-t", "concept-o"


def _item(kind: str, accepted: tuple[str, ...], tolerated: tuple[str, ...]) -> items.Item:
    return items.Item("pcr2-99", "II.0", "p", "0" * 64, "k", 0, 1, kind, accepted, tolerated, False)


@pytest.mark.parametrize(
    ("kind", "outcome", "pick", "expected"),
    [
        ("positive", "picked", ACCEPTED, "correct"),
        ("positive", "picked", TOLERATED_ID, "tolerated"),
        ("positive", "picked", OTHER, "false_pick"),
        ("positive", "picked_none", None, "false_reject"),
        ("positive", "pool_empty", None, "false_reject"),
        ("positive", "pick_ambiguous", None, "ambiguous"),
        ("positive", "reply_invalid", None, "reply_invalid"),
        ("positive", "claude_timeout", None, "not_judged"),
        ("positive", "budget_exhausted", None, "not_judged"),
        ("negative", "picked", OTHER, "false_pick"),
        ("negative", "picked", ACCEPTED, "false_pick"),
        ("negative", "picked_none", None, "correct"),
        ("negative", "pool_empty", None, "correct"),
        ("optional", "picked_none", None, "correct"),
        ("optional", "picked", TOLERATED_ID, "tolerated"),
        ("optional", "picked", OTHER, "false_pick"),
    ],
)
def test_the_verdict_table(kind: str, outcome: str, pick: str | None, expected: str) -> None:
    accepted = (ACCEPTED,) if kind == "positive" else ()
    tolerated = (TOLERATED_ID,) if kind != "negative" else ()

    assert items.verdict_of(_item(kind, accepted, tolerated), outcome, pick) == expected


@given(
    kind=st.sampled_from(items.KINDS),
    outcome=st.sampled_from(
        ["picked", "picked_none", "pool_empty", "pick_ambiguous", "reply_invalid", "other"]
    ),
    pick=st.sampled_from([None, ACCEPTED, TOLERATED_ID, OTHER]),
)
def test_property_a_verdict_is_correct_only_for_the_gold(
    kind: str, outcome: str, pick: str | None
) -> None:
    item = _item(
        kind,
        (ACCEPTED,) if kind == "positive" else (),
        (TOLERATED_ID,) if kind != "negative" else (),
    )

    verdict = items.verdict_of(item, outcome, pick)

    assert verdict in items.VERDICTS
    if verdict == items.CORRECT:
        assert (outcome == "picked" and pick in item.accepted) or (
            outcome in {"picked_none", "pool_empty"} and not item.accepted
        )
    if outcome == "picked" and pick not in (*item.accepted, *item.tolerated):
        assert verdict == items.FALSE_PICK
    if outcome in {"pick_ambiguous", "reply_invalid", "other"}:
        assert verdict not in {items.CORRECT, items.FALSE_PICK, items.FALSE_REJECT}


def test_the_arm_summary_counts_only_gated_items_in_the_accuracy() -> None:
    def row(item_id: str, verdict: str, *, gated: bool = True, dependent: bool = False) -> Any:
        return {
            "item_id": item_id,
            "verdict": verdict,
            "gated": gated,
            "context_dependent": dependent,
            "pick": "c" if verdict == "false_pick" else None,
            "gold_in_pool": False,
            "reply_failure_code": "truncated" if verdict == "reply_invalid" else None,
        }

    rows = [
        row("a", "correct", dependent=True),
        row("b", "correct"),
        row("c", "false_pick"),
        row("d", "false_reject", dependent=True),
        row("e", "reply_invalid"),
        row("f", "correct", gated=False),
    ]
    replies = [
        {"bytes": 100, "characters": 90, "seconds": 1.5},
        {"bytes": 300, "characters": 280, "seconds": 2.5},
        {"bytes": None, "characters": None, "seconds": 0.5},
    ]

    summary = items.arm_summary(rows, replies)

    assert (summary["items"], summary["gated_items"], summary["correct_gated"]) == (6, 5, 2)
    assert summary["accuracy_gated"] == 0.4
    assert summary["context_dependent_gated"] == 2 and summary["context_dependent_correct"] == 1
    assert summary["false_picks"] == [{"item_id": "c", "pick": "c"}]
    assert summary["false_rejects"] == [{"item_id": "d", "gold_in_pool": False}]
    assert summary["reply_failure_codes"] == {"truncated": 1}
    assert summary["reply_bytes"] == {"n": 2, "min": 100.0, "median": 200.0, "max": 300.0}
    assert summary["latency_seconds"]["n"] == 3
    assert set(summary["verdicts"]) == set(items.VERDICTS)
    assert set(summary["reply_failure_codes"]) <= set(REPLY_FAILURE_CODES)


def test_the_paired_summary_names_the_items_only_one_arm_got() -> None:
    first = {"a": "correct", "b": "correct", "c": "false_pick", "d": "false_pick", "z": "correct"}
    second = {"a": "correct", "b": "false_reject", "c": "correct", "d": "false_pick"}

    paired = items.paired_summary(first, second)

    assert paired == {
        "items": 4,
        "both_correct": ["a"],
        "only_first_correct": ["b"],
        "only_second_correct": ["c"],
        "neither_correct": ["d"],
    }


# The harness profile.


def test_the_example_harness_profile_names_the_two_arms_and_the_451_window() -> None:
    profile = measure.load_harness_profile(HARNESS_PROFILE.read_bytes())

    assert (profile.window_decision, profile.call_budget) == ("451", 40)
    assert set(profile.arms) == {"pc_r1", "pc_r2"}
    assert profile.arms["pc_r1"].context_mode == "none"
    assert profile.arms["pc_r2"].context_mode == "keyword_sentence"
    assert profile.spec_path == "evaluation-data/r3-pcr2/item-spec-v1.json"
    # 20 items x 2 arms, no repair: the budget is exactly the planned calls.
    assert profile.call_budget == len(SPEC.items) * len(profile.arms)


def _profile(**edits: Any) -> bytes:
    raw = yaml.safe_load(HARNESS_PROFILE.read_text("utf-8"))
    raw.update(edits)
    return yaml.safe_dump(raw).encode("utf-8")


def _arm_edit(**edits: Any) -> bytes:
    raw = yaml.safe_load(HARNESS_PROFILE.read_text("utf-8"))
    raw["arms"]["pc_r2"].update(edits)
    return yaml.safe_dump(raw).encode("utf-8")


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_profile(schema="other"), id="schema"),
        pytest.param(_profile(window_decision=451), id="window-int"),
        pytest.param(_profile(window_decision="abc"), id="window-grammar"),
        pytest.param(_profile(call_budget=0), id="budget-zero"),
        pytest.param(_profile(call_budget=True), id="budget-bool"),
        pytest.param(_profile(call_budget="40"), id="budget-string"),
        pytest.param(_profile(spec_path=""), id="empty-path"),
        pytest.param(_profile(arms={}), id="no-arms"),
        pytest.param(_profile(extra=1), id="extra-key"),
        pytest.param(_arm_edit(prompt_sha256="0" * 64), id="unregistered-digest"),
        pytest.param(_arm_edit(prompt_id="concept_select_unknown"), id="unregistered-prompt"),
        pytest.param(_arm_edit(pick_relations=["narrower"]), id="relations"),
        pytest.param(_arm_edit(context_mode="sentence"), id="context-vocabulary"),
        pytest.param(
            _arm_edit(
                prompt_id="concept_select_guard_pc_r1",
                prompt_sha256="f9e0d77664933467b515e638baf7ba630520274bcabc11f734bde644c2ee6f0c",
            ),
            id="sentence-for-a-prompt-without-the-field",
        ),
        pytest.param(b": : not yaml", id="not-yaml"),
        pytest.param(b"[1]", id="not-a-mapping"),
    ],
)
def test_a_harness_profile_that_breaks_a_rule_is_refused(data: bytes) -> None:
    with pytest.raises(ToolError):
        measure.load_harness_profile(data)


def _settings(names: tuple[str, ...]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(stack(names))


def _selection(settings: RuntimeSettings) -> Any:
    return settings.generation_pipeline.retrieval.concept_selection  # type: ignore[union-attr]


def test_each_runtime_profile_declares_exactly_one_arm() -> None:
    profile = measure.load_harness_profile(HARNESS_PROFILE.read_bytes())

    def arm(names: tuple[str, ...]) -> str:
        selection = _selection(_settings(names))
        return measure.arm_of(profile, selection).name

    assert arm(PC_R1) == "pc_r1" and arm(PC_R2) == "pc_r2" and arm(LOCAL) == "pc_r1"


def test_a_runtime_profile_that_matches_no_arm_is_refused() -> None:
    profile = measure.load_harness_profile(HARNESS_PROFILE.read_bytes())
    raw = stack(PC_R1)
    raw["generation_pipeline"]["retrieval"]["concept_selection"]["order_policy"] = "score_desc"
    selection = _selection(RuntimeSettings.model_validate(raw))
    context = _selection(_settings(PC_R2))

    assert measure.arm_of(profile, selection).name == "pc_r1"
    odd = copy.deepcopy(profile)
    with pytest.raises(ToolError, match="matches_no_arm"):
        measure.arm_of(replace(odd, arms={"pc_r2": profile.arms["pc_r2"]}), selection)
    assert measure.arm_of(profile, context).name == "pc_r2"


# The overlays: run 439 stays as it was; measurement mode only where decision 452 puts it.


def test_the_run_439_overlay_keeps_every_value_of_the_run() -> None:
    # The byte-frozen file still spells the retired id; the loader resolves it (decision 456).
    assert overlay_file_values() == RUN_439_BLOCK
    assert overlay_values() == {**RUN_439_BLOCK, "provider_id": "claude"}


def test_the_run_439_overlay_stack_still_loads_in_its_own_window() -> None:
    selection = _selection(_settings(BASE))

    assert (selection.window_key, selection.reply_excerpt_bytes) == ("439", 512)
    assert selection.provider_id == "claude" and selection.vlm_stage is None


def test_measurement_mode_is_only_in_the_rerun_and_the_measurement_overlays() -> None:
    def excerpt(name: str) -> int | None:
        block = overlay(name)["generation_pipeline"]["retrieval"].get("concept_selection", {})
        return block.get("reply_excerpt_bytes")

    assert excerpt("route-a-generation") == 512
    assert excerpt("route-a-generation-context") == 16384
    assert excerpt("route-a-measurement") == 16384
    assert excerpt("route-a-local-vlm") is None
    for name in ("route-a-generation-context", "route-a-measurement"):
        text = (ROOT / f"configs/overlays/{name}.example.yaml").read_text("utf-8")
        assert "decision 452" in text.lower() or "decisions 451, 452" in text.lower()


def test_a_reply_excerpt_of_the_measurement_cap_is_kept_whole_and_the_schema_accepts_it() -> None:
    from image_correction.concept_selection_schema import ReplyFailureRecord
    from image_correction.route_a_reply_failure import reply_failure_row

    cap = overlay("route-a-measurement")["generation_pipeline"]["retrieval"]["concept_selection"][
        "reply_excerpt_bytes"
    ]
    long_reply = '{"reading": "' + "ngu " * 6000  # 24 KiB, cut inside a string

    row = reply_failure_row("truncated", long_reply, cap, [])

    assert 16_000 < row["excerpt_bytes"] <= cap == 16384 and row["cut"] is True
    assert ReplyFailureRecord.model_validate(row).excerpt_bytes == row["excerpt_bytes"]
    assert reply_failure_row("truncated", long_reply, 512, [])["excerpt_bytes"] <= 512


def test_the_measurement_stacks_load_in_window_451_with_the_arm_each_declares() -> None:
    first = _selection(_settings(PC_R1))
    second = _selection(_settings(PC_R2))
    claude = _settings(PC_R1).claude

    assert (first.window_key, first.reply_excerpt_bytes, first.context_mode) == (
        "451",
        16384,
        "none",
    )
    assert (second.prompt_id, second.context_mode, second.order_policy) == (
        "concept_select_guard_pc_r2",
        "keyword_sentence",
        "score_desc",
    )
    assert claude is not None
    assert claude.escalation.primary_vlm_arm.authorizing_decision == "451"
    assert claude.escalation.primary_vlm_arm.max_window_calls == 1000


def test_the_measurement_day_caps_bound_the_plan_at_forty() -> None:
    assert _plan_with_caps(per_day=40, per_key=40, consumed=20)["planned_calls_at_most"] == 20
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan_with_caps(per_day=40, per_key=40, consumed=21)
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan_with_caps(per_day=30, per_key=30, consumed=11)


def test_the_local_stack_is_a_local_block_without_claude_values() -> None:
    selection = _selection(_settings(LOCAL))

    assert (selection.provider_id, selection.model_id, selection.vlm_stage) == (
        "local",
        "qwen35-2b",
        "planner",
    )
    assert (selection.arm_role, selection.window_key, selection.label) == (
        None,
        None,
        "experimental_local_route_a",
    )


def test_a_local_stack_whose_model_is_not_the_role_model_is_refused() -> None:
    raw = stack(LOCAL)
    raw["generation_pipeline"]["retrieval"]["concept_selection"]["model_id"] = "another-model"

    with pytest.raises(ValueError, match="model of its vlm role"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        pytest.param("vlm_stage", "verification", "vlm_stage", id="stage-not-a-selection-stage"),
        pytest.param("vlm_stage", None, "vlm_stage", id="no-stage"),
        pytest.param("window_key", "451", "local", id="window-on-a-local-provider"),
        pytest.param("arm_role", "concept_select_primary", "local", id="arm-on-a-local-one"),
    ],
)
def test_a_local_block_that_names_a_cloud_value_or_another_stage_is_refused(
    path: str, value: Any, message: str
) -> None:
    raw = stack(LOCAL)
    raw["generation_pipeline"]["retrieval"]["concept_selection"][path] = value

    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(raw)


def test_a_local_stack_needs_the_merged_step() -> None:
    raw = stack(LOCAL)
    raw["merged_vlm"]["mode"] = "off"

    with pytest.raises(ValueError, match="merged_vlm"):
        RuntimeSettings.model_validate(raw)


# plan_judge: every guard refuses before the first call.


class FakeLedger:
    """The three read-only ledger calls ``plan_judge`` makes, scripted."""

    def __init__(
        self,
        *,
        window: ArmWindowStatus | None = None,
        counts: dict[str, int] | None = None,
        held_jobs: frozenset[str] = frozenset(),
    ) -> None:
        self.window = window
        self.counts = {
            "successful_24h": 0,
            "consumed_or_held_24h": 0,
            "api_errors_24h": 0,
            "no_response_24h": 0,
            "in_flight": 0,
            **(counts or {}),
        }
        self.held_jobs = held_jobs

    def arm_window_status(self, decision: str) -> ArmWindowStatus | None:
        return self.window

    def escalation_counts(self, job_id: str | None = None) -> dict[str, int]:
        return {**self.counts, "job_consumed_or_held": int(job_id in self.held_jobs)}

    def usd_status(self, budget: Any) -> Any:
        return SimpleNamespace(as_record=lambda: {"month": "2026-10"})


def _resolved(names: tuple[str, ...]) -> Any:
    return SimpleNamespace(settings=_settings(names), project_paths=ProjectPaths(ROOT))


HARNESS = measure.load_harness_profile(HARNESS_PROFILE.read_bytes())


def _plan(
    ledger: FakeLedger | None = None,
    *,
    names: tuple[str, ...] = PC_R1,
    profile: measure.HarnessProfile = HARNESS,
    itemset: items.ItemSet = ITEMSET,
    max_calls: int = 20,
) -> dict[str, Any]:
    resolved = _resolved(names)
    selection = resolved.settings.generation_pipeline.retrieval.concept_selection
    return measure.plan_judge(
        profile,
        itemset,
        measure.arm_of(profile, selection),
        resolved,
        ledger or FakeLedger(),  # type: ignore[arg-type]
        max_calls=max_calls,
    )


def test_a_clean_ledger_gives_a_plan_for_twenty_calls_in_the_451_window() -> None:
    plan = _plan()

    assert (plan["arm"], plan["window_decision"]) == ("pc_r1", "451")
    assert (plan["planned_calls_at_most"], plan["window_calls_left"]) == (20, 1000)
    assert plan["items_sha256"] == ITEMS_SHA
    assert _plan(names=PC_R2)["arm"] == "pc_r2"


@pytest.mark.parametrize("max_calls", [0, -1, 19])
def test_a_call_cap_below_the_planned_calls_is_refused(max_calls: int) -> None:
    with pytest.raises(ToolError, match="call_budget"):
        _plan(max_calls=max_calls)


def test_a_profile_budget_below_the_planned_calls_is_refused_whatever_the_cli_says() -> None:
    with pytest.raises(ToolError, match="call_budget"):
        _plan(profile=replace(HARNESS, call_budget=19), max_calls=1000)


def test_a_runtime_profile_in_another_window_is_refused() -> None:
    with pytest.raises(ToolError, match="harness_window"):
        _plan(names=BASE)
    with pytest.raises(ToolError, match="harness_window"):
        _plan(profile=replace(HARNESS, window_decision="439"))
    with pytest.raises(ToolError, match="harness_window"):
        _plan(profile=replace(HARNESS, window_decision="999"))


def test_a_local_runtime_profile_is_refused_by_the_paid_run() -> None:
    with pytest.raises(ToolError, match="not_the_claude_provider"):
        _plan(names=LOCAL)


def test_a_manifest_that_does_not_admit_an_item_is_refused() -> None:
    odd = replace(ITEMSET, items=(replace(ITEMSET.items[0], prompt_sha256="0" * 64),))

    with pytest.raises(ToolError, match="manifest_does_not_admit"):
        _plan(itemset=odd, max_calls=20)


@pytest.mark.parametrize(
    "ledger",
    [
        pytest.param(
            FakeLedger(window=ArmWindowStatus("451", "arm", 1000, 990)), id="window-spent"
        ),
        pytest.param(FakeLedger(counts={"in_flight": 1}), id="call-in-flight"),
        pytest.param(FakeLedger(counts={"consumed_or_held_24h": 999}), id="day-cap-host"),
    ],
)
def test_a_ledger_without_room_is_refused(ledger: FakeLedger) -> None:
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan(ledger)


def test_the_day_caps_of_the_claude_profile_bound_the_run() -> None:
    claude = _settings(PC_R1).claude
    assert claude is not None
    budget = claude.escalation.budget
    room = min(budget.max_calls_per_day, budget.max_calls_per_key_per_day)

    _plan(FakeLedger(counts={"consumed_or_held_24h": max(0, room - 20)}))
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan(FakeLedger(counts={"consumed_or_held_24h": room - 19}))


def test_an_arm_that_already_ran_is_refused() -> None:
    held = frozenset({"pcr2-pc_r1-pcr2-07"})

    with pytest.raises(ToolError, match="already_holds_a_call"):
        _plan(FakeLedger(held_jobs=held))
    assert _plan(FakeLedger(held_jobs=held), names=PC_R2)["arm"] == "pc_r2"


# The commands, end to end in a temporary project root (no key, no network, no model).


def _root(project_tmp: Path, *, day_cap: int | None = None) -> Path:
    """A project root with the tracked configs, the spec and one stacked runtime profile per arm
    (``day_cap``: a test-only raise of the day caps so two arms can run in one test)."""

    paths(project_tmp)
    for source in (HARNESS_PROFILE, MANIFEST_FILE, SPEC_PATH):
        target = project_tmp / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for name, names in (("pc_r1", PC_R1), ("pc_r2", PC_R2), ("local", LOCAL)):
        raw = stack(names)
        if day_cap is not None:
            budget = raw["claude"]["escalation"]["budget"]
            budget["max_calls_per_day"] = budget["max_calls_per_key_per_day"] = day_cap
        (project_tmp / f"configs/stack-{name}.yaml").write_text(
            yaml.safe_dump(raw), encoding="utf-8"
        )
    return project_tmp


def _args(root: Path, command: str, profile: str | None = None, **extra: Any) -> Any:
    values: dict[str, Any] = {
        "project_root": str(root),
        "command": command,
        "harness_profile": "configs/evaluation/r3-pcr2-measure.example.yaml",
        "runtime_profile": None if profile is None else f"configs/stack-{profile}.yaml",
        "items_sha256": ITEMS_SHA,
        "max_calls": 20,
        "confirm_paid": False,
        "confirm_gpu": False,
        "confirm_live": False,
        "run": [],
    }
    values.update(extra)
    return SimpleNamespace(**values)


def _build_items(root: Path) -> dict[str, Any]:
    double = PoolDouble(pools=entries_of(SPEC))
    return measure.command_build_items(
        _args(root, "build-items", "pc_r1", confirm_live=True), client_factory=lambda _: double
    )


def _claude_builder(root: Path, *steps: Any) -> Any:
    def build(resolved: Any, *, ledger: Any, managed: Any, pool_client: Any, observe: Any) -> Any:
        claude = resolved.settings.claude
        controller, _, _ = controller_for(
            root, *steps, configured=claude, ledger_clock=credited_example_clock
        )
        selection = resolved.settings.generation_pipeline.retrieval.concept_selection
        provider = ClaudeSelectionProvider(
            settings=selection,
            controller=controller,
            manifest=load_arm_job_manifest(
                resolved.project_paths,
                claude.escalation.primary_vlm_arm,
                ArmLimits.of(claude),
            ),
        )
        return ConceptSelectionStage(
            settings=selection, provider=observe(provider), pool_client=pool_client
        )

    return build


def _script(behaviour: dict[str, str] | None = None) -> list[Any]:
    """One scripted Claude reply per item, in item order: gold first in every pool, so ``same C1``
    is the gold pick; ``behaviour`` overrides an item (``wrong``: a distractor, ``none``)."""

    behaviour = behaviour or {}
    steps = []
    for item in ITEMSET.items:
        pooled = [c.concept_id for c in ITEMSET.pools[item.keyword].concepts]
        mode = behaviour.get(item.item_id, "gold" if item.accepted else "none")
        wires = {f"C{i}": "unrelated" for i in range(1, len(pooled) + 1)}
        if mode == "gold":
            wires[f"C{pooled.index(item.accepted[0]) + 1}"] = "same"
        elif mode == "wrong":
            wires[f"C{len(pooled)}"] = "same"
        steps.append(reply(wires))
    return steps


def test_build_items_writes_the_frozen_file_and_reports_what_the_pools_hold(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)

    result = _build_items(root)

    assert result["items"] == 20 and result["keywords"] == 18
    assert result["gold_missing_from_pool"] == [] and result["empty_pools"] == []
    written = (root / result["written"]).read_bytes()
    assert items.sha256_hex(written) == result["items_sha256"] == ITEMS_SHA
    with pytest.raises(FileExistsError):
        _build_items(root)


def test_build_items_reports_a_gold_concept_the_pool_did_not_return(project_tmp: Path) -> None:
    root = _root(project_tmp)
    pools = entries_of(SPEC)
    pools["landmark 81"] = [(DISTRACTOR_A, "Distractor A", ("asset-da",))]

    result = measure.command_build_items(
        _args(root, "build-items", "pc_r1", confirm_live=True),
        client_factory=lambda _: PoolDouble(pools=pools),
    )

    assert result["gold_missing_from_pool"] == ["pcr2-04"]


def test_build_items_needs_the_live_flag_before_anything_is_read(project_tmp: Path) -> None:
    with pytest.raises(ToolError, match="confirm_live"):
        measure.command_build_items(_args(project_tmp, "build-items", "pc_r1"))


def test_the_manifest_command_writes_the_pinned_manifest_create_only(project_tmp: Path) -> None:
    root = _root(project_tmp)
    profile = root / "configs/evaluation/r3-pcr2-measure.example.yaml"
    raw = yaml.safe_load(profile.read_text("utf-8"))
    raw["manifest_path"] = "configs/evaluation/scratch-manifest.json"
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")

    result = measure.command_manifest(_args(root, "manifest", "pc_r1"))

    assert result["jobs"] == 17
    written = (root / "configs/evaluation/scratch-manifest.json").read_bytes()
    assert result["job_manifest_sha256"] == hashlib.sha256(written).hexdigest()
    # The new manifest is schema v2: it binds the runtime profile's call limits.
    bound = json.loads(written)
    assert bound["schema"] == "r3-haiku-arm-manifest-v2"
    assert bound["limits"] == {
        "window_calls": 1000,
        "calls_per_job": bound["limits"]["calls_per_job"],
        "calls_per_day": bound["limits"]["calls_per_day"],
        "calls_per_key_per_day": bound["limits"]["calls_per_key_per_day"],
        # Fix round 1: the ledger file and the window's role grants (legacy 451 grants) are bound.
        "ledger_path": "runs/claude-provider/call-ledger.sqlite3",
        "granted_roles": ["concept_select_primary", "merged_vlm_primary", "verification_primary"],
    }
    with pytest.raises(FileExistsError):
        measure.command_manifest(_args(root, "manifest", "pc_r1"))


def test_judge_runs_the_arm_books_every_call_in_451_and_writes_the_run(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    behaviour = {"pcr2-02": "wrong", "pcr2-03": "none"}

    result = measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script(behaviour)),
    )

    run = json.loads((root / result["written"]).read_text("utf-8"))
    verdicts = {row["item_id"]: row["verdict"] for row in run["rows"]}
    assert (run["arm"], run["calls_dispatched"], run["stop"], run["not_run"]) == (
        "pc_r1",
        20,
        None,
        [],
    )
    assert verdicts["pcr2-01"] == "correct" and verdicts["pcr2-02"] == "false_pick"
    assert verdicts["pcr2-03"] == "false_reject" and verdicts["pcr2-17"] == "correct"
    assert run["summary"]["verdicts"]["false_pick"] == 1
    assert run["summary"]["accuracy_gated"] == pytest.approx(17 / 19, abs=1e-4)
    assert run["ledger_before"]["window"] is None
    assert run["ledger_after"]["window"]["used"] == 20
    assert run["ledger_after"]["window"]["ceiling"] == 1000
    assert len(run["replies"]) == 20 and all(r["bytes"] for r in run["replies"])
    assert run["reply_excerpt_bytes"] == 16384 and run["gold_source"].startswith("PM-confirmed")
    assert all(row["keyword_row"]["context"]["status"] == "not_requested" for row in run["rows"])
    assert result["written"].startswith("runs/r3-pcr2/judge-pc_r1-")


def test_a_second_judge_run_of_the_same_arm_is_refused_but_the_other_arm_runs(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp, day_cap=1000)
    _build_items(root)
    measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )

    with pytest.raises(ToolError, match="already_holds_a_call"):
        measure.command_judge(
            _args(root, "judge", "pc_r1", confirm_paid=True),
            stage_builder=_claude_builder(root, *_script()),
        )
    second = measure.command_judge(
        _args(root, "judge", "pc_r2", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )

    run = json.loads((root / second["written"]).read_text("utf-8"))
    assert run["arm"] == "pc_r2" and run["context_mode"] == "keyword_sentence"
    assert run["ledger_after"]["window"]["used"] == 40
    contexts = [row["keyword_row"]["context"]["status"] for row in run["rows"]]
    assert set(contexts) == {"sent"}


def test_the_tracked_measurement_stacks_hold_both_arms_in_one_day_and_no_third_run(
    project_tmp: Path,
) -> None:
    # Decision 453: the measurement overlay's day caps (40) hold both 20-call arms with the tracked
    # configs as they are (no test-only raise); the shared rolling 24 h then has no room left.
    root = _root(project_tmp)
    _build_items(root)
    for arm in ("pc_r1", "pc_r2"):
        measure.command_plan(_args(root, "plan", arm))
        measure.command_judge(
            _args(root, "judge", arm, confirm_paid=True),
            stage_builder=_claude_builder(root, *_script()),
        )

    claude = _settings(PC_R1).claude
    assert claude is not None
    ledger = ClaudeCallLedger(paths(root), claude.ledger, clock=credited_example_clock)
    counts = ledger.escalation_counts()
    status = ledger.arm_window_status("451")
    assert status is not None and status.used == 40
    # Route A books one call per item: no repair call, no SDK retry (the booked calls are the
    # planned ones), so the 40 are the whole day.
    assert counts["consumed_or_held_24h"] == 40 and counts["in_flight"] == 0
    with pytest.raises(ToolError, match="no_clean_window"):
        measure.command_plan(_args(root, "plan", "pc_r1"))
    # Run 439 is untouched in its own window, and its 30/30 profile is refused while the 40
    # measurement calls are inside the rolling 24 h.
    assert ledger.arm_window_status("439") is None
    run_439 = _settings(BASE).claude
    assert run_439 is not None
    assert counts["consumed_or_held_24h"] + 1 > run_439.escalation.budget.max_calls_per_day

    # The 40 admitted calls at their stored worst-case bound fit one day of the USD guard
    # (even_daily, the tracked credit), with no earlier spend in the month.
    from fractions import Fraction

    from image_correction import claude_usd_budget as usd_budget

    with closing(sqlite3.connect(root / "runs/claude-provider/call-ledger.sqlite3")) as connection:
        upper, max_output = connection.execute(
            "SELECT MAX(input_tokens_upper), MAX(max_output_tokens) FROM claude_escalation_spend"
        ).fetchone()
    usd = claude.escalation.budget.usd
    price = usd_budget.price_for(usd, claude.escalation.model_id)
    call = usd_budget.ClaudeUsdCall(
        claude.escalation.model_id, upper, max_output, True, 1 + claude.sdk_max_retries
    )
    worst = usd_budget.worst_case_cost(price, call)
    zone = usd_budget.resolve_time_zone(usd.time_zone)
    noon = datetime(2026, 10, 22, 12, tzinfo=zone)
    spends = [usd_budget.UsdSpend(noon.timestamp() - 60, worst) for _ in range(39)]
    status_usd = usd_budget.evaluate_usd(usd, zone, noon.timestamp(), spends, worst)
    assert status_usd.refusal is None and worst > Fraction(0)


def _arm_admission(decision: str, claude: Any) -> Any:
    """The window admission the profile declares (the limit table, ledger file and grants bound)."""

    from image_correction.claude_call_ledger import ClaudeArmAdmission
    from image_correction.claude_settings import ArmLimits

    arm = claude.escalation.primary_vlm_arm
    assert arm.arm_id is not None and arm.job_manifest_sha256 is not None
    limits = ArmLimits.of(claude)
    return ClaudeArmAdmission(
        decision,
        arm.arm_id,
        arm.max_window_calls,
        limits.sha256(),
        arm.job_manifest_sha256,
        limits.ledger_path,
        limits.granted_roles,
    )


def test_the_ledger_admits_forty_measurement_calls_refuses_the_41st_and_gates_run_439(
    project_tmp: Path,
) -> None:
    # Decision 453 against the real ledger (the arithmetic above is not enough): the 40/40 stack
    # admits 40 window-451 calls and refuses the 41st by the day cap, and the 30/30 run-439 stack
    # is refused until those calls leave the rolling 24 h, then admitted.
    from image_correction.claude_call_ledger import (
        ClaudeArmAdmission,
        ClaudeBudgetExhaustedError,
    )
    from image_correction.claude_usd_budget import ClaudeUsdCall

    root = _root(project_tmp)
    measurement = _settings(PC_R1).claude
    run_439 = _settings(BASE).claude
    assert measurement is not None and run_439 is not None
    clock = Clock(datetime(2026, 10, 22, 12, tzinfo=UTC).timestamp())
    ledger = ClaudeCallLedger(paths(root), measurement.ledger, clock=clock)
    window = measurement.escalation.primary_vlm_arm
    assert window.arm_id is not None and window.max_window_calls is not None
    arm_451 = _arm_admission("451", measurement)
    call = ClaudeUsdCall(measurement.escalation.model_id, 4000, 1024, True, 1)

    def reserve(index: int, budget: Any, arm: ClaudeArmAdmission) -> None:
        call_id = f"day-cap-probe-{index}"
        slot = ledger.reserve_escalation(
            call_id,
            hashlib.sha256(call_id.encode()).hexdigest(),
            "concept_select_primary",
            f"job-{index}",
            budget,
            call,
            arm=arm,
        )
        # Settled as a real call is, so only the day cap (not unsettled-call API-error holds) binds.
        ledger.dispatch(slot)
        ledger.settle(slot, "succeeded", {"escalation_trigger": "primary_vlm_route"})

    for index in range(40):
        reserve(index, measurement.escalation.budget, arm_451)
    with pytest.raises(ClaudeBudgetExhaustedError) as refused:
        reserve(40, measurement.escalation.budget, arm_451)
    # The plain day-cap refusal, not the window, a USD or an API-error one.
    assert type(refused.value) is ClaudeBudgetExhaustedError
    assert ledger.escalation_counts()["consumed_or_held_24h"] == 40

    arm_439_window = run_439.escalation.primary_vlm_arm
    assert arm_439_window.arm_id is not None and arm_439_window.max_window_calls is not None
    arm_439 = _arm_admission("439", run_439)
    day = measurement.ledger.escalation_window_seconds
    clock.now += day - 1
    with pytest.raises(ClaudeBudgetExhaustedError):
        reserve(41, run_439.escalation.budget, arm_439)
    clock.now += 2
    reserve(42, run_439.escalation.budget, arm_439)
    assert ledger.escalation_counts()["consumed_or_held_24h"] == 1


def test_a_run_stops_at_a_spent_window_and_lists_the_items_it_never_sent(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    resolved = SimpleNamespace(settings=_settings(PC_R1), project_paths=ProjectPaths(root))
    claude = resolved.settings.claude
    assert claude is not None
    # A window of 3 calls (the manifest loader would refuse 17 jobs in it, so the manifest is the
    # jobs of the items directly): the stage refuses the fourth call and the harness stops there.
    narrow = claude.model_copy(
        update={
            "escalation": claude.escalation.model_copy(
                update={
                    "primary_vlm_arm": claude.escalation.primary_vlm_arm.model_copy(
                        update={"max_window_calls": 3}
                    )
                }
            )
        }
    )
    controller, _, _ = controller_for(
        root, *_script(), configured=narrow, ledger_clock=credited_example_clock
    )
    selection = _selection(resolved.settings)
    manifest = ArmJobManifest(
        "451", "0" * 64, frozenset(("generate", i.prompt_sha256) for i in ITEMSET.items)
    )
    stage = ConceptSelectionStage(
        settings=selection,
        provider=ClaudeSelectionProvider(
            settings=selection, controller=controller, manifest=manifest
        ),
        pool_client=items.ReplayPoolClient(ITEMSET.pools),
    )
    arm = measure.arm_of(HARNESS, selection)

    outcome = asyncio.run(measure.execute_arm(stage, ITEMSET, arm, allow_cloud=True))

    assert (outcome["calls_dispatched"], outcome["stop"]) == (3, "window_exhausted")
    assert len(outcome["rows"]) == 4 and len(outcome["not_run"]) == 16
    assert outcome["rows"][3]["verdict"] == "not_judged"
    assert outcome["rows"][3]["outcome"] == "window_exhausted"


def test_judge_refuses_without_the_paid_flag_before_reading_anything(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match="confirm_paid"):
        measure.command_judge(_args(tmp_path, "judge", "pc_r1"))
    assert list(tmp_path.iterdir()) == []


def test_main_exits_two_for_every_refusal_and_prints_only_the_closed_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = measure.main(
        [
            "--project-root",
            str(tmp_path),
            "judge",
            "--harness-profile",
            "p.yaml",
            "--runtime-profile",
            "r.yaml",
            "--items-sha256",
            ITEMS_SHA,
            "--max-calls",
            "20",
        ]
    )

    captured = capsys.readouterr()
    assert code == 2 and captured.out == ""
    assert captured.err == "pcr2_measure: refused: paid_run_needs_confirm_paid\n"


def test_plan_prints_what_judge_would_do_and_judge_needs_the_pinned_digest(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)

    planned = measure.command_plan(_args(root, "plan", "pc_r2"))["plan"]

    assert (planned["arm"], planned["planned_calls_at_most"]) == ("pc_r2", 20)
    with pytest.raises(ToolError, match="item_file_digest_mismatch"):
        measure.command_plan(_args(root, "plan", "pc_r2", items_sha256="0" * 64))
    with pytest.raises(ToolError, match="call_budget"):
        measure.command_plan(_args(root, "plan", "pc_r2", max_calls=19))


def test_smoke_runs_the_same_items_through_the_vlm_role_without_a_ledger(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    lease = Lease(VlmClientDouble(*[owned(json.dumps(_wire(s))) for s in _script()]))

    def build(resolved: Any, *, ledger: Any, managed: Any, pool_client: Any, observe: Any) -> Any:
        selection = resolved.settings.generation_pipeline.retrieval.concept_selection
        provider = VlmRoleSelectionProvider(
            model_id=selection.model_id,
            vlm_stage="planner",
            client_context=lease,
            cleanup_timeout_seconds=5.0,
        )
        return ConceptSelectionStage(
            settings=selection, provider=observe(provider), pool_client=pool_client
        )

    with pytest.raises(ToolError, match="confirm_gpu"):
        measure.command_smoke(_args(root, "smoke", "local"), stage_builder=build)
    with pytest.raises(ToolError, match="not_the_vlm_role"):
        measure.command_smoke(_args(root, "smoke", "pc_r1", confirm_gpu=True), stage_builder=build)
    # The managed pool of a real run needs the local model files; the double has none to start.
    result = measure.command_smoke(
        _args(root, "smoke", "local", confirm_gpu=True),
        stage_builder=build,
        managed_factory=lambda _: None,
    )

    run = json.loads((root / result["written"]).read_text("utf-8"))
    assert (run["kind"], run["provider_id"], run["model_id"]) == ("smoke", "local", "qwen35-2b")
    assert run["calls_dispatched"] == 20 and "ledger_before" not in run
    assert run["summary"]["verdicts"]["correct"] == 20
    assert result["written"].startswith("runs/r3-pcr2/smoke-pc_r1-")
    assert lease.left == 20


def _wire(step: Any) -> dict[str, Any]:
    """The JSON payload of a scripted Claude reply, for the local lease double."""

    return json.loads(step.content[0].text)


def test_report_pairs_the_arms_and_recomputes_the_numbers_from_the_rows(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp, day_cap=1000)
    _build_items(root)
    first = measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script({"pcr2-02": "wrong"})),
    )
    second = measure.command_judge(
        _args(root, "judge", "pc_r2", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script({"pcr2-03": "none"})),
    )

    report = measure.command_report(
        _args(root, "report", run=[first["written"], second["written"]])
    )

    assert set(report["arms"]) == {"pc_r1", "pc_r2"}
    assert report["arms"]["pc_r1"]["summary"]["verdicts"]["false_pick"] == 1
    assert report["arms"]["pc_r2"]["summary"]["verdicts"]["false_reject"] == 1
    paired = report["paired"]
    assert (paired["first"], paired["second"]) == ("pc_r1", "pc_r2")
    assert paired["only_first_correct"] == ["pcr2-03"] and paired["only_second_correct"] == [
        "pcr2-02"
    ]
    assert len(report["per_item"]) == 20 and report["items_sha256"] == ITEMS_SHA
    with pytest.raises(ToolError, match="two_runs_for_one_arm"):
        measure.command_report(_args(root, "report", run=[first["written"], first["written"]]))


def test_report_refuses_a_run_of_another_item_file(project_tmp: Path) -> None:
    root = _root(project_tmp)
    _build_items(root)
    first = measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )
    path = root / first["written"]
    run = json.loads(path.read_text("utf-8"))
    run["items_sha256"] = "0" * 64
    path.write_text(json.dumps(run), encoding="utf-8")

    with pytest.raises(ToolError, match="not_of_this_item_file"):
        measure.command_report(_args(root, "report", run=[first["written"]]))


def test_the_measuring_wrapper_records_sizes_and_failures_and_changes_nothing(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    steps = _script()
    steps[0] = message("not json at all")
    result = measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *steps),
    )

    run = json.loads((root / result["written"]).read_text("utf-8"))
    first = run["rows"][0]
    assert first["verdict"] == "reply_invalid" and first["reply_failure_code"] == "not_json"
    assert first["keyword_row"]["reply_failure"]["excerpt"] == "not json at all"
    sizes = {reply["job_id"]: reply for reply in run["replies"]}
    assert sizes["pcr2-pc_r1-pcr2-01"]["status"] == "error"
    assert sizes["pcr2-pc_r1-pcr2-01"]["bytes"] == len("not json at all")
    assert sizes["pcr2-pc_r1-pcr2-02"]["status"] == "reply"
    # A refused reply is not repaired: the invalid first reply still cost exactly one call.
    assert run["calls_dispatched"] == run["ledger_after"]["window"]["used"] == 20


# Fix round 1: pre-flight boundaries, the harness window and the cumulative call budget.


def _plan_with_caps(*, per_day: int, per_key: int, consumed: int) -> dict[str, Any]:
    settings = _settings(PC_R1)
    claude = settings.claude
    assert claude is not None
    budget = claude.escalation.budget.model_copy(
        update={"max_calls_per_day": per_day, "max_calls_per_key_per_day": per_key}
    )
    narrow = claude.model_copy(
        update={"escalation": claude.escalation.model_copy(update={"budget": budget})}
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(generation_pipeline=settings.generation_pipeline, claude=narrow),
        project_paths=ProjectPaths(ROOT),
    )
    selection = settings.generation_pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    return measure.plan_judge(
        HARNESS,
        ITEMSET,
        measure.arm_of(HARNESS, selection),
        resolved,
        FakeLedger(counts={"consumed_or_held_24h": consumed}),  # type: ignore[arg-type]
        max_calls=20,
    )


def test_the_window_must_hold_every_planned_call_to_the_last_one() -> None:
    assert (
        _plan(FakeLedger(window=ArmWindowStatus("451", "arm", 1000, 980)))["window_calls_left"]
        == 20
    )
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan(FakeLedger(window=ArmWindowStatus("451", "arm", 1000, 981)))


def test_the_per_key_day_cap_bounds_the_run_even_when_the_per_day_cap_is_wider() -> None:
    _plan_with_caps(per_day=1000, per_key=30, consumed=10)
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan_with_caps(per_day=1000, per_key=30, consumed=11)
    # The per-day cap stays a bound of its own when the per-key one is wider.
    with pytest.raises(ToolError, match="no_clean_window"):
        _plan_with_caps(per_day=30, per_key=1000, consumed=11)


def test_the_harness_manifest_must_be_the_manifest_the_runtime_arm_pins() -> None:
    assert _plan()["window_decision"] == "451"
    other = "configs/evaluation/r3-pcr2-measure.example.yaml"

    with pytest.raises(ToolError, match="harness_manifest_is_not_the_arms_manifest"):
        _plan(profile=replace(HARNESS, manifest_path=other))


def test_the_call_budget_is_spent_across_runs_and_arms() -> None:
    first_arm = frozenset(measure.job_id_of("pc_r1", item) for item in ITEMSET.items)

    # 20 calls already held by the other arm + 20 planned = the whole budget of 40.
    assert _plan(FakeLedger(held_jobs=first_arm), names=PC_R2)["arm"] == "pc_r2"
    with pytest.raises(ToolError, match="call_budget_is_spent_across_runs"):
        _plan(
            FakeLedger(held_jobs=first_arm), names=PC_R2, profile=replace(HARNESS, call_budget=39)
        )
    # An arm that already holds a call is refused first, whatever the budget.
    with pytest.raises(ToolError, match="already_holds_a_call"):
        _plan(FakeLedger(held_jobs=first_arm))


# Fix round 1: every row is on disk before the next call; a partial run is never paired.


class InterruptingStage:
    """A labelled wrapper that fails the stage before the item number ``after`` and reports, at the
    start of every item, how many rows the journal already holds."""

    def __init__(self, inner: Any, after: int, probe: Any) -> None:
        self._inner = inner
        self._after = after
        self._probe = probe
        self._done = 0

    def new_record(self) -> Any:
        return self._inner.new_record()

    async def select(self, **kwargs: Any) -> None:
        self._probe()
        if self._done == self._after:
            raise RuntimeError("interrupted")
        self._done += 1
        await self._inner.select(**kwargs)


def _journals(root: Path) -> list[Path]:
    return sorted((root / "runs/r3-pcr2").glob("*.jsonl"))


def _journal_rows(root: Path) -> int:
    lines = _journals(root)[0].read_text("utf-8").splitlines()
    return sum(json.loads(line)["type"] == "row" for line in lines)


def _interrupted_judge(root: Path, arm: str, after: int, names: list[int]) -> None:
    builder = _claude_builder(root, *_script())

    def build(*args: Any, **kwargs: Any) -> Any:
        return InterruptingStage(
            builder(*args, **kwargs),
            after,
            lambda: names.append(_journal_rows(root) if _journals(root) else 0),
        )

    with pytest.raises(RuntimeError, match="interrupted"):
        measure.command_judge(_args(root, "judge", arm, confirm_paid=True), stage_builder=build)


def test_an_interrupted_judge_run_keeps_every_finished_row_and_the_arm_cannot_be_rerun(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    rows_on_disk: list[int] = []

    _interrupted_judge(root, "pc_r1", 7, rows_on_disk)

    # Each item started with every earlier row already on disk (not written at the end).
    assert rows_on_disk == list(range(8))
    (journal,) = _journals(root)
    assert [path.suffix for path in (root / "runs/r3-pcr2").iterdir()] == [".jsonl"]
    entries = [json.loads(line) for line in journal.read_text("utf-8").splitlines()]
    assert [entry["type"] for entry in entries] == ["header", *["begin", "row"] * 7, "begin", "end"]
    assert entries[-1] == {"type": "end", "status": "aborted", "error": "RuntimeError"}
    assert [entry["row"]["item_id"] for entry in entries if entry["type"] == "row"] == [
        item.item_id for item in ITEMSET.items[:7]
    ]
    assert sum(entry["calls_dispatched"] for entry in entries if entry["type"] == "row") == 7
    # The seven booked calls stay in the ledger: the arm is not run again.
    with pytest.raises(ToolError, match="already_holds_a_call"):
        measure.command_judge(
            _args(root, "judge", "pc_r1", confirm_paid=True),
            stage_builder=_claude_builder(root, *_script()),
        )


def test_every_journal_line_is_flushed_and_fsynced(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    synced: list[int] = []
    monkeypatch.setattr(measure, "os", SimpleNamespace(fsync=synced.append))

    measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )

    lines = _journals(root)[0].read_text("utf-8").splitlines()
    assert len(lines) == 1 + 2 * 20 + 1 == len(synced)


def test_a_complete_journal_rebuilds_the_run_document_that_was_written(project_tmp: Path) -> None:
    root = _root(project_tmp)
    _build_items(root)
    result = measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script({"pcr2-02": "wrong"})),
    )

    written = json.loads((root / result["written"]).read_text("utf-8"))
    rebuilt = measure.run_from_journal(_journals(root)[0].read_bytes(), ITEMSET)

    assert written["status"] == rebuilt["status"] == "complete"
    assert json.loads(measure._json_bytes(rebuilt)) == written
    assert written["interrupted_item"] is None and written["rows"][1]["verdict"] == "false_pick"


def test_report_reads_a_partial_journal_as_partial_and_never_pairs_it(project_tmp: Path) -> None:
    root = _root(project_tmp, day_cap=1000)
    _build_items(root)
    _interrupted_judge(root, "pc_r1", 5, [])
    second = measure.command_judge(
        _args(root, "judge", "pc_r2", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )
    journal = _journals(root)[0].relative_to(root).as_posix()

    report = measure.command_report(_args(root, "report", run=[journal, second["written"]]))

    partial = report["arms"]["pc_r1"]
    assert (partial["status"], partial["stop"], partial["calls_dispatched"]) == (
        "partial",
        "RuntimeError",
        5,
    )
    assert partial["interrupted_item"] == "pcr2-06" and partial["summary"]["items"] == 5
    assert partial["not_run"] == [f"pcr2-{n:02d}" for n in range(7, 21)]
    assert report["arms"]["pc_r2"]["status"] == "complete"
    assert report["paired"] is None and report["paired_refused"] == "a_run_is_partial"
    # The same journal alone is a labelled partial report, not a refusal.
    assert measure.command_report(_args(root, "report", run=[journal]))["paired_refused"] is None


def test_a_torn_last_line_is_dropped_and_the_run_is_partial(project_tmp: Path) -> None:
    root = _root(project_tmp)
    _build_items(root)
    measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )
    lines = _journals(root)[0].read_bytes().split(b"\n")
    # [header, (begin, row) x 20, end, ""]: cut the last row in half and drop the end line.
    torn = b"\n".join(lines[:-3]) + b"\n" + lines[-3][:40]

    run = measure.run_from_journal(torn, ITEMSET)

    assert (run["status"], run["stop"], run["interrupted_item"]) == (
        "partial",
        "interrupted",
        "pcr2-20",
    )
    assert len(run["rows"]) == 19 and run["not_run"] == []


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda lines: [b"not json", *lines[1:]], id="header-not-json"),
        pytest.param(lambda lines: lines[1:], id="header-missing"),
        pytest.param(lambda lines: [*lines[:3], b"garbage", *lines[3:]], id="middle-line"),
        pytest.param(lambda lines: [*lines[:2], lines[1], *lines[2:]], id="begin-repeated"),
        pytest.param(lambda lines: [lines[0], lines[2], *lines[3:]], id="row-without-begin"),
        pytest.param(lambda lines: [*lines, lines[-1]], id="line-after-end"),
        pytest.param(lambda lines: [*lines[:-2], lines[-1]], id="complete-end-missing-row"),
        pytest.param(
            lambda lines: [lines[0].replace(b"journal-v1", b"journal-v9"), *lines[1:]], id="schema"
        ),
    ],
)
def test_a_corrupt_journal_is_refused(project_tmp: Path, edit: Any) -> None:
    root = _root(project_tmp)
    _build_items(root)
    measure.command_judge(
        _args(root, "judge", "pc_r1", confirm_paid=True),
        stage_builder=_claude_builder(root, *_script()),
    )
    lines = _journals(root)[0].read_bytes().split(b"\n")[:-1]

    with pytest.raises(ToolError, match="journal_is_corrupt"):
        measure.run_from_journal(b"\n".join(edit(lines)) + b"\n", ITEMSET)


# Fix round 1: a report never sets one provider's, model's or window's arm beside another's.


def _row(item_id: str, verdict: str = "correct", outcome: str = "selected") -> dict[str, Any]:
    return {
        "item_id": item_id,
        "verdict": verdict,
        "gated": True,
        "context_dependent": False,
        "pick": None,
        "gold_in_pool": None,
        "reply_failure_code": None,
        "outcome": outcome,
        "refusal": None,
    }


IDS = tuple(item.item_id for item in ITEMSET.items)


def _header(arm_name: str = "pc_r1") -> dict[str, Any]:
    selection = SimpleNamespace(
        provider_id="claude", model_id="claude-haiku-5-5", reply_excerpt_bytes=16384
    )
    arm = measure.ArmSpec(arm_name, "concept_select_guard_pc_r1", "0" * 64, ("same",), "none")
    return measure.run_header(
        "judge", ITEMSET, arm, selection, window_decision="451", ledger_before=None
    )


def _run(arm_name: str = "pc_r1", *, rows: tuple[str, ...] = IDS, **edits: Any) -> dict[str, Any]:
    """An honest run: it judged ``rows`` (a prefix of the items) and, short of all, stopped after
    the last one on a spent window, listing the rest as ``not_run``."""

    rest = [item_id for item_id in IDS if item_id not in rows]
    document = measure.run_document(
        _header(arm_name),
        status="complete",
        rows=[
            _row(
                item_id, outcome="window_exhausted" if rest and item_id == rows[-1] else "selected"
            )
            for item_id in rows
        ],
        replies=[],
        not_run=rest,
        stop="window_exhausted" if rest else None,
        calls_dispatched=len(rows),
        calls_ok=len(rows),
        seconds=1.0,
        tail={"ledger_after": None},
    )
    return {**document, **edits}


def test_two_runs_of_one_kind_provider_model_and_window_are_paired() -> None:
    report = measure.build_report([_run("pc_r1"), _run("pc_r2")], ITEMSET)

    assert report["paired"]["both_correct"] == list(IDS) and report["paired_refused"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("kind", "smoke", id="kind"),
        pytest.param("provider_id", "local", id="provider"),
        pytest.param("model_id", "qwen35-2b", id="model"),
        pytest.param("window_decision", "439", id="window"),
        pytest.param("window_decision", None, id="no-window"),
    ],
)
@pytest.mark.parametrize("position", [1, 2], ids=["second", "third"])
def test_runs_that_differ_in_a_compared_field_are_refused_whatever_their_position(
    field: str, value: Any, position: int
) -> None:
    runs = [_run("pc_r1"), _run("pc_r2"), _run("pc_r3")][: position + 1]
    runs[position] = {**runs[position], field: value}

    with pytest.raises(ToolError, match=f"runs_differ_in_{field}"):
        measure.build_report(runs, ITEMSET)


def test_a_run_of_another_item_file_is_refused_in_any_position() -> None:
    with pytest.raises(ToolError, match="not_of_this_item_file"):
        measure.build_report([_run("pc_r1"), _run("pc_r2", items_sha256="0" * 64)], ITEMSET)


@pytest.mark.parametrize("key", ["status", "kind", "interrupted_item", "rows"])
def test_a_run_missing_a_required_key_is_malformed(key: str) -> None:
    run = _run()
    del run[key]

    with pytest.raises(ToolError, match="run_is_malformed"):
        measure.build_report([run], ITEMSET)
    with pytest.raises(ToolError, match="run_is_malformed"):
        measure.build_report([{**_run(), "status": "done"}], ITEMSET)


# Fix round 2: a run is complete only if its own rows prove it, never by its status or end line.


def test_two_runs_that_stopped_early_are_listed_but_never_paired() -> None:
    first = _run("pc_r1", rows=IDS[:5])
    second = _run("pc_r2", rows=IDS[:5])

    report = measure.build_report([first, second], ITEMSET)

    assert report["paired"] is None and report["paired_refused"] == "a_run_stopped_early"
    assert report["arms"]["pc_r1"]["not_run"] == list(IDS[5:])
    # One run that judged everything beside one that stopped early is not paired either.
    mixed = measure.build_report([_run("pc_r1"), second], ITEMSET)
    assert mixed["paired"] is None and mixed["paired_refused"] == "a_run_stopped_early"


def test_a_stop_at_the_last_item_still_judged_every_item_and_is_paired() -> None:
    last = {
        "stop": "window_exhausted",
        "rows": [*_run()["rows"][:-1], _row(IDS[-1], "x", "window_exhausted")],
    }

    report = measure.build_report([{**_run("pc_r1"), **last}, _run("pc_r2")], ITEMSET)

    assert report["paired"] is not None and report["paired_refused"] is None


def test_three_or_more_runs_are_listed_with_a_named_reason_for_not_pairing() -> None:
    report = measure.build_report([_run("pc_r1"), _run("pc_r2"), _run("pc_r3")], ITEMSET)

    assert report["paired"] is None and report["paired_refused"] == "more_than_two_runs"
    assert set(report["arms"]) == {"pc_r1", "pc_r2", "pc_r3"}


def _three(**edits: Any) -> dict[str, Any]:
    return _run(rows=IDS[:3], **edits)


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(_three(not_run=[], stop=None), id="missing-rows"),
        pytest.param(_three(stop=None), id="not-run-without-a-stop"),
        pytest.param(_three(not_run=list(IDS[2:])), id="not-run-overlaps-a-row"),
        pytest.param(_three(not_run=[*IDS[3:], "pcr2-99"]), id="unknown-not-run-id"),
        pytest.param(_three(not_run=[*IDS[3:], IDS[3]]), id="not-run-repeats-an-id"),
        pytest.param(_run(stop="window_exhausted"), id="stop-with-an-empty-not-run"),
        pytest.param(_run(stop="budget_exhausted", not_run=[]), id="stop-the-rows-do-not-give"),
        pytest.param(_run(rows=(*IDS, IDS[0]), not_run=[]), id="duplicate-row"),
        pytest.param(_run(rows=(*IDS[:-1], "pcr2-99")), id="row-outside-the-item-file"),
        pytest.param(
            {**_run(), "rows": [_row(IDS[0], outcome="window_exhausted"), *_run()["rows"][1:]]},
            id="stop-row-not-last",
        ),
        pytest.param(
            {**_run(status="partial"), "rows": [_row(IDS[0]), _row(IDS[0])]}, id="partial-duplicate"
        ),
    ],
)
def test_a_run_document_whose_rows_do_not_prove_its_status_is_refused(run: dict[str, Any]) -> None:
    with pytest.raises(ToolError, match="run_rows_disagree_with_status"):
        measure.build_report([run], ITEMSET)


@pytest.mark.parametrize(
    "edits",
    [
        pytest.param({"not_run": [1]}, id="not-run-id-not-a-string"),
        pytest.param({"not_run": "pcr2-02"}, id="not-run-not-a-list"),
        pytest.param({"stop": 3}, id="stop-not-a-string"),
        pytest.param({"arm": ["pc_r1"]}, id="arm-not-a-string"),
        pytest.param({"rows": [{"item_id": IDS[0]}]}, id="row-without-a-verdict"),
        pytest.param({"rows": [{**_row(IDS[0]), "item_id": 1}]}, id="row-id-not-a-string"),
    ],
)
def test_a_run_document_of_the_wrong_shape_is_malformed_not_a_crash(edits: dict[str, Any]) -> None:
    with pytest.raises(ToolError, match="run_is_malformed"):
        measure.build_report([_run(**edits)], ITEMSET)


def test_the_honest_early_stop_run_is_complete_by_its_rows() -> None:
    report = measure.build_report([_run(rows=IDS[:4])], ITEMSET)

    arm = report["arms"]["pc_r1"]
    assert (arm["status"], arm["stop"], arm["not_run"]) == (
        "complete",
        "window_exhausted",
        list(IDS[4:]),
    )


def _full_row(item_id: str, outcome: str = "selected") -> dict[str, Any]:
    return {**_row(item_id, outcome=outcome), "case": "case", "kind": "exact", "keyword_row": None}


def _journal(
    rows: tuple[str, ...], end: dict[str, Any] | None, *, stop_at: str | None = None
) -> bytes:
    lines: list[dict[str, Any]] = [
        {"type": "header", "schema": measure.JOURNAL_SCHEMA, "run": _header()}
    ]
    for item_id in rows:
        lines.append({"type": "begin", "item_id": item_id})
        lines.append(
            {
                "type": "row",
                "row": _full_row(item_id, "window_exhausted" if item_id == stop_at else "selected"),
                "calls_dispatched": 1,
                "calls_ok": 1,
                "replies": [],
            }
        )
    if end is not None:
        lines.append({"type": "end", "status": "complete", "seconds": 1.0, "extra": {}, **end})
    return b"".join(json.dumps(line).encode("utf-8") + b"\n" for line in lines)


def test_an_end_line_the_rows_prove_makes_the_journal_complete() -> None:
    whole = measure.run_from_journal(_journal(IDS, {"stop": None, "not_run": []}), ITEMSET)
    early = measure.run_from_journal(
        _journal(IDS[:3], {"stop": "window_exhausted", "not_run": list(IDS[3:])}, stop_at=IDS[2]),
        ITEMSET,
    )

    assert (whole["status"], early["status"]) == ("complete", "complete")
    assert early["not_run"] == list(IDS[3:]) and len(early["rows"]) == 3


@pytest.mark.parametrize(
    ("rows", "end"),
    [
        pytest.param(IDS[:3], {"stop": None, "not_run": []}, id="missing-rows"),
        pytest.param(
            IDS[:3], {"stop": None, "not_run": list(IDS[3:])}, id="not-run-without-a-stop"
        ),
        pytest.param(IDS[:3], {"stop": "window_exhausted", "not_run": list(IDS[2:])}, id="overlap"),
        pytest.param(IDS, {"stop": None, "not_run": ["pcr2-99"]}, id="unknown-id"),
        pytest.param(IDS, {"stop": "window_exhausted", "not_run": []}, id="stop-with-no-not-run"),
        pytest.param(
            IDS[:3], {"stop": "window_exhausted", "not_run": list(IDS[3:])}, id="stop-without-a-row"
        ),
    ],
)
def test_an_end_line_that_disagrees_with_the_rows_is_refused(
    rows: tuple[str, ...], end: dict[str, Any]
) -> None:
    with pytest.raises(ToolError, match="journal_end_disagrees_with_rows"):
        measure.run_from_journal(_journal(rows, end), ITEMSET)


@pytest.mark.parametrize(
    "end",
    [
        pytest.param({"stop": None, "not_run": [1]}, id="not-run-id-not-a-string"),
        pytest.param({"stop": None, "not_run": [], "seconds": "fast"}, id="seconds-a-string"),
        pytest.param({"stop": None, "not_run": [], "seconds": True}, id="seconds-a-bool"),
        pytest.param({"stop": None, "not_run": [], "seconds": float("nan")}, id="seconds-nan"),
        pytest.param({"stop": 3, "not_run": []}, id="stop-not-a-string"),
        pytest.param({"stop": None, "not_run": [], "extra": {"rows": []}}, id="extra-hides-rows"),
    ],
)
def test_an_end_line_of_the_wrong_shape_is_a_corrupt_journal(end: dict[str, Any]) -> None:
    with pytest.raises(ToolError, match="journal_is_corrupt"):
        measure.run_from_journal(_journal(IDS, end), ITEMSET)


def test_the_manifest_must_be_exactly_the_item_prompts_not_a_set_that_admits_them() -> None:
    manifest_439 = "configs/evaluation/haiku-arm-jobs-439-20261021.json"
    window_439 = replace(HARNESS, window_decision="439", manifest_path=manifest_439)
    resolved = _resolved(BASE)
    arm_manifest = load_arm_job_manifest(
        resolved.project_paths,
        resolved.settings.claude.escalation.primary_vlm_arm,
        ArmLimits.of(resolved.settings.claude),
    )
    # The probe: the items whose prompts the run-439 manifest admits (a subset of the 20) make an
    # item file that manifest admits whole, and it is the runtime arm's own pin.
    admitted = tuple(
        item
        for item in ITEMSET.items
        if arm_manifest.admits(mode="generate", original_sha256=item.prompt_sha256)
    )
    subset = replace(ITEMSET, items=admitted)

    assert 0 < len(admitted) < len(ITEMSET.items) and len(arm_manifest.jobs) > len(admitted)
    with pytest.raises(ToolError, match="harness_manifest_is_not_the_item_set"):
        _plan(names=BASE, profile=window_439, itemset=subset, max_calls=len(admitted))


def test_a_journal_is_chosen_by_its_suffix_whatever_the_case_and_a_bad_json_run_is_closed(
    project_tmp: Path,
) -> None:
    root = _root(project_tmp)
    _build_items(root)
    folder = root / "runs/r3-pcr2"
    folder.mkdir(parents=True)
    (folder / "partial.JSONL").write_bytes(_journal(IDS[:2], None))
    (folder / "broken.json").write_bytes(b"{not json")
    (folder / "deep.json").write_bytes(b"[" * 100000)

    report = measure.command_report(_args(root, "report", run=["runs/r3-pcr2/partial.JSONL"]))

    assert report["arms"]["pc_r1"]["status"] == "partial"
    for name in ("broken.json", "deep.json"):
        with pytest.raises(ToolError, match="run_file_is_not_valid_json"):
            measure.command_report(_args(root, "report", run=[f"runs/r3-pcr2/{name}"]))
