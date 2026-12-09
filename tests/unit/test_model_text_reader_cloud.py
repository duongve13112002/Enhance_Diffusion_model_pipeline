"""PM 10/14/17: configured factories and isolated request policy, with tiny client doubles."""

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from image_correction.auto_reference_negation_judge import NegationJudgeError
from image_correction.model_text_reader import (
    ModelTextReader,
    ModelTextReadingError,
    bound_model_text_job,
)
from image_correction.qwen_client import OwnedRawResponse
from image_correction.reader_judges import (
    READER_CLOUD_NOT_ALLOWED,
    READER_REQUEST_ALLOW_CLOUD,
    ReaderIdentity,
    ledger_model_authors,
    reader_judge,
)
from image_correction.requirement_runtime import ReaderStageClient, model_text_reader_from_clients
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_generation_pipeline_runtime import ledger_with_planner
from tests.unit.test_model_text_reader import READER, REQUEST, WRITER, field, reader

pytestmark = pytest.mark.usefixtures("no_network")


@pytest.mark.parametrize("provider_id,model_id", [(None, "writer"), ("local", None), ("local", "")])
def test_absent_canonical_ledger_author_never_becomes_a_string_identity(provider_id, model_id):
    from image_correction.requirement_ledger import ExtractionMethod, PlannerAttemptOutcome

    ledger = SimpleNamespace(
        requirements=(
            SimpleNamespace(
                source=SimpleNamespace(
                    provider_id=provider_id, extraction_method=ExtractionMethod.LOCAL
                )
            ),
        ),
        planner_attempts=(
            SimpleNamespace(
                provider_id=provider_id, model_id=model_id, outcome=PlannerAttemptOutcome.SUCCEEDED
            ),
        ),
    )
    assert ledger_model_authors(ledger) is None


@pytest.mark.parametrize("source_provider", ["local", "qwen", "qwen-requirement-planner"])
def test_author_recovery_uses_the_real_ledger_and_per_requirement_sources(source_provider):
    from tests.unit.test_auto_reference_stage import _ledger

    _, unclaimed = _ledger(stated=False)
    assert ledger_model_authors(unclaimed) is None
    from image_correction.requirement_ledger import ExtractionMethod

    typed = unclaimed.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(
                    update={
                        "source": item.source.model_copy(
                            update={
                                "extraction_method": ExtractionMethod.STRUCTURED,
                                "provider_id": None,
                            }
                        )
                    }
                )
                for item in unclaimed.requirements
            ),
            "planner_attempts": (),
        }
    )
    assert ledger_model_authors(typed) == ()
    ledger = ledger_with_planner()
    # This real fixture may carry typed source text beside a provider attempt.
    # Its source records decide authorship, never an invented ledger-level field.
    from image_correction.requirement_ledger import ExtractionMethod

    attempt = ledger.planner_attempts[0]
    entries = tuple(
        item.model_copy(
            update={
                "source": item.source.model_copy(
                    update={
                        "extraction_method": ExtractionMethod.LOCAL,
                        "provider_id": source_provider,
                    }
                )
            }
        )
        for item in ledger.requirements
    )
    authored = ledger.model_copy(update={"requirements": entries})
    assert ledger_model_authors(authored) == (
        ReaderIdentity(attempt.provider_id, attempt.model_id),
    )


