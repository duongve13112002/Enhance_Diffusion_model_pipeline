"""T-LANG-MODEL-FIRST B3: the independent readers are provider-aware and report their relation.

Decision 589 (the reader's model is a profile choice), 454 (a model name is only a name) and 528
(one model may plan and read, the evidence says ``same_model``, an admin may require another). The
provider tests drive the REAL cloud audit clients over labelled SDK doubles (no network, no paid
call): one tracked test per provider, each counting the ledger rows the reader spent.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_provider_clients import (
    GEMINI_AUDIT_CALL_PREFIX,
    GEMINI_READER_CALL_PREFIX,
    gemini_audit_client_context,
)
from image_correction.auto_reference_negation_judge import (
    NegationJudgeError,
    run_negation_judgement,
)
from image_correction.config import ImageReaderSettings, ReviewedSecondReaderSettings
from image_correction.image_references import image_reader_questions
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientError
from image_correction.reader_judges import (
    ReaderIdentity,
    bound_reader_request_policy,
    planner_identities,
    reader_identity_record,
    reader_judge,
    reader_relation,
    require_reader_independence,
)
from image_correction.requirement_runtime import ReaderStageClient, reader_from_settings
from tests.unit.audit_provider_rig import audit_ledger_row_count, claude_audit, reader_settings
from tests.unit.gemini_edit_rig import Responder, make_edit_rig
from tests.unit.test_gemini_vlm_provider import response as gemini_response
from tests.unit.test_image_references import JUDGE_ON, ledger_two, request_text

LOCAL_2B = ReaderIdentity("local", "qwen3.5-2b")
LOCAL_9B = ReaderIdentity("local", "qwen3.5-9b")
CLAUDE = ReaderIdentity("claude", "claude-haiku-5-5")
GEMINI = ReaderIdentity("gemini", "gemini-flash")


def transport_reading(
    judge: Any, *, ledger: Any, request_text: str, settings: Any, attached_images: int
) -> Any:
    """Adapter/window regressions retain their explicit negation-wire labels.

    This is not user-text clearance. The complete shared-protocol consumer is covered by
    test_model_text_reader_cloud.py and the served user-reader suites.
    """
    run = run_negation_judgement(
        judge,
        questions=image_reader_questions(attached_images),
        request_text=request_text,
        ledger=ledger,
        timeout_seconds=settings.timeout_seconds,
        owner_run_id="adapter-fixture",
    )
    verdicts = run.verdicts or {}
    return SimpleNamespace(
        confirmed=tuple(
            index
            for index in range(1, attached_images + 1)
            if verdicts.get(f"image-{index}") == "affirmed"
        ),
        calls=run.calls,
        failure=run.failure,
    )


def affirm_all() -> str:
    """The strict reply of a judge affirming both numbers of ``ledger_two`` (labelled double)."""

    digest = hashlib.sha256(request_text().encode("utf-8")).hexdigest()
    return json.dumps(
        {
            "request_sha256": digest,
            "verdicts": [
                {
                    "keyword_id": f"N{index}",
                    "verdict": "affirmed" if index in (2, 5) else "negated",
                    "reason": "r",
                }
                for index in range(1, 6)
            ],
        }
    )


# ---- the relation and the independence refusal -----------------------------------------------


@pytest.mark.parametrize(
    ("reader", "planners", "relation"),
    [
        (LOCAL_2B, [LOCAL_2B], "same_model"),
        (LOCAL_9B, [LOCAL_2B], "same_provider_different_model"),
        (CLAUDE, [LOCAL_2B], "different_provider"),
        (GEMINI, [LOCAL_2B, CLAUDE], "different_provider"),
        # Any planner chain member that is the reader's model makes the reader the planner's.
        (CLAUDE, [LOCAL_2B, CLAUDE], "same_model"),
        (LOCAL_9B, [LOCAL_2B, CLAUDE, LOCAL_9B], "same_model"),
    ],
)
def test_the_relation_is_derived_from_the_configured_identities(
    reader: ReaderIdentity, planners: list[ReaderIdentity], relation: str
) -> None:
    assert reader_relation(reader, planners) == relation


def test_a_reader_with_no_planner_to_compare_with_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one planner"):
        reader_relation(LOCAL_2B, [])


@pytest.mark.parametrize("name", ["reviewed_second_reader", "image_reader"])
def test_require_different_model_refuses_only_the_planners_own_model(name: str) -> None:
    with pytest.raises(ValueError, match=rf"language_fields\.{name}\.require_different_model"):
        require_reader_independence(name, LOCAL_2B, [LOCAL_2B], require_different_model=True)
    # false allows the same model and says so; a different model passes either way.
    assert (
        require_reader_independence(name, LOCAL_2B, [LOCAL_2B], require_different_model=False)
        == "same_model"
    )
    assert (
        require_reader_independence(name, LOCAL_9B, [LOCAL_2B], require_different_model=True)
        == "same_provider_different_model"
    )


def test_the_evidence_always_states_same_model() -> None:
    same = reader_identity_record(LOCAL_2B, "same_model", require_different_model=False)
    other = reader_identity_record(CLAUDE, "different_provider", require_different_model=True)
    assert (same["same_model"], other["same_model"]) == (True, False)
    assert other == {
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "relation": "different_provider",
        "same_model": False,
        "require_different_model": True,
    }


def test_the_planner_identity_is_the_one_bound_backend() -> None:
    # Decision 1011: one planner backend, one identity; never a chain.
    assert planner_identities("local", local=LOCAL_2B, claude=CLAUDE, gemini=None) == (LOCAL_2B,)
    assert planner_identities("claude", local=LOCAL_2B, claude=CLAUDE, gemini=None) == (CLAUDE,)
    with pytest.raises(ValueError, match="no configured model identity"):
        planner_identities("gemini", local=LOCAL_2B, claude=CLAUDE, gemini=None)
    with pytest.raises(ValueError, match="no configured model identity"):
        planner_identities("local", local=None, claude=CLAUDE, gemini=None)


# ---- the factory from the profile's settings -------------------------------------------------


def second_reader(**changes: Any) -> ReviewedSecondReaderSettings:
    values: dict[str, Any] = {
        "mode": "judge",
        "provider_id": "local",
        "role": "audit",
        "require_different_model": False,
        "timeout_seconds": 3.0,
    }
    merged = {**values, **changes}
    if merged["mode"] == "judge":
        merged.setdefault("max_calls_per_job", 2)  # test-only C11 e3 reader cap
    return ReviewedSecondReaderSettings(**merged)


def stages(identity: ReaderIdentity, context: Callable[[], Any]) -> dict[str, ReaderStageClient]:
    return {"audit": ReaderStageClient(identity.provider_id, identity.model_id, context)}


@pytest.mark.parametrize("name", ["reviewed_second_reader", "image_reader"])
def test_an_off_reader_builds_nothing(name: str) -> None:
    settings = second_reader(mode="off")
    assert reader_from_settings(
        name,
        settings,
        stage_clients={},
        cloud_clients={},
        planners=[LOCAL_2B],
        profile_allow_cloud=False,
    ) == (None, None)


def test_a_role_with_no_wired_client_is_refused_not_substituted() -> None:
    with pytest.raises(ValueError, match=r"\(local, role planner\) has no wired client"):
        reader_from_settings(
            "reviewed_second_reader",
            second_reader(role="planner"),
            stage_clients=stages(LOCAL_2B, lambda: None),
            cloud_clients={},
            planners=[LOCAL_2B],
            profile_allow_cloud=False,
        )


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_cloud_reader_with_no_provider_client_is_refused_not_substituted(provider: str) -> None:
    # A local audit stage is wired, but the reader names a cloud provider: no fallback to it.
    with pytest.raises(ValueError, match=rf"\({provider}, role audit\) has no wired client"):
        reader_from_settings(
            "reviewed_second_reader",
            second_reader(provider_id=provider),
            stage_clients=stages(LOCAL_2B, lambda: None),
            cloud_clients={},
            planners=[LOCAL_2B],
            profile_allow_cloud=True,
        )


def test_a_cloud_reader_does_not_depend_on_the_local_stage_role() -> None:
    # Decision 589: the cloud reader has its own role or stage, so ``role`` (a local VLM stage)
    # need not be ``audit`` and a missing local stage of that name is no refusal.
    judge, record = reader_from_settings(
        "reviewed_second_reader",
        second_reader(provider_id="claude", role="planner"),
        stage_clients={},
        cloud_clients={"claude": ReaderStageClient("claude", CLAUDE.model_id, lambda: None)},
        planners=[LOCAL_2B],
        profile_allow_cloud=True,
    )
    assert callable(judge) and record is not None


def test_a_required_different_model_is_refused_when_the_reader_is_the_planner() -> None:
    for settings in (
        second_reader(require_different_model=True),
        ImageReaderSettings(
            mode="judge",
            provider_id="local",
            role="audit",
            require_different_model=True,
            timeout_seconds=1.0,
            max_calls=1,
            max_unbound_rereads=1,
        ),
    ):
        with pytest.raises(ValueError, match="require_different_model is true"):
            reader_from_settings(
                "image_reader" if isinstance(settings, ImageReaderSettings) else "second",
                settings,
                stage_clients=stages(LOCAL_2B, lambda: None),
                cloud_clients={},
                planners=[LOCAL_2B],
                profile_allow_cloud=False,
            )


def test_the_record_of_a_built_reader_names_its_model_and_relation() -> None:
    judge, record = reader_from_settings(
        "reviewed_second_reader",
        second_reader(provider_id="claude", require_different_model=True),
        stage_clients=stages(LOCAL_2B, lambda: None),
        cloud_clients={"claude": ReaderStageClient("claude", CLAUDE.model_id, lambda: None)},
        planners=[LOCAL_2B],
        profile_allow_cloud=True,
    )
    assert callable(judge)
    assert record == reader_identity_record(
        CLAUDE, "different_provider", require_different_model=True
    )


def test_an_unknown_provider_has_no_judge_adapter() -> None:
    with pytest.raises(ValueError, match="no judge adapter"):
        reader_judge("codex", lambda: None, profile_allow_cloud=True)


# ---- one tracked test per provider ----------------------------------------------------------


class LocalClient:
    """Labelled double of the leased local stage client: it records the call and answers."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[dict[str, Any]] = []

    def __enter__(self) -> LocalClient:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def request_inline_completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=self.text,
            sha256=hashlib.sha256(self.text.encode("utf-8")).hexdigest(),
            model="local-double",
        )


