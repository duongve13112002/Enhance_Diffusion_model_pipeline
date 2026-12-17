"""G9b (decision 315): deployment choices that had a source default are required profile values.

Each refusal case deletes one key from the committed development profile and expects a refusal:
a missing field is never completed from the source. Each override case sets a value that is not
the one the source used to supply and checks that it reaches the parsed settings.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction import (
    b3_cluster_smoke,
    correction_jobs,
    generation_jobs,
    knowledge_runtime,
    managed_embeddings,
    qwen21_editor,
    sam3_adapter,
    sam3_service,
)
from image_correction.config import KnowledgeEmbeddingSettings, RuntimeSettings

ROOT = Path(__file__).resolve().parents[2]
DEV = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))


def _embedding(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["knowledge"]["embedding"]
    return block


def _local_editor(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["editor"]["local"]
    return block


def _service_editor(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["editor"]["local_services"]["flux2-klein"]
    return block


CASES: tuple[tuple[str, Callable[[dict[str, Any]], dict[str, Any]], str], ...] = (
    ("editor-concurrency-mode", _local_editor, "concurrency_mode"),
    ("service-editor-concurrency-mode", _service_editor, "concurrency_mode"),
    ("scaling", lambda raw: raw, "scaling"),
    ("signals", lambda raw: raw, "signals"),
    ("negation-judgement", lambda raw: raw["correction"]["references"], "negation_judgement"),
)


def test_the_committed_profile_validates() -> None:
    RuntimeSettings.model_validate(copy.deepcopy(DEV))


@pytest.mark.parametrize(("case", "block", "key"), CASES, ids=[case[0] for case in CASES])
def test_a_missing_value_is_refused_and_never_completed_from_source(
    case: str, block: Callable[[dict[str, Any]], dict[str, Any]], key: str
) -> None:
    raw = copy.deepcopy(DEV)
    del block(raw)[key]
    with pytest.raises(ValueError, match=rf"{key}|every setting|must declare"):
        RuntimeSettings.model_validate(raw)


def test_the_embedding_precision_choice_is_a_required_key() -> None:
    block = _embedding(copy.deepcopy(DEV))
    with pytest.raises(ValueError, match="every setting"):
        KnowledgeEmbeddingSettings.model_validate(
            {key: value for key, value in block.items() if key != "allow_tf32"}
        )
    assert KnowledgeEmbeddingSettings.model_validate(block).allow_tf32 is False


def test_the_two_concurrency_modes_both_load_from_profile_values() -> None:
    settings = RuntimeSettings.model_validate(copy.deepcopy(DEV))
    assert settings.editor.local is not None
    modes = {settings.editor.local.concurrency_mode}
    modes.update(item.concurrency_mode for item in settings.editor.local_services.values())
    assert modes == {"micro_batch", "capacity_one"}


def test_an_unknown_concurrency_mode_is_refused() -> None:
    raw = copy.deepcopy(DEV)
    _local_editor(raw)["concurrency_mode"] = "serial"
    with pytest.raises(ValueError, match="concurrency_mode"):
        RuntimeSettings.model_validate(raw)


def _required(owner: type, name: str) -> bool:
    if dataclasses.is_dataclass(owner):
        field = next(item for item in dataclasses.fields(owner) if item.name == name)
        return field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING
    return bool(owner.model_fields[name].is_required())  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("owner", "names"),
    [
        (b3_cluster_smoke.LauncherSettings, ("lease_budget_policy",)),
        (managed_embeddings.ManagedEmbeddingSettings, ("family", "modalities")),
        (knowledge_runtime.ExternalEmbeddingRuntime, ("family", "prompt_owner")),
        (
            correction_jobs.CorrectionStoreLimits,
            ("handoff_max_attempts", "handoff_retry_backoff_seconds"),
        ),
        (
            sam3_adapter.Sam3AdapterConfig,
            ("instance_threshold", "mask_threshold", "max_response_bytes"),
        ),
        (sam3_service.Sam3ServiceConfig, ("max_image_pixels", "shutdown_timeout_seconds")),
        (qwen21_editor.Qwen21BackendConfig, ("condition_size_policy",)),
    ],
    ids=lambda value: value.__name__ if isinstance(value, type) else "fields",
)
def test_a_deployment_value_has_no_source_default(owner: type, names: tuple[str, ...]) -> None:
    assert [name for name in names if not _required(owner, name)] == []


def test_a_resume_limit_above_the_former_bound_is_a_profile_value() -> None:
    limits = generation_jobs.GenerationStoreLimits(5_000, 60, 60, 10, "resume", 25, 25)
    assert limits.max_resumes_per_job == 25
    assert not hasattr(generation_jobs, "MAX_RESUMES_BOUND")


def test_non_default_store_and_sam_values_reach_their_objects() -> None:
    limits = correction_jobs.CorrectionStoreLimits(
        busy_timeout_ms=100,
        handoff_max_attempts=7,
        handoff_retry_backoff_seconds=0.2,
        max_transaction_records=1,
        max_recovery_jobs=1,
        retention_seconds=1,
    )
    assert (limits.handoff_max_attempts, limits.handoff_retry_backoff_seconds) == (7, 0.2)
    service = sam3_service.Sam3ServiceConfig(
        max_image_bytes=1,
        max_request_body_bytes=2,
        max_queries_per_request=1,
        max_query_bytes=1,
        max_queue_size=1,
        max_batch_size=1,
        max_concurrent_requests=1,
        batch_window_seconds=0.0,
        request_deadline_seconds=1.0,
        worker_startup_timeout_seconds=1.0,
        max_image_pixels=1_048_576,
        shutdown_timeout_seconds=9.5,
    )
    assert (service.max_image_pixels, service.shutdown_timeout_seconds) == (1_048_576, 9.5)


def test_every_committed_qwen_contract_declares_its_condition_size_policy() -> None:
    missing: list[str] = []

    def walk(node: object, where: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if (
                    key == "prompt_contract"
                    and isinstance(value, dict)
                    and value.get("model_family") == "qwen-image-2.1"
                    and "condition_size_policy" not in value
                ):
                    missing.append(where)
                walk(value, f"{where}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{where}.{index}")

    from tests.support.tracked_configs import tracked_configs

    for path in tracked_configs(ROOT, "*.yaml", recursive=True):
        walk(yaml.safe_load(path.read_text(encoding="utf-8")), path.name)
    assert missing == []


def test_signals_values_other_than_the_former_defaults_reach_the_settings() -> None:
    raw = copy.deepcopy(DEV)
    raw["signals"] = {"retry_after_seconds": 17, "metrics_enabled": True, "ready_public": False}
    raw["scaling"]["max_replicas"] = 1
    settings = RuntimeSettings.model_validate(raw)
    assert settings.signals.retry_after_seconds == 17
    assert settings.signals.metrics_enabled is True