class Client:
    def __init__(self):
        self.calls = []
        self.opened = 0
        self.closed = 0

    @contextmanager
    def context(self):
        self.opened += 1
        try:
            yield self
        finally:
            self.closed += 1

    def request_validated(self, **kwargs):
        self.calls.append((READER_REQUEST_ALLOW_CLOUD.get(), kwargs))
        payload = json.loads(kwargs["prompt"].user_text)
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": [
                    {
                        "field_id": item["field_id"],
                        "presence": "absent",
                        "outside_roster": False,
                        "indexes": [],
                    }
                    for item in payload["fields"]
                ],
            }
        )
        raw = OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage="reader",
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
            utf8_bytes=len(content.encode()),
            response_id=None,
            model="served-alias",
            finish_reason="stop",
            model_identity=READER.model_id,
        )
        return SimpleNamespace(raw_responses=(raw,))


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize("policy", [None, False])
def test_cloud_reader_refuses_when_request_policy_unbound_or_false(provider, policy):
    client = Client()
    judge = reader_judge(provider, client.context, profile_allow_cloud=True)
    token = READER_REQUEST_ALLOW_CLOUD.set(policy)
    try:
        with pytest.raises(NegationJudgeError) as caught:
            judge(
                system_text="protocol",
                user_text="{}",
                owner_run_id="job",
                response_schema={},
                timeout_seconds=1.0,
            )
        assert caught.value.code == READER_CLOUD_NOT_ALLOWED
    finally:
        READER_REQUEST_ALLOW_CLOUD.reset(token)
    assert client.opened == 0 and not client.calls


def test_concurrent_jobs_keep_opposite_cloud_policies_and_close_owned_clients():
    client = Client()
    settings = reader(None, provider_id="gemini").settings
    configured = ModelTextReader(
        settings,
        ReaderIdentity("gemini", READER.model_id),
        reader_judge("gemini", client.context, profile_allow_cloud=True),
        65536,
    )
    barrier = threading.Barrier(2)

    def run(allow):
        with bound_model_text_job(
            request_id=f"job-{allow}",
            request_sha256=REQUEST,
            allow_cloud=allow,
            cancelled=lambda: False,
            remaining_seconds=lambda: 5.0,
            replay=False,
        ):
            barrier.wait(timeout=5)
            try:
                return configured.read([field()], ())
            except ModelTextReadingError:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        denied, allowed = list(pool.map(run, [False, True]))
    assert denied is None and allowed is not None
    assert client.opened == client.closed == 1
    assert len(client.calls) == 1 and client.calls[0][0] is True
    assert client.calls[0][1]["owner_run_id"] == "job-True"
    assert READER_REQUEST_ALLOW_CLOUD.get() is None


def test_factory_uses_declared_local_stage_without_opening_it_or_assuming_planner_identity():
    client = Client()
    settings = reader(None, role="prompt_enhancer").settings
    selected = ReaderStageClient("local", "declared-reader-model", client.context)
    configured = model_text_reader_from_clients(
        settings,
        stage_clients={"prompt_enhancer": selected},
        cloud_clients={},
        profile_allow_cloud=False,
        max_envelope_bytes=12345,
    )
    assert configured is not None and configured.reader.model_id == "declared-reader-model"
    assert configured.max_envelope_bytes == 12345 and configured.settings.role == "prompt_enhancer"
    assert client.opened == 0 and not client.calls
    with pytest.raises(ValueError, match="no wired client"):
        model_text_reader_from_clients(
            settings,
            stage_clients={"audit": selected},
            cloud_clients={},
            profile_allow_cloud=False,
            max_envelope_bytes=12345,
        )
    with pytest.raises(ValueError, match="wired provider"):
        model_text_reader_from_clients(
            settings,
            stage_clients={
                "prompt_enhancer": ReaderStageClient("gemini", "foreign", client.context)
            },
            cloud_clients={},
            profile_allow_cloud=True,
            max_envelope_bytes=12345,
        )


def test_off_factory_is_inert_and_cannot_substitute_image_reader_or_writer():
    client = Client()
    configured = model_text_reader_from_clients(
        reader(None, mode="off").settings,
        stage_clients={"audit": ReaderStageClient("local", WRITER.model_id, client.context)},
        cloud_clients={},
        profile_allow_cloud=False,
        max_envelope_bytes=12345,
    )
    assert configured is None and client.opened == 0