def test_the_local_provider_reads_through_the_leased_client() -> None:
    client = LocalClient(affirm_all())
    judge = reader_judge("local", lambda: client, profile_allow_cloud=False)
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert (len(reading.confirmed), reading.calls, len(client.calls)) == (2, 1, 1)
    # A local reader needs no cloud admission: ``profile_allow_cloud`` is False here.
    assert client.calls[0]["images"] == ()


def claude_reader(root: Path, *, limit: int = 5) -> Any:
    """The real Claude client of the ``reader`` role over a scripted SDK double."""

    return claude_audit(root, [affirm_all()], configured=reader_settings(limit), role="reader")


@bound_reader_request_policy(True)
def test_the_claude_provider_reads_through_the_reader_role_and_spends_one_reader_row(
    tmp_path: Path,
) -> None:
    audit = claude_reader(tmp_path / "claude")
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert (len(reading.confirmed), reading.calls) == (2, 1)
    # One row, in the reader's own window: the audit role counted nothing.
    assert len(audit.sdk_calls()) == 1
    assert audit.ledger_rows() == [("reader", "succeeded")]
    assert audit_ledger_row_count(audit) == 0


@bound_reader_request_policy(True)
def test_the_claude_reader_window_is_a_profile_value_and_refuses_past_it(tmp_path: Path) -> None:
    audit = claude_reader(tmp_path / "claude", limit=1)
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    first = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert len(first.confirmed) == 2
    second = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    # The window is spent: the second read is refused before any SDK call, nothing is confirmed.
    assert second.confirmed == () and second.failure is not None
    assert (len(audit.sdk_calls()), len(audit.ledger_rows())) == (1, 1)


