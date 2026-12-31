"""CPU contracts for Route A batching with scripted transports and synthetic pools."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_pool_contracts import CONCEPT_POOL_CONTRACT_V2
from image_correction.concept_selection_prompts import (
    BATCH_PROMPT_ID,
    BATCH_PROMPT_SHA256,
    CONTEXT_REGISTRY,
    JUDGED_USE_PROMPT_ID,
    batch_roster,
    parse_batch_reply,
)
from image_correction.concept_selection_schema import (
    BATCH_PAYLOAD_TOO_LARGE,
    BATCH_RECORD_DIGEST,
    JOB_CAP,
    MODEL_UNVERIFIED,
    PICKED_NONE,
    POOL_TOO_LARGE,
    REPLY_INVALID,
    RESUMED_JOB,
    ConceptSelectionRecord,
    parse_record,
)
from image_correction.config import GenerationConceptSelectionSettings, RuntimeSettings
from image_correction.generation_concept_selection import ConceptSelectionStage, PromptSources
from image_correction.generation_pipeline import _bind_selection_record
from scripts.r3_e2e.preflight_check import (
    KIND_GENERATION,
    ProfileView,
    RouteAProfile,
    _CheckError,
    check_route_a,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import message
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, overlay_values, stage_for
from tests.unit.test_generation_concept_selection import run
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart
from tests.unit.test_openai_vlm import (
    ORIGINAL as OPENAI_ORIGINAL,
)
from tests.unit.test_openai_vlm import build_provider, mock_sdk
from tests.unit.test_openai_vlm import profile as openai_profile
from tests.unit.test_r3_e2e_preflight import config as preflight_config
from tests.unit.test_route_a_pipeline import RealStageStages, route_a_setup
from tests.unit.test_route_a_provider import Lease, VlmClientDouble, good, local_stage, owned

pytestmark = pytest.mark.usefixtures("no_network")

LIMITS = {
    "max_keywords_per_call": 3,
    "max_candidates_per_call": 6,
    "max_payload_characters": 4096,
    "on_invalid_reply": "no_pick",
}


def settings_changes(**limits: object) -> dict[str, Any]:
    return {
        "batch": LIMITS | limits,
        "prompt_id": BATCH_PROMPT_ID,
        "prompt_sha256": BATCH_PROMPT_SHA256,
    }


def response(counts: list[int], *, none: str | None = None) -> dict[str, Any]:
    return {
        key: {
            "reading": "Synthetic reading",
            "relations": {
                candidate: "same" if index == 0 and key != none else "unrelated"
                for index, candidate in enumerate(candidates)
            },
        }
        for key, candidates in batch_roster(counts).items()
    }


@pytest.fixture
def pool() -> PoolDouble:
    return PoolDouble(pools={keyword(i).query: [concept(i), concept(i + 10)] for i in range(1, 4)})


@pytest.mark.asyncio
async def test_three_keywords_send_one_scoped_request_and_abstain_locally(pool: PoolDouble) -> None:
    client = VlmClientDouble(owned(json.dumps(response([2, 2, 2], none="K2"))))
    lease = Lease(client)
    stage, _ = local_stage(lease, pool=pool, **settings_changes())
    selection, record = await run(stage, 3)

    assert {key: pick.concept_id for key, pick in selection.picks.items()} == {
        "R1": "concept-1",
        "R3": "concept-3",
    }
    assert selection.outcome_for("R2") == PICKED_NONE
    assert len(client.calls) == lease.left == record.calls_dispatched == record.ledger_calls == 1
    sent = json.loads(client.calls[0]["user_text"])["keywords"]
    assert [[candidate["id"] for candidate in row["candidates"]] for row in sent] == list(
        batch_roster([2, 2, 2]).values()
    )
    assert [row["query"] for row in sent] == [keyword(i).query for i in range(1, 4)]
    parsed = parse_record(record.as_record())
    assert isinstance(parsed, ConceptSelectionRecord) and parsed.record_version == "6"
    assert parsed.batch_calls is not None
    assert parsed.batch_calls[0].keyword_ids == ["k1", "k2", "k3"]
    assert parsed.batch_calls[0].elapsed_seconds >= 0


@pytest.mark.asyncio
async def test_null_sends_the_exact_pc_r5_single_payload_three_times(pool: PoolDouble) -> None:
    client = VlmClientDouble(owned(good("C1")))
    single = CONTEXT_REGISTRY[JUDGED_USE_PROMPT_ID]
    stage, _ = local_stage(
        Lease(client), pool=pool, prompt_id=single.prompt_id, prompt_sha256=single.sha256
    )
    _, record = await run(stage, 3)
    assert len(client.calls) == record.calls_ok == 3
    assert client.calls[0]["user_text"] == (
        '{"candidates":[{"description":"Concept 1 description.","id":"C1","label":"Concept 1"},'
        '{"description":"Concept 11 description.","id":"C2","label":"Concept 11"}],'
        '"judged_use":null,"query":"lantern 1","restored_query":null,"task":"concept_selection"}'
    )
    document = record.as_record()
    assert document["record_version"] == "3" and "batch" not in document
    assert "batch_calls" not in document
    assert isinstance(parse_record(document), ConceptSelectionRecord)


@pytest.mark.asyncio
async def test_batch_uses_the_configured_v2_pool_request_and_representative_assets() -> None:
    pool = PoolDouble(
        default=[concept(1, ["representative-a", "representative-b"])],
        contract_version=CONCEPT_POOL_CONTRACT_V2,
    )
    client = VlmClientDouble(owned(json.dumps(response([1, 1, 1]))))
    stage, _ = local_stage(Lease(client), pool=pool, **settings_changes())
    selection, record = await run(stage, 3)
    assert {request.contract_version for request in pool.requests} == {CONCEPT_POOL_CONTRACT_V2}
    assert record.as_record()["pool_contract"] == CONCEPT_POOL_CONTRACT_V2
    assert len(selection.picks) == 3
    assert selection.picks["R1"].asset_ids == ("representative-a", "representative-b")


@pytest.mark.asyncio
async def test_claude_messages_double_books_one_call_and_resume_cannot_respend(
    project_tmp: Path, pool: PoolDouble
) -> None:
    stage, _, client, _ = stage_for(
        project_tmp,
        message(json.dumps(response([2, 2, 2]))),
        pool=pool,
        selection=settings_changes(),
    )
    selection, record = await run(stage, 3)
    assert len(selection.picks) == 3
    assert record.calls_ok == record.ledger_calls == len(client.calls) == 1
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)
    resumed, new_record = await run(stage, 3)
    assert set(resumed.outcomes.values()) == {RESUMED_JOB}
    assert new_record.calls_dispatched == 0 and len(client.calls) == 1


@pytest.mark.asyncio
async def test_openai_sdk_transport_double_projects_the_batch_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pool: PoolDouble
) -> None:
    provider = build_provider(tmp_path, monkeypatch, selection_updates=settings_changes())
    calls = mock_sdk(
        monkeypatch,
        [
            {
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "id": "msg1",
                        "content": [
                            {"type": "output_text", "text": json.dumps(response([2, 2, 2]))}
                        ],
                    }
                ]
            }
        ],
    )
    assert provider._selection is not None
    stage = ConceptSelectionStage(settings=provider._selection, provider=provider, pool_client=pool)
    record = stage.new_record()
    selection = await stage.select(
        job_id="job",
        allow_cloud=True,
        original_prompt_sha256=OPENAI_ORIGINAL,
        keywords=[keyword(i) for i in range(1, 4)],
        record=record,
    )
    assert len(selection.picks) == 3
    assert len(calls) == record.calls_ok == record.ledger_calls == 1
    assert calls[0]["text"]["format"]["schema"]["required"] == ["K1", "K2", "K3"]
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)


@pytest.mark.parametrize(
    "limits",
    [
        {"max_keywords_per_call": 2},
        {"max_candidates_per_call": 4},
        {"max_payload_characters": 575},
    ],
    ids=["keywords", "candidates", "characters"],
)
@pytest.mark.asyncio
async def test_each_bound_splits_without_cutting_any_candidate(
    pool: PoolDouble, limits: dict[str, object]
) -> None:
    client = VlmClientDouble(owned(json.dumps(response([2, 2]))), owned(json.dumps(response([2]))))
    stage, _ = local_stage(Lease(client), pool=pool, **settings_changes(**limits))
    selection, record = await run(stage, 3)
    assert len(selection.picks) == 3
    assert [call["keyword_ids"] for call in record.batch_calls] == [["k1", "k2"], ["k3"]]


@pytest.mark.parametrize(
    ("limits", "refusal"),
    [
        ({"max_candidates_per_call": 1}, POOL_TOO_LARGE),
        ({"max_payload_characters": 1}, BATCH_PAYLOAD_TOO_LARGE),
    ],
)
@pytest.mark.asyncio
async def test_a_pool_that_cannot_fit_by_itself_is_refused_without_spend(
    pool: PoolDouble, limits: dict[str, object], refusal: str
) -> None:
    client = VlmClientDouble()
    stage, _ = local_stage(Lease(client), pool=pool, **settings_changes(**limits))
    selection, record = await run(stage, 1)
    assert not client.calls and not record.batch_calls
    assert selection.outcome_for("R1") == refusal


@pytest.mark.asyncio
async def test_score_order_is_spent_under_the_call_cap(pool: PoolDouble) -> None:
    pool.top_scores[keyword(3).query] = 0.95
    client = VlmClientDouble(owned(json.dumps(response([2, 2]))))
    stage, _ = local_stage(
        Lease(client),
        pool=pool,
        order_policy="score_desc",
        max_calls_per_job=1,
        **settings_changes(max_keywords_per_call=2),
    )
    selection, record = await run(stage, 3)
    assert record.batch_calls[0]["keyword_ids"] == ["k3", "k1"]
    assert selection.outcome_for("R2") == JOB_CAP and len(selection.picks) == 2
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)


@pytest.mark.asyncio
async def test_split_retries_spend_the_remaining_cap_without_salvaging_partial_reply(
    pool: PoolDouble,
) -> None:
    client = VlmClientDouble(owned(json.dumps(response([2, 2]))), owned(good("C2")))
    stage, _ = local_stage(
        Lease(client),
        pool=pool,
        max_calls_per_job=2,
        **settings_changes(on_invalid_reply="split_to_single"),
    )
    selection, record = await run(stage, 3)
    assert selection.picks["R1"].concept_id == "concept-11"
    assert [selection.outcome_for(key) for key in ("R2", "R3")] == [REPLY_INVALID] * 2
    assert [row.detail for row in record.keywords[1:]] == [JOB_CAP, JOB_CAP]
    assert [call["form"] for call in record.batch_calls] == ["batch", "single"]
    assert [row.calls for row in record.keywords] == [2, 1, 1]
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)


@pytest.mark.asyncio
async def test_invalid_batch_and_unverified_identity_yield_no_picks(pool: PoolDouble) -> None:
    settings = settings_changes()
    client = VlmClientDouble(owned(json.dumps(response([2, 2]))))
    stage, _ = local_stage(Lease(client), pool=pool, **settings)
    selection, record = await run(stage, 3)
    assert not selection.picks and set(selection.outcomes.values()) == {REPLY_INVALID}
    assert all(
        row.reply_failure and row.reply_failure["code"] == "schema_violation:keys"
        for row in record.keywords
    )

    client = VlmClientDouble(owned(json.dumps(response([2, 2, 2])), identity=None))
    stage, _ = local_stage(Lease(client), pool=pool, **settings)
    selection, _ = await run(stage, 3)
    assert not selection.picks and set(selection.outcomes.values()) == {MODEL_UNVERIFIED}


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["lantern", "red lantern"])
async def test_batch_preserves_the_exact_pc_r5_occurrence_and_context(query: str) -> None:
    text = "Skip lantern. Hang a lantern."
    items = [replace(keyword(1, query), source_span=(21, 28), source_span_text="lantern")]
    sources = PromptSources(
        texts={"original": text}, sha256={"original": hashlib.sha256(text.encode()).hexdigest()}
    )
    client = VlmClientDouble(owned(json.dumps(response([1]))))
    stage, _ = local_stage(
        Lease(client),
        pool=PoolDouble(default=[concept(1)]),
        context_mode="keyword_sentence",
        **settings_changes(),
    )
    await run(stage, items, sources=sources)
    payload = json.loads(client.calls[0]["user_text"])["keywords"][0]
    assert payload["query"] == query
    assert payload["judged_use"] == {
        "before": "Hang a ",
        "text": "lantern",
        "after": ".",
        "source_start": 21,
    }


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_keyword",
        "foreign_keyword",
        "duplicate_keyword",
        "confusable_keyword",
        "foreign_candidate",
        "duplicate_candidate",
        "missing_candidate",
        "explicit_pick",
        "surrogate",
        "extra_root",
        "depth",
        "overflow",
        "scalar",
    ],
)
def test_malformed_batch_replies_refuse_every_keyword(mutation: str) -> None:
    value = response([2, 1])
    original = json.dumps(value)
    variants = {
        "missing_keyword": json.dumps({"K1": value["K1"]}),
        "foreign_keyword": original.replace('"K2"', '"K3"'),
        "duplicate_keyword": original.replace('"K2"', '"K1"'),
        "confusable_keyword": original.replace('"K2"', '"\uff2b2"'),
        "foreign_candidate": original.replace('"K2C1"', '"K1C1"'),
        "duplicate_candidate": original.replace('"K1C2"', '"K1C1"'),
        "missing_candidate": original.replace(', "K1C2": "unrelated"', ""),
        "explicit_pick": original.replace('"reading":', '"picks": ["K1C1"], "reading":', 1),
        "surrogate": original.replace("Synthetic reading", r"\ud800", 1),
        "extra_root": original[:-1] + ', "extra": false}',
        "depth": "[" * 40 + "]" * 40,
        "overflow": original + " " * 65_536,
        "scalar": "0",
    }
    reply, code = parse_batch_reply(variants[mutation], batch_roster([2, 1]), 100, ("same",))
    assert reply is None and code is not None


JSON = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.text()),
    lambda leaf: st.one_of(st.lists(leaf), st.dictionaries(st.text(), leaf)),
    max_leaves=20,
)


@given(st.one_of(st.text(), JSON.map(json.dumps), st.just(json.dumps(response([2, 1])))))
def test_batch_parser_either_refuses_or_returns_exactly_the_allowed_roster(text: str) -> None:
    roster = batch_roster([2, 1])
    result, code = parse_batch_reply(text, roster, 100, ("same",))
    if result is None:
        assert code is not None
        return
    assert code is None and list(result) == list(roster)
    for key, reply in result.items():
        assert set(reply.relations) == set(roster[key])
        assert reply.picks == tuple(wire for wire in roster[key] if reply.relations[wire] == "same")


@pytest.mark.parametrize("field", LIMITS)
@pytest.mark.parametrize("missing", [False, True], ids=["invalid", "missing"])
def test_every_batch_limit_is_required_and_strict(field: str, missing: bool) -> None:
    raw = overlay_values() | settings_changes()
    if missing:
        del raw["batch"][field]
    else:
        raw["batch"][field] = "retry_forever" if field == "on_invalid_reply" else 0
    with pytest.raises(ValidationError, match=field):
        GenerationConceptSelectionSettings.model_validate(raw)


def test_prompt_digest_and_batch_form_must_agree() -> None:
    assert BATCH_PROMPT_SHA256 == "da82e1830884338f82be3047345104e0f3f281440adeb83c4c3686a883a38937"
    raw = overlay_values() | settings_changes()
    with pytest.raises(ValidationError, match="pinned batch prompt"):
        GenerationConceptSelectionSettings.model_validate(raw | {"prompt_sha256": "f" * 64})
    with pytest.raises(ValidationError, match="unregistered selection prompt"):
        GenerationConceptSelectionSettings.model_validate(raw | {"batch": None})
    with pytest.raises(ValidationError, match="does not support batches"):
        GenerationConceptSelectionSettings.model_validate(raw | {"provider_id": "gemini"})


def test_roles_that_cannot_carry_the_batch_are_refused_at_load() -> None:
    raw = openai_profile()
    raw["generation_pipeline"]["retrieval"]["concept_selection"].update(settings_changes())
    RuntimeSettings.model_validate(raw)
    role = raw["vlm_role_backends"].pop("concept_select")
    with pytest.raises(ValidationError, match="matching named concept_select backend"):
        RuntimeSettings.model_validate(raw)
    raw["vlm_role_backends"]["concept_select"] = role
    configured = raw["generation_pipeline"]["retrieval"]["concept_selection"]
    configured.update(settings_changes(max_keywords_per_call=201, max_candidates_per_call=201))
    with pytest.raises(ValidationError, match="batch schema enum size"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_replay_and_retrieval_receipt_bind_call_membership_and_reply(
    pool: PoolDouble,
) -> None:
    client = VlmClientDouble(owned(json.dumps(response([2, 2, 2], none="K2"))))
    stage, _ = local_stage(Lease(client), pool=pool, **settings_changes())
    _, run_record = await run(stage, 3)
    raw = run_record.as_record()
    for mutation in ("keyword_ids", "reply_sha256", "batch_id", "user_text_sha256"):
        corrupt = deepcopy(raw)
        values = corrupt["batch_calls"][0]
        values[mutation] = (
            list(reversed(values[mutation])) if mutation == "keyword_ids" else "f" * 64
        )
        with pytest.raises(ValidationError):
            parse_record(corrupt)
    stage_profile = RouteAProfile(
        **{
            key: getattr(run_record, key)
            for key in (
                "label",
                "provider_id",
                "model_id",
                "arm_role",
                "prompt_id",
                "prompt_sha256",
                "pick_relations",
                "order_policy",
                "context_mode",
                "context_max_characters",
                "missing_context",
                "pool_concurrency",
                "reply_excerpt_bytes",
                "vlm_stage",
                "batch",
            )
        },
        max_calls_per_job=raw["max_calls_per_job"],
        window_key=None,
    )
    profile = ProfileView("f" * 64, "local", "test-model", route_a=stage_profile)
    record = {
        "concept_selection": raw,
        "retrieval": {"bundle_sha256": "b" * 64, "stages": {}},
    }
    _bind_selection_record(record)
    assert BATCH_RECORD_DIGEST in record["retrieval"]["stages"]
    job = {"record": record}
    config = preflight_config(route_a_min_bound_keywords=0)
    check_route_a(job, KIND_GENERATION, profile, config)
    record["concept_selection"]["batch_calls"][0]["elapsed_seconds"] = 55.0
    with pytest.raises(_CheckError, match="route_a_record_invalid"):
        check_route_a(job, KIND_GENERATION, profile, config)


@pytest.mark.parametrize("tampered", [False, True], ids=["intact", "altered-reply-digest"])
@pytest.mark.asyncio
async def test_job_resume_checks_the_frozen_batch_record(tmp_path: Path, tampered: bool) -> None:
    updates = settings_changes()
    settings, _, knowledge = route_a_setup(**updates)
    result = response([1, 1], none="K2")
    result["K1"]["relations"]["K1C1"] = "unrelated"
    stage, _, _, _ = stage_for(
        tmp_path / "selector", message(json.dumps(result)), selection=updates
    )
    first = RealStageStages(settings, stage, knowledge, keywords=2)
    crashed = await crash(tmp_path, at="prepare", settings=settings, stages=first)
    record = job_of(crashed).record
    assert record["concept_selection"]["calls_ok"] == 1
    assert BATCH_RECORD_DIGEST in record["retrieval"]["stages"]
    if tampered:
        block = record["concept_selection"]
        block["batch_calls"][0]["reply_sha256"] = "f" * 64
        for row in block["keywords"]:
            row["reply_sha256"] = "f" * 64
        assert isinstance(parse_record(block), ConceptSelectionRecord)
        with closing(sqlite3.connect(crashed.store.database_path, isolation_level=None)) as db:
            db.execute(
                "UPDATE generation_jobs SET record_json=? WHERE job_id=?",
                (json.dumps(record), crashed.job_id),
            )
    service, resumed, _ = await restart(crashed, tmp_path)
    try:
        assert "select_concepts" not in resumed.names()
        assert (job_of(crashed).reason_code == "resume_retrieval_unavailable") == tampered
        assert ("generate_call" in resumed.names()) != tampered
    finally:
        await service.aclose()
