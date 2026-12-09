"""T-LANG-MODEL-FIRST B4: the readers' stage table, the trusted judge and the request veto.

* ``reader_stage_clients`` (decision 589): a reader ``role`` works for every VLM stage the profile
  selects and this assembly can lease, with the stage's own model id; a stage with no client is
  refused, never read on the planner's model.
* ``_judge_trusted`` (decision 1): reads through ``runtime.second_reader`` (not the generation
  reference verifier), so the reader's provider and model are the profile's; a request that forbids
  the cloud withdraws a cloud reader.
* the reviewed fork binds the request-level veto (``correction_review_operator``).

Labelled doubles stand for the clients (the Gemini rig and the Claude audit rig are the real
provider clients over SDK doubles); no key is read and nothing is sent.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.audit_provider_clients import (
    GEMINI_READER_CALL_PREFIX,
    gemini_audit_client_context,
)
from image_correction.auto_reference_negation_judge import NegationJudgeError, NegationJudgeReply
from image_correction.config import RuntimeSettings
from image_correction.correction_review_operator import (
    OperatorReviewError,
    require_reviewed_second_reader,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.generation_reference_verification import ReferenceVerifierError
from image_correction.paths import ProjectPaths
from image_correction.reader_judges import (
    READER_IMAGES_UNSUPPORTED,
    READER_REQUEST_UNBOUND,
    reader_as_verifier,
    reader_judge,
)
from image_correction.requirement_runtime import (
    ReaderIdentity,
    reader_from_settings,
    reader_stage_clients,
)
from tests.support.generation_polarity import JudgeDouble
from tests.unit.audit_provider_rig import claude_audit, reader_settings
from tests.unit.claude_fixtures import ROOT
from tests.unit.gemini_edit_rig import Responder, make_edit_rig
from tests.unit.test_gemini_vlm_provider import response as gemini_response
from tests.unit.test_generation_polarity_admission import (
    _context,
    _judge,
    _runtime,
    _two_keywords,
)
from tests.unit.test_language_fields_runtime import BASE_LEDGER, JUDGE, invocation, settings_with

DIGEST = "a" * 64
SCHEMA = {"type": "object", "properties": {"request_sha256": {"type": "string"}}}


# ---- the adapter -----------------------------------------------------------------------------


class RecordingReader:
    """Labelled double of a reader judge: records the schema it was given and replies fixed text."""

    def __init__(self, content: str = "{}", error: NegationJudgeError | None = None) -> None:
        self.content = content
        self.error = error
        self.schemas: list[Any] = []

    def __call__(self, *, response_schema: Any, **_: Any) -> NegationJudgeReply:
        self.schemas.append(response_schema)
        if self.error is not None:
            raise self.error
        return NegationJudgeReply(
            content=self.content,
            sha256=hashlib.sha256(self.content.encode("utf-8")).hexdigest(),
            model="reader-double",
        )


def verify_args(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "system_text": "s",
        "user_text": "u",
        "images": (),
        "owner_run_id": "run",
        "response_schema": SCHEMA,
        "timeout_seconds": 1.0,
    }
    return base | changes


def test_the_adapter_pins_the_request_digest_in_a_copy_of_the_schema() -> None:
    reader = RecordingReader()
    reply = reader_as_verifier(reader, request_sha256=DIGEST)(**verify_args())  # type: ignore[misc]
    assert reply.model == "reader-double"
    assert reader.schemas[0]["properties"]["request_sha256"] == {
        "type": "string",
        "enum": [DIGEST],
    }
    # The caller's schema is never mutated.
    assert SCHEMA["properties"]["request_sha256"] == {"type": "string"}


def test_no_reader_is_no_verifier() -> None:
    assert reader_as_verifier(None, request_sha256=DIGEST) is None


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64])
def test_a_malformed_digest_is_refused(digest: str) -> None:
    with pytest.raises(ValueError, match="sha256"):
        reader_as_verifier(RecordingReader(), request_sha256=digest)


def test_the_adapter_refuses_an_image_and_a_schema_without_the_digest_property() -> None:
    reader = RecordingReader()
    verify = reader_as_verifier(reader, request_sha256=DIGEST)
    assert verify is not None
    with pytest.raises(ReferenceVerifierError) as images:
        verify(**verify_args(images=(object(),)))  # type: ignore[arg-type]
    assert images.value.code == READER_IMAGES_UNSUPPORTED
    with pytest.raises(ReferenceVerifierError) as unbound:
        verify(**verify_args(response_schema={"type": "object"}))  # type: ignore[arg-type]
    assert unbound.value.code == READER_REQUEST_UNBOUND
    assert reader.schemas == []


def test_the_adapter_keeps_the_failure_code_and_the_last_reply_digest() -> None:
    received = NegationJudgeReply(content="x", sha256="b" * 64, model="m")
    verify = reader_as_verifier(
        RecordingReader(error=NegationJudgeError("code_x", [received])), request_sha256=DIGEST
    )
    assert verify is not None
    with pytest.raises(ReferenceVerifierError) as caught:
        verify(**verify_args())  # type: ignore[arg-type]
    assert (caught.value.code, caught.value.reply_sha256s) == ("code_x", ("b" * 64,))


# ---- the trusted generation judge reads through the second reader ------------------------------


class Boom:
    """The generation reference verifier: the trusted judge must never call it."""

    def __call__(self, **_: Any) -> Any:  # pragma: no cover - reached only on a defect
        raise AssertionError("the reference verifier read the trusted keywords")


def test_the_trusted_judge_reads_through_the_second_reader_not_the_reference_verifier() -> None:
    prompt, keyword_set = _two_keywords()
    double = JudgeDouble({"N1": "affirmed", "N2": "negated"})
    runtime = _runtime(double)
    runtime._reference_verifier = Boom()
    after, record = _judge(runtime, prompt, keyword_set)
    assert double.calls == 1
    assert [item.query for item in after.requested] == ["A cat"]
    assert record["judge"]["calls"] == 1


def test_a_reader_mode_judge_without_a_reader_is_unavailable_never_the_verifier() -> None:
    prompt, keyword_set = _two_keywords()
    runtime = _runtime(None)
    runtime._reference_verifier = Boom()
    after, record = _judge(runtime, prompt, keyword_set)
    assert after.requested == ()
    assert record["judge"]["failure"] == "judge_unavailable"


def gemini_context(root: Path, digest: str, text: str) -> tuple[Any, Callable[[], Any]]:
    rig = make_edit_rig(
        root,
        Responder(lambda _kwargs: gemini_response(text)),
        jobs=1,
        digests=(digest,),
        stages=["reader"],
        stage_limits={"reader": 20},
    )
    provider = rig.provider("reader", GEMINI_READER_CALL_PREFIX)
    paths = ProjectPaths(root)
    return rig, lambda: gemini_audit_client_context(paths, provider)


def trusted_with(reader: Any, *, allow_cloud: bool) -> Any:
    prompt, keyword_set = _two_keywords()
    runtime = _runtime(None)
    runtime._second_reader = reader
    context = _context(prompt)
    context.submission.allow_cloud = allow_cloud
    return runtime, context, keyword_set


@pytest.mark.parametrize("allow_cloud", [True, False])
def test_the_local_reader_needs_no_cloud_permission(allow_cloud: bool) -> None:
    prompt, keyword_set = _two_keywords()
    double = JudgeDouble({"N1": "affirmed", "N2": "affirmed"})
    runtime = _runtime(double)
    context = _context(prompt)
    context.submission.allow_cloud = allow_cloud
    after, _ = ProductionGenerationStages._judge_trusted(runtime, context, keyword_set)
    assert double.calls == 1 and len(after.requested) == 2


def run_trusted(runtime: Any, context: Any, keyword_set: Any) -> dict[str, Any]:
    _, record = ProductionGenerationStages._judge_trusted(runtime, context, keyword_set)
    return record


def test_a_gemini_reader_is_one_ledger_row_and_the_request_veto_withdraws_it(
    tmp_path: Path,
) -> None:
    prompt, _ = _two_keywords()
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    rig, context_factory = gemini_context(tmp_path / "gemini", digest, "{}")
    reader = reader_judge("gemini", context_factory, profile_allow_cloud=True)
    runtime, context, keywords = trusted_with(reader, allow_cloud=False)
    record = run_trusted(runtime, context, keywords)
    assert record["judge"]["failure"] == "vlm_reader_cloud_not_allowed"
    assert (len(rig.calls), len(rig.rows())) == (0, 0)
    # The veto only withdraws: a request that allows the cloud makes the one counted call.
    runtime, context, keywords = trusted_with(reader, allow_cloud=True)
    run_trusted(runtime, context, keywords)
    assert (len(rig.calls), len(rig.rows())) == (1, 1)


def test_a_profile_that_forbids_the_cloud_withdraws_the_reader_whatever_the_request_says(
    tmp_path: Path,
) -> None:
    prompt, _ = _two_keywords()
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    rig, context_factory = gemini_context(tmp_path / "gemini", digest, "{}")
    reader = reader_judge("gemini", context_factory, profile_allow_cloud=False)
    runtime, context, keywords = trusted_with(reader, allow_cloud=True)
    record = run_trusted(runtime, context, keywords)
    assert record["judge"]["failure"] == "vlm_reader_cloud_not_allowed"
    assert len(rig.calls) == 0


def test_a_claude_reader_is_one_ledger_row_and_the_request_veto_withdraws_it(
    tmp_path: Path,
) -> None:
    audit = claude_audit(tmp_path / "claude", ["{}"], configured=reader_settings(), role="reader")
    reader = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    runtime, context, keywords = trusted_with(reader, allow_cloud=False)
    assert run_trusted(runtime, context, keywords)["judge"]["failure"] == (
        "vlm_reader_cloud_not_allowed"
    )
    assert (len(audit.sdk_calls()), len(audit.ledger_rows())) == (0, 0)
    # The veto only withdraws: an allowed request makes the one counted call; the client rejects
    # malformed schema-invalid replies before returning a stage completion.
    runtime, context, keywords = trusted_with(reader, allow_cloud=True)
    assert (
        run_trusted(runtime, context, keywords)["judge"]["failure"]
        == "vlm_response_validation_failed"
    )
    assert (len(audit.sdk_calls()), [role for role, _ in audit.ledger_rows()]) == (1, ["reader"])


def test_a_claude_reader_schema_valid_duplicate_id_fails_as_judge_reply_invalid(
    tmp_path: Path,
) -> None:
    # Build the exact request digest the trusted stage emits so schema validation accepts the
    # envelope while the stage semantic parser catches duplicate wire ids.
    prompt, _ = _two_keywords()
    semantic_duplicate = json.dumps(
        {
            "request_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "verdicts": [
                {"id": "N1", "verdict": "affirmed"},
                {"id": "N1", "verdict": "affirmed"},
            ],
        }
    )
    audit = claude_audit(
        tmp_path / "claude-semantic",
        [semantic_duplicate],
        configured=reader_settings(),
        role="reader",
    )
    reader = reader_judge("claude", audit.client_context, profile_allow_cloud=True)
    runtime, context, keywords = trusted_with(reader, allow_cloud=True)
    assert run_trusted(runtime, context, keywords)["judge"]["failure"] == "judge_reply_invalid"
    assert (len(audit.sdk_calls()), [role for role, _ in audit.ledger_rows()]) == (1, ["reader"])


# ---- the reviewed fork binds the request veto --------------------------------------------------


def fork(reader: Any, *, allow_cloud: bool) -> None:
    require_reviewed_second_reader(
        settings_with(mode="required", reviewed_second_reader=JUDGE),
        BASE_LEDGER,
        request_text=invocation().original_prompt.raw_content,
        parent_job_id="parent-1",
        second_reader=reader,
        request_allow_cloud=allow_cloud,
    )


def test_the_fork_binds_the_request_veto_for_a_cloud_reader(tmp_path: Path) -> None:
    text = invocation().original_prompt.raw_content
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rig, context_factory = gemini_context(tmp_path / "gemini", digest, "{}")
    reader = reader_judge("gemini", context_factory, profile_allow_cloud=True)
    with pytest.raises(OperatorReviewError, match="reviewed_second_reader_not_affirmed"):
        fork(reader, allow_cloud=False)
    assert (len(rig.calls), len(rig.rows())) == (0, 0)
    with pytest.raises(OperatorReviewError, match="reviewed_second_reader_not_affirmed"):
        fork(reader, allow_cloud=True)
    # The reply was unusable, but the allowed request did reach the provider once.
    assert (len(rig.calls), len(rig.rows())) == (1, 1)


def test_the_binding_does_not_leak_out_of_the_fork(tmp_path: Path) -> None:
    from image_correction.reader_judges import READER_REQUEST_ALLOW_CLOUD

    with pytest.raises(OperatorReviewError):
        fork(RecordingReader(), allow_cloud=False)
    assert READER_REQUEST_ALLOW_CLOUD.get() is None


# ---- the stage table (decision 3) --------------------------------------------------------------


def dev_selection() -> Any:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    return RuntimeSettings.model_validate(raw)


def stub_resolved(selection: Any) -> Any:
    return SimpleNamespace(settings=SimpleNamespace(vlm=selection))


@contextmanager
def no_client() -> Any:
    yield None


def test_every_selected_stage_has_a_client_with_its_own_model_id() -> None:
    selection = dev_selection().vlm
    assert selection is not None
    stages = reader_stage_clients(
        stub_resolved(selection),
        planner_context=no_client,
        managed_clients=None,
        context_injected=True,
    )
    assert set(stages) == {"base", "planner", "audit", "prompt_enhancer", "concept_cards"}
    for stage, client in stages.items():
        assert client.provider_id == "local"
        assert client.context is no_client
        assert client.model_id == selection.descriptor(stage).model_id


def test_a_stage_on_another_connection_has_no_client_and_its_reader_is_refused() -> None:
    selection = dev_selection().vlm
    assert selection is not None
    base = selection.descriptor("planner")
    other = base.model_copy(update={"provider_id": "second", "connection": "other"})
    changed = selection.model_copy(
        update={
            "providers": {**selection.providers, "second": other},
            "roles": selection.roles.model_copy(update={"prompt_enhancer": "second"}),
        }
    )
    stages = reader_stage_clients(
        stub_resolved(changed),
        planner_context=no_client,
        managed_clients=None,
        context_injected=True,
    )
    assert "prompt_enhancer" not in stages and "planner" in stages
    reader = dev_selection().requirement_planner
    assert reader is not None
    settings = reader.language_fields.reviewed_second_reader.model_copy(
        update={"mode": "judge", "role": "prompt_enhancer"}
    )
    with pytest.raises(ValueError, match="role prompt_enhancer\\) has no wired client"):
        reader_from_settings(
            "reviewed_second_reader",
            settings,
            stage_clients=stages,
            cloud_clients={},
            planners=[ReaderIdentity("local", "m")],
            profile_allow_cloud=False,
        )


def test_a_role_the_profile_does_not_select_has_no_client() -> None:
    selection = dev_selection().vlm
    assert selection is not None
    changed = selection.model_copy(
        update={"roles": selection.roles.model_copy(update={"concept_cards": None})}
    )
    stages = reader_stage_clients(
        stub_resolved(changed),
        planner_context=no_client,
        managed_clients=None,
        context_injected=True,
    )
    assert "concept_cards" not in stages


def test_a_profile_without_a_vlm_selection_builds_no_stage() -> None:
    assert (
        reader_stage_clients(
            stub_resolved(None),
            planner_context=no_client,
            managed_clients=None,
            context_injected=True,
        )
        == {}
    )
