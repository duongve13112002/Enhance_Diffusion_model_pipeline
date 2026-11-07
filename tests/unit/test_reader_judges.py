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
    gemini_audit_client_context,
)
from image_correction.auto_reference_negation_judge import NegationJudgeError
from image_correction.config import ImageReaderSettings, ReviewedSecondReaderSettings
from image_correction.image_references import run_image_reader
from image_correction.paths import ProjectPaths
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
from tests.unit.audit_provider_rig import audit_ledger_row_count, claude_audit
from tests.unit.gemini_edit_rig import Responder, make_edit_rig
from tests.unit.test_gemini_vlm_provider import response as gemini_response
from tests.unit.test_image_references import JUDGE_ON, ledger_two, request_text

LOCAL_2B = ReaderIdentity("local", "qwen3.5-2b")
LOCAL_9B = ReaderIdentity("local", "qwen3.5-9b")
CLAUDE = ReaderIdentity("claude", "claude-haiku-5-5")
GEMINI = ReaderIdentity("gemini", "gemini-flash")


def affirm_all() -> str:
    """The strict reply of a judge affirming both numbers of ``ledger_two`` (labelled double)."""

    digest = hashlib.sha256(request_text().encode("utf-8")).hexdigest()
    return json.dumps(
        {
            "request_sha256": digest,
            "verdicts": [
                {"keyword_id": wire_id, "verdict": "affirmed", "reason": "r"}
                for wire_id in ("N1", "N2")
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


def test_the_planner_identities_follow_the_configured_chain() -> None:
    chain = ("local_vlm", "claude_escalation", "claude")
    found = planner_identities(chain, local=LOCAL_2B, claude=CLAUDE, gemini=None)
    assert found == (LOCAL_2B, CLAUDE)
    with pytest.raises(ValueError, match="no configured model identity"):
        planner_identities(("gemini",), local=LOCAL_2B, claude=CLAUDE, gemini=None)


# ---- the factory from the profile's settings -------------------------------------------------


def second_reader(**changes: Any) -> ReviewedSecondReaderSettings:
    values: dict[str, Any] = {
        "mode": "judge",
        "provider_id": "local",
        "role": "audit",
        "require_different_model": False,
        "timeout_seconds": 3.0,
    }
    return ReviewedSecondReaderSettings(**{**values, **changes})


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


def test_a_cloud_reader_must_name_the_audit_role_not_another_stage() -> None:
    with pytest.raises(ValueError, match="role must be audit for the cloud provider claude"):
        reader_from_settings(
            "reviewed_second_reader",
            second_reader(provider_id="claude", role="planner"),
            stage_clients=stages(LOCAL_2B, lambda: None),
            cloud_clients=stages(CLAUDE, lambda: None),
            planners=[LOCAL_2B],
            profile_allow_cloud=True,
        )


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
    reading = run_image_reader(
        judge, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert (len(reading.confirmed), reading.calls, len(client.calls)) == (2, 1, 1)
    # A local reader needs no cloud admission: ``profile_allow_cloud`` is False here.
    assert client.calls[0]["images"] == ()


def test_the_claude_provider_reads_through_the_audit_client_and_spends_one_ledger_row(
    tmp_path: Path,
) -> None:
    audit = claude_audit(tmp_path / "claude", [affirm_all()])
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    reading = run_image_reader(
        judge, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert (len(reading.confirmed), reading.calls) == (2, 1)
    assert (len(audit.sdk_calls()), audit_ledger_row_count(audit)) == (1, 1)


def gemini_reader(root: Path, text: str) -> tuple[Any, Callable[[], Any]]:
    digest = hashlib.sha256(request_text().encode("utf-8")).hexdigest()
    rig = make_edit_rig(
        root,
        Responder(lambda _kwargs: gemini_response(text)),
        jobs=1,
        digests=(digest,),
        stages=["audit"],
        stage_limits={"audit": 20},
    )
    provider = rig.provider("audit", GEMINI_AUDIT_CALL_PREFIX)
    paths = ProjectPaths(root)
    return rig, lambda: gemini_audit_client_context(paths, provider)


def test_the_gemini_provider_reads_through_the_audit_client_and_spends_one_ledger_row(
    tmp_path: Path,
) -> None:
    rig, context = gemini_reader(tmp_path / "gemini", affirm_all())
    judge = reader_judge("gemini", context, profile_allow_cloud=True)
    reading = run_image_reader(
        judge, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert (len(reading.confirmed), reading.calls) == (2, 1)
    assert (len(rig.calls), len(rig.rows())) == (1, 1)


# ---- the cloud admission: nothing is sent unless the policy allows it -------------------------


def refusal(judge: Any) -> str:
    reading = run_image_reader(
        judge, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
    )
    assert reading.confirmed == {}
    return str(reading.failure)


def test_a_profile_that_forbids_the_cloud_sends_nothing(tmp_path: Path) -> None:
    audit = claude_audit(tmp_path / "claude", [affirm_all()])
    judge = reader_judge("claude", audit.client_context, profile_allow_cloud=False)
    assert refusal(judge) == "vlm_reader_cloud_not_allowed"
    assert (len(audit.sdk_calls()), audit_ledger_row_count(audit)) == (0, 0)


def test_a_request_that_forbids_the_cloud_sends_nothing(tmp_path: Path) -> None:
    rig, context = gemini_reader(tmp_path / "gemini", affirm_all())
    judge = reader_judge("gemini", context, profile_allow_cloud=True)
    with bound_reader_request_policy(False):
        assert refusal(judge) == "vlm_reader_cloud_not_allowed"
    assert (len(rig.calls), len(rig.rows())) == (0, 0)
    # The veto only withdraws: a request that allows the cloud reads as the profile says.
    with bound_reader_request_policy(True):
        reading = run_image_reader(
            judge, ledger=ledger_two(), request_text=request_text(), settings=JUDGE_ON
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
def test_a_schema_that_pins_no_request_digest_sends_nothing(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    audit = claude_audit(tmp_path / "claude", [affirm_all()])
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


def test_a_job_the_gemini_window_does_not_pin_is_refused_and_counts_no_call(
    tmp_path: Path,
) -> None:
    other = hashlib.sha256(b"another request").hexdigest()
    rig = make_edit_rig(
        tmp_path / "gemini",
        Responder(lambda _kwargs: gemini_response(affirm_all())),
        jobs=1,
        digests=(other,),
        stages=["audit"],
        stage_limits={"audit": 20},
    )
    provider = rig.provider("audit", GEMINI_AUDIT_CALL_PREFIX)
    paths = ProjectPaths(tmp_path / "gemini")
    judge = reader_judge(
        "gemini", lambda: gemini_audit_client_context(paths, provider), profile_allow_cloud=True
    )
    assert refusal(judge).startswith("vlm_")
    assert rig.calls == []