@bound_reader_request_policy(True)
def test_an_audit_client_refuses_the_reader_call_and_a_reader_client_refuses_an_audit_call(
    tmp_path: Path,
) -> None:
    # The audit role never books a reader call: no window is shared.
    audit = claude_audit(tmp_path / "audit", [affirm_all()], configured=reader_settings())
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert reading.confirmed == () and audit.sdk_calls() == [] and audit.ledger_rows() == []
    # The reader role books only the reader call kind.
    reader = claude_reader(tmp_path / "reader")
    with reader.client_context() as client, pytest.raises(QwenClientError) as caught:
        client.request_validated(
            prompt=None,  # type: ignore[arg-type]
            images=(),
            owner_run_id="run",
            validator=lambda payload: payload,
            expected_schema={},
            call_kind="observation_audit",
            allow_cloud=True,
        )
    assert caught.value.code == "audit_call_kind_invalid"
    assert reader.sdk_calls() == []


def gemini_reader(
    root: Path, text: str, *, stage: str = "reader", mode: str = "edit"
) -> tuple[Any, Callable[[], Any]]:
    digest = hashlib.sha256(request_text().encode("utf-8")).hexdigest()
    rig = make_edit_rig(
        root,
        Responder(lambda _kwargs: gemini_response(text)),
        jobs=1,
        digests=(digest,),
        mode=mode,
        stages=[stage],
        stage_limits={stage: 20},
    )
    prefix = GEMINI_READER_CALL_PREFIX if stage == "reader" else GEMINI_AUDIT_CALL_PREFIX
    provider = rig.provider(stage, prefix)
    paths = ProjectPaths(root)
    return rig, lambda: gemini_audit_client_context(paths, provider)


