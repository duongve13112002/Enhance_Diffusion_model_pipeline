"""Real paid adapter and ledger paths against offline transport and credential doubles."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction import knowledge_store_description_run as journal
from image_correction.claude_call_ledger import StoreTransferWindowError
from image_correction.claude_settings import ClaudeSettings
from image_correction.claude_usd_budget import resolve_time_zone
from image_correction.knowledge_curator_import import CuratorImportError
from image_correction.knowledge_store_description_lanes import (
    ClaudeDescriptionSender,
    OpenAIDescriptionSender,
    maximum_description_usd,
)
from image_correction.openai_vlm_ledger import JobLimitError, OpenAILedger, maximum_cost
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.openai_vlm_settings import OpenAIVlmSettings, load_codec
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.secrets import LoadedSecret, SecretLoadError
from image_correction.vlm_provider_ids import DESCRIBE_ROLE
from image_correction.vlm_providers import StageBinding
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, client, message
from tests.unit.test_knowledge_store_description import _source, plan, reply, settings
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_openai_vlm import profile as openai_profile
from tests.unit.test_store_transfer_config import labelled_haiku_window_payload

pytestmark = pytest.mark.usefixtures("no_network")
VISION_OVERLAY = (
    Path(__file__).resolve().parents[2] / "configs/overlays/openai-vlm-vision.example.yaml"
)


@pytest.mark.parametrize("fault", ["null", "cut", "timeout", "refusal", "key", "budget", "usd"])
def test_claude_description_spend_and_replan(project_tmp: Path, fault: str) -> None:
    root = project_tmp
    journal_dir = root / "journal"
    journal_dir.mkdir()
    source = _source(128)
    policy = settings(journal_dir)
    config = labelled_haiku_window_payload(
        "fixture-description", reader_limit=1 if fault == "budget" else 8
    )["claude"]
    config["sdk_max_retries"] = 0
    usd = config["escalation"]["budget"]["usd"]
    month = datetime.now(resolve_time_zone(usd["time_zone"])).strftime("%Y-%m")
    usd["monthly_credit_usd"][month] = 0.000001 if fault == "usd" else 100.0
    configured = ClaudeSettings.model_validate(config)
    schedule = replace(plan(source, policy), model=configured.model_id)
    first, second = [reply(call) for call in schedule.calls]
    null_reply = json.loads(json.dumps(second))
    null_reply["items"][0]["description"] = None
    bad = {
        "null": message(json.dumps(null_reply)),
        "cut": message("partial", stop="max_tokens"),
        "timeout": TimeoutError(),
        "refusal": message("refused", stop="refusal"),
    }.get(fault)
    responses = iter([message(json.dumps(first)), bad, message(json.dumps(second))])

    class TransportDouble(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            result = next(responses)
            if isinstance(result, Exception):
                raise result
            return result

    class CredentialDouble(DummySecretLoader):
        def validate_file(self, configured_path: str) -> None:
            if fault == "key":
                raise SecretLoadError()

    transport = TransportDouble()
    secret = CredentialDouble()
    adapter, _, _ = client(root, configured=configured, fake=transport, secret=secret)
    paths = ProjectPaths(root)
    resolved = SimpleNamespace(settings=SimpleNamespace(claude=configured), project_paths=paths)
    backend = SimpleNamespace(provider="claude")
    quote = Fraction(maximum_description_usd(resolved, backend, 2))
    assert quote > 0 and quote == 2 * Fraction(maximum_description_usd(resolved, backend, 1))

    @contextmanager
    def sender() -> Iterator[ClaudeDescriptionSender]:
        yield ClaudeDescriptionSender(
            adapter,
            SimpleNamespace(project_paths=ProjectPaths(root)),
            configured.request_timeout_seconds,
        )

    def run(approval: str) -> Any:
        return journal.run_descriptions(
            root,
            policy,
            schedule,
            approval,
            source[0].sources,
            verify_input=lambda: None,
            open_sender=sender,
        )

    if fault in ("key", "budget", "usd"):
        with pytest.raises((SecretLoadError, StoreTransferWindowError, CuratorImportError)):
            run(schedule.sha256)
        assert not list(journal_dir.glob("*.claim")) and not transport.calls and secret.calls == 0
        return
    if fault == "null":
        descriptions, _ = run(schedule.sha256)
        assert descriptions[("b", "concept-b-0")] is None
        remaining, held = journal.inspect_descriptions(root, policy, schedule)
        assert not remaining.calls and not held
        run(remaining.sha256)
        assert len(transport.calls) == 2
        return
    with pytest.raises((PlannerProviderError, TimeoutError)):
        run(schedule.sha256)
    remaining, held = journal.inspect_descriptions(root, policy, schedule)
    assert not remaining.calls and len(held) == 1 and len(transport.calls) == 2
    journal.resolve_description_call(root, policy, held[0]["claim_id"], "release")
    remaining, held = journal.inspect_descriptions(root, policy, schedule)
    assert remaining.calls == schedule.calls[1:] and not held
    with pytest.raises(CuratorImportError, match="approved description schedule"):
        run(schedule.sha256)
    run(remaining.sha256)
    assert len(transport.calls) == 3
    assert transport.calls[0]["messages"] != transport.calls[2]["messages"]
    assert transport.calls[1]["messages"] == transport.calls[2]["messages"]


def _openai_settings(
    root: Path,
    job_grants: list[dict[str, Any]],
    *,
    window_id: str,
    role_limit: int,
    usd: float,
) -> OpenAIVlmSettings:
    raw = openai_profile()["openai_vlm"]
    raw["max_retries"] = 0
    raw["window"].update(
        authorizing_decision=window_id,
        role_limits={DESCRIBE_ROLE: role_limit},
        max_calls_per_job=role_limit,
        max_window_usd=usd,
        job_manifest_path=f"configs/{window_id}.json",
    )
    raw["ledger"]["path"] = f"runs/{window_id}.sqlite3"
    # The role sends pictures, so a text-only capability must not load. The reviewed limits
    # come from the committed vision overlay.
    with pytest.raises(ValidationError, match="requires reviewed image capability"):
        OpenAIVlmSettings.model_validate(raw)
    vision_overlay = yaml.safe_load(VISION_OVERLAY.read_text(encoding="utf-8"))["openai_vlm"]
    raw["capability"]["vision"] = vision_overlay["capability"]["vision"]
    raw["max_request_bytes"] = vision_overlay["max_request_bytes"]
    block = OpenAIVlmSettings.model_validate(raw)
    manifest = root / block.window.job_manifest_path
    manifest.parent.mkdir(exist_ok=True)
    manifest.write_bytes(
        json.dumps(
            {
                "schema": "openai-vlm-jobs-v2",
                "authorizing_decision": block.window.authorizing_decision,
                "limits": {"variants": [block.grant_sha256], "grants": job_grants},
                "jobs": [
                    {key: grant[key] for key in ("mode", "original_sha256")} for grant in job_grants
                ],
            }
        ).encode()
    )
    raw["window"]["job_manifest_sha256"] = sha256(manifest.read_bytes()).hexdigest()
    return OpenAIVlmSettings.model_validate(raw)


def _openai_output(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": json.dumps(body)}],
            }
        ]
    }


@pytest.mark.parametrize("fault", ["null", "429", "key", "budget"])
def test_openai_description_spend_and_replan(
    project_tmp: Path,
    fault: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp
    journal_dir = root / "journal"
    journal_dir.mkdir()
    source = _source(128)
    policy = settings(journal_dir)
    model = openai_profile()["openai_vlm"]["model"]
    schedule = replace(plan(source, policy, provider="openai"), model=model)
    by_sha = {asset.sha256: asset for asset in source[0].sources.values()}
    config = _openai_settings(
        root,
        OpenAIDescriptionSender.grant_rows(schedule.calls, by_sha),
        window_id="918001",
        role_limit=1,
        usd=0.000001 if fault == "budget" else 100.0,
    )
    resolved = SimpleNamespace(settings=SimpleNamespace(openai_vlm=config))
    backend = SimpleNamespace(provider="openai")
    assert Fraction(maximum_description_usd(resolved, backend, 2)) == (
        2 * maximum_cost(config, config.max_output_tokens)
    )
    first, second = [reply(call) for call in schedule.calls]
    null_reply = json.loads(json.dumps(second))
    null_reply["items"][0]["description"] = None
    http_calls = mock_sdk(
        monkeypatch,
        [
            _openai_output(first),
            429 if fault == "429" else _openai_output(null_reply),
            _openai_output(second),
        ],
    )
    credential_reads = []

    class CredentialDouble:
        def validate_file(self, path: str) -> None:
            if fault == "key":
                raise SecretLoadError()

        def load(self, path: str) -> LoadedSecret:
            credential_reads.append(path)
            return LoadedSecret(DUMMY)

    def build(configured: OpenAIVlmSettings) -> OpenAIVlmProvider:
        ledger = OpenAILedger(
            ProjectPaths(root), configured, stage=StageBinding(DESCRIBE_ROLE, "generate")
        )
        return OpenAIVlmProvider(
            ledger, CredentialDouble(), load_codec(DESCRIBE_ROLE, None), "test"
        )

    adapter = build(config)

    @contextmanager
    def sender() -> Iterator[OpenAIDescriptionSender]:
        # The SDK does platform setup before reaching the offline transport.
        yield OpenAIDescriptionSender(adapter, adapter.timeout_seconds)

    def run(approval: str, selected: Any = schedule) -> Any:
        return journal.run_descriptions(
            root,
            policy,
            selected,
            approval,
            source[0].sources,
            verify_input=lambda: None,
            open_sender=sender,
        )

    if fault in ("key", "budget"):
        from image_correction.openai_vlm_ledger import DollarsExhaustedError

        with pytest.raises(SecretLoadError if fault == "key" else DollarsExhaustedError):
            run(schedule.sha256)
        assert not list(journal_dir.glob("*.claim")) and not http_calls and not credential_reads
        return
    if fault == "null":
        descriptions, _ = run(schedule.sha256)
        assert descriptions[("b", "concept-b-0")] is None
        remaining, held = journal.inspect_descriptions(root, policy, schedule)
        assert not remaining.calls and not held
        run(remaining.sha256)
        assert len(http_calls) == 2
        return
    with pytest.raises(PlannerProviderError) as caught:
        run(schedule.sha256)
    assert caught.value.outcome is PlannerAttemptOutcome.RATE_LIMITED
    _, held = journal.inspect_descriptions(root, policy, schedule)
    assert len(held) == 1 and len(http_calls) == 2
    journal.resolve_description_call(root, policy, held[0]["claim_id"], "release")
    remaining, held = journal.inspect_descriptions(root, policy, schedule)
    assert remaining.calls == schedule.calls[1:] and not held
    with pytest.raises(JobLimitError):
        run(remaining.sha256)
    assert len(http_calls) == 2
    new_config = _openai_settings(
        root,
        OpenAIDescriptionSender.grant_rows(remaining.calls, by_sha),
        window_id="918002",
        role_limit=1,
        usd=100.0,
    )
    adapter = build(new_config)
    changed = replace(schedule, config_sha256=new_config.window.job_manifest_sha256)
    remaining, held = journal.inspect_descriptions(root, policy, changed)
    assert remaining.calls == schedule.calls[1:] and not held
    run(remaining.sha256, changed)
    assert len(http_calls) == 3 and len(credential_reads) == 3
    assert http_calls[1]["input"] == http_calls[2]["input"]