def test_claude_reader_uses_json_schema_when_planner_is_prompt_only_and_rejects_schema_echo(
    tmp_path,
):
    from image_correction.claude_settings import ClaudeSettings
    from image_correction.model_text_contract import ReadingReply, binding_payload, digest
    from image_correction.model_text_reader import MODEL_TEXT_TEMPLATE_SHA256
    from tests.unit.audit_provider_rig import claude_audit
    from tests.unit.claude_fixtures import profile

    fields = [field()]
    raw = profile()
    raw["response_format_mode"] = "prompt_only"
    raw["role_response_format_modes"] = {"reader": "json_schema"}
    raw["roles"]["reader"]["enabled"] = True
    raw["ledger"]["role_limits"]["reader"] = 5
    configured = ClaudeSettings.model_validate(raw)
    reader_identity = ReaderIdentity("claude", configured.model_id)
    reader_cfg_one = reader(None, provider_id="claude", max_calls=1).settings
    binding_sha = digest(
        binding_payload(
            fields=fields,
            roster=(),
            settings=reader_cfg_one,
            reader=reader_identity,
            request_sha256=REQUEST,
            template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
            allow_cloud=True,
            max_envelope_bytes=65536,
        )
    )
    echoed = ReadingReply.model_json_schema()
    echoed["properties"]["request_sha256"]["enum"] = [REQUEST]
    echoed["properties"]["binding_sha256"]["enum"] = [binding_sha]

    # max_calls=1 rejects schema echo inside claude_client as vlm_response_validation_failed.
    audit_fail = claude_audit(
        tmp_path / "fail",
        [json.dumps(echoed)],
        configured=configured,
        role="reader",
    )
    reader_one = ModelTextReader(
        reader_cfg_one,
        reader_identity,
        reader_judge("claude", audit_fail.client_context, profile_allow_cloud=True),
        65536,
    )
    with (
        bound_model_text_job(
            request_id="job-fail",
            request_sha256=REQUEST,
            allow_cloud=True,
            cancelled=lambda: False,
            remaining_seconds=lambda: 5.0,
            replay=False,
        ),
        pytest.raises(ModelTextReadingError) as caught,
    ):
        reader_one.read(fields, ())
    assert caught.value.code == "vlm_response_validation_failed"
    sdk_calls = audit_fail.sdk_calls()
    assert len(sdk_calls) == 1
    assert sdk_calls[0]["output_config"]["format"]["type"] == "json_schema"
    assert not any(
        "REPLY_SCHEMA:" in block.get("text", "") for block in sdk_calls[0]["messages"][0]["content"]
    )
    assert audit_fail.ledger_rows() == [("reader", "succeeded")]

    # max_calls=2 retries a fresh attempt after schema echo rejection and succeeds.
    reader_cfg_two = reader(None, provider_id="claude", max_calls=2).settings
    binding_sha_two = digest(
        binding_payload(
            fields=fields,
            roster=(),
            settings=reader_cfg_two,
            reader=reader_identity,
            request_sha256=REQUEST,
            template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
            allow_cloud=True,
            max_envelope_bytes=65536,
        )
    )
    echoed_two = ReadingReply.model_json_schema()
    echoed_two["properties"]["request_sha256"]["enum"] = [REQUEST]
    echoed_two["properties"]["binding_sha256"]["enum"] = [binding_sha_two]
    valid = json.dumps(
        {
            "request_sha256": REQUEST,
            "binding_sha256": binding_sha_two,
            "fields": [
                {
                    "field_id": "F1",
                    "presence": "absent",
                    "outside_roster": False,
                    "indexes": [],
                }
            ],
        }
    )
    audit_retry = claude_audit(
        tmp_path / "retry",
        [json.dumps(echoed_two), valid],
        configured=configured,
        role="reader",
    )
    reader_two = ModelTextReader(
        reader_cfg_two,
        reader_identity,
        reader_judge("claude", audit_retry.client_context, profile_allow_cloud=True),
        65536,
    )
    with bound_model_text_job(
        request_id="job-retry",
        request_sha256=REQUEST,
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: 5.0,
        replay=False,
    ):
        receipt = reader_two.read(fields, ())
    assert receipt.reader_provider_id == "claude"
    assert len(audit_retry.sdk_calls()) == 2