@pytest.mark.parametrize("mode", ["edit", "generate"])
@bound_reader_request_policy(True)
def test_the_gemini_provider_reads_through_the_reader_stage_in_either_job_mode(
    tmp_path: Path, mode: str
) -> None:
    rig, context = gemini_reader(tmp_path / "gemini", affirm_all(), mode=mode)
    judge = reader_judge("gemini", context, profile_allow_cloud=True)
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert (len(reading.confirmed), reading.calls) == (2, 1)
    # One row, booked under the reader's own stage (never the audit's).
    assert (len(rig.calls), rig.stages()) == (1, ["reader"])


@bound_reader_request_policy(True)
def test_a_gemini_audit_stage_never_books_a_reader_call(tmp_path: Path) -> None:
    rig, context = gemini_reader(tmp_path / "gemini", affirm_all(), stage="audit")
    judge = reader_judge("gemini", context, profile_allow_cloud=True)
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert reading.confirmed == () and (len(rig.calls), len(rig.rows())) == (0, 0)


# ---- the cloud admission: nothing is sent unless the policy allows it -------------------------


def refusal(judge: Any) -> str:
    reading = transport_reading(
        judge,
        ledger=ledger_two(),
        request_text=request_text(),
        settings=JUDGE_ON,
        attached_images=5,
    )
    assert reading.confirmed == ()
    return str(reading.failure)


@bound_reader_request_policy(True)
def test_a_profile_that_forbids_the_cloud_sends_nothing(tmp_path: Path) -> None:
    audit = claude_reader(tmp_path / "claude")
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=False)
    assert refusal(judge) == "vlm_reader_cloud_not_allowed"
    assert (len(audit.sdk_calls()), len(audit.ledger_rows())) == (0, 0)


def test_a_request_that_forbids_the_cloud_sends_nothing(tmp_path: Path) -> None:
    rig, context = gemini_reader(tmp_path / "gemini", affirm_all())
    judge = reader_judge("gemini", context, profile_allow_cloud=True)
    with bound_reader_request_policy(False):
        assert refusal(judge) == "vlm_reader_cloud_not_allowed"
    assert (len(rig.calls), len(rig.rows())) == (0, 0)
    # The veto only withdraws: a request that allows the cloud reads as the profile says.
    with bound_reader_request_policy(True):
        reading = transport_reading(
            judge,
            ledger=ledger_two(),
            request_text=request_text(),
            settings=JUDGE_ON,
            attached_images=5,
        )
    assert len(reading.confirmed) == 2


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object"},
        {"properties": {"request_sha256": {"type": "string"}}},
        {"properties": {"request_sha256": {"enum": ["a" * 63]}}},
        {"properties": {"request_sha256": {"enum": ["a" * 64, "b" * 64]}}},
        {"properties": {"request_sha256": {"enum": [3]}}},
    ],
)
@bound_reader_request_policy(True)
def test_a_schema_that_pins_no_request_digest_sends_nothing(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    audit = claude_reader(tmp_path / "claude")
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    with pytest.raises(NegationJudgeError) as caught:
        judge(
            system_text="s",
            user_text=json.dumps({"no": "digest"}),
            owner_run_id="run",
            response_schema=schema,
            timeout_seconds=1.0,
        )
    assert caught.value.code == "reader_request_unbound"
    assert audit.sdk_calls() == []


@bound_reader_request_policy(True)
def test_a_job_the_gemini_window_does_not_pin_is_refused_and_counts_no_call(
    tmp_path: Path,
) -> None:
    other = hashlib.sha256(b"another request").hexdigest()
    rig = make_edit_rig(
        tmp_path / "gemini",
        Responder(lambda _kwargs: gemini_response(affirm_all())),
        jobs=1,
        digests=(other,),
        stages=["reader"],
        stage_limits={"reader": 20},
    )
    provider = rig.provider("reader", GEMINI_READER_CALL_PREFIX)
    paths = ProjectPaths(tmp_path / "gemini")
    judge = reader_judge(
        "gemini", lambda: gemini_audit_client_context(paths, provider), profile_allow_cloud=True
    )
    assert refusal(judge).startswith("vlm_")
    assert rig.calls == []


def _reading_schema_and_valid_reply() -> tuple[dict[str, Any], dict[str, Any]]:
    from image_correction.model_text_contract import ReadingReply

    req_sha = "1" * 64
    bind_sha = "2" * 64
    schema = ReadingReply.model_json_schema()
    schema["properties"]["request_sha256"]["enum"] = [req_sha]
    schema["properties"]["binding_sha256"]["enum"] = [bind_sha]
    valid = {
        "request_sha256": req_sha,
        "binding_sha256": bind_sha,
        "fields": [
            {
                "field_id": "F1",
                "presence": "absent",
                "outside_roster": False,
                "indexes": [],
            }
        ],
    }
    return schema, valid


@pytest.mark.parametrize(
    "bad_reply_kind",
    ["schema_echo", "empty_object", "wrong_digest", "extra_field"],
)
@bound_reader_request_policy(True)
def test_cloud_judge_rejects_echoed_schema_and_contract_invalid_json_fail_closed(
    tmp_path: Path, bad_reply_kind: str
) -> None:
    schema, valid = _reading_schema_and_valid_reply()
    if bad_reply_kind == "schema_echo":
        bad_payload: dict[str, Any] = schema
    elif bad_reply_kind == "empty_object":
        bad_payload = {}
    elif bad_reply_kind == "wrong_digest":
        bad_payload = {**valid, "request_sha256": "0" * 64}
    else:
        bad_payload = {**valid, "unexpected": True}
    bad_text = json.dumps(bad_payload)
    audit = claude_audit(
        tmp_path / "claude", [bad_text], configured=reader_settings(), role="reader"
    )
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    with pytest.raises(NegationJudgeError) as caught:
        judge(
            system_text="s",
            user_text=json.dumps({"request_sha256": "1" * 64}),
            owner_run_id="run",
            response_schema=schema,
            timeout_seconds=1.0,
        )
    assert caught.value.code == "response_validation_failed"
    assert len(caught.value.replies) == 1
    assert caught.value.replies[0].sha256 == hashlib.sha256(bad_text.encode("utf-8")).hexdigest()
    assert len(audit.sdk_calls()) == 1


@bound_reader_request_policy(True)
def test_cloud_judge_accepts_valid_reading_and_count_augmented_schemas(tmp_path: Path) -> None:
    schema, valid = _reading_schema_and_valid_reply()
    count_digest = "3" * 64
    augmented_schema = {
        **schema,
        "required": [*schema["required"], "count_request_sha256", "counts"],
        "properties": {
            **schema["properties"],
            "count_request_sha256": {"type": "string", "enum": [count_digest]},
            "counts": {
                "type": "array",
                "items": {"type": "object", "additionalProperties": False},
            },
        },
    }
    valid_text = json.dumps({**valid, "count_request_sha256": count_digest, "counts": []})
    audit = claude_audit(
        tmp_path / "claude", [valid_text], configured=reader_settings(), role="reader"
    )
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    reply = judge(
        system_text="s",
        user_text=json.dumps({"request_sha256": "1" * 64}),
        owner_run_id="run",
        response_schema=augmented_schema,
        timeout_seconds=1.0,
    )
    assert reply.content == valid_text
    assert audit.ledger_rows() == [("reader", "succeeded")]


@pytest.mark.parametrize(
    "unenforced",
    # The two keywords the Claude schema projection strips, so they reach the reader check.
    [{"allOf": [{"type": "object"}]}, {"multipleOf": 2}],
)
@pytest.mark.parametrize("nested", [False, True])
@bound_reader_request_policy(True)
def test_cloud_judge_refuses_a_schema_keyword_it_does_not_enforce(
    tmp_path: Path, unenforced: dict[str, Any], nested: bool
) -> None:
    schema, valid = _reading_schema_and_valid_reply()
    if nested:
        child = schema["properties"]["request_sha256"]
        schema["properties"]["request_sha256"] = {**child, **unenforced}
    else:
        schema = {**schema, **unenforced}
    audit = claude_audit(
        tmp_path / "claude", [json.dumps(valid)], configured=reader_settings(), role="reader"
    )
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    with pytest.raises(NegationJudgeError) as caught:
        judge(
            system_text="s",
            user_text=json.dumps({"request_sha256": "1" * 64}),
            owner_run_id="run",
            response_schema=schema,
            timeout_seconds=1.0,
        )
    assert caught.value.code == "response_validation_failed"
    assert len(audit.sdk_calls()) == 1


@pytest.mark.parametrize(
    "unenforced",
    [
        {"oneOf": [{"type": "object"}]},
        {"allOf": [{"type": "object"}]},
        {"not": {"type": "string"}},
        {"if": {"type": "object"}},
        {"minProperties": 1},
        {"multipleOf": 2},
        {"additionalProperties": {"type": "string"}},
        {"additionalProperties": 0},
        {"patternProperties": {"^x": {"type": "string"}}},
        {"invented": True},
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_reader_check_fails_closed_on_every_keyword_it_does_not_enforce(
    unenforced: dict[str, Any], nested: bool
) -> None:
    from image_correction.reader_judges import _validate_reader_payload

    clean: dict[str, Any] = {
        "type": "object",
        "required": ["a"],
        "properties": {"a": {"type": "string"}},
    }
    schema = json.loads(json.dumps(clean))
    if nested:
        schema["properties"]["a"].update(unenforced)
    else:
        schema.update(unenforced)
    with pytest.raises(ValueError, match=r"enforce|boolean"):
        _validate_reader_payload({"a": "x"}, schema)
    # The same schema without the keyword accepts the reply: the keyword alone is refused.
    _validate_reader_payload({"a": "x"}, clean)


def test_reader_check_closed_object_without_properties_refuses_any_key() -> None:
    from image_correction.reader_judges import _validate_reader_payload

    schema = {"type": "object", "additionalProperties": False}
    _validate_reader_payload({}, schema)
    with pytest.raises(ValueError, match="unexpected property"):
        _validate_reader_payload({"surprise": 1}, schema)
