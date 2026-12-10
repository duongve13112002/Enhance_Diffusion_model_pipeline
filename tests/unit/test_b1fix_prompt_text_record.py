"""b1fix A4: the opt-in prompt texts beside their digests in the generation job record.

Decision 567 keeps the rewritten prompt in memory only, so every committed profile carries
``generation_pipeline.prompt_text_record.enabled: false``; an evaluation profile may turn it on.
A stored text is bounded (never cut) and re-checked against its digest on read and on resume.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import GenerationPipelineSettings, GenerationPromptTextRecordSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    PLANNER_UNAVAILABLE,
    GenerationPipelineError,
    StageFailureError,
    prompt_text_record,
    recorded_prompt_texts,
)
from image_correction.generation_resume import PROMPT_UNAVAILABLE
from tests.support.tracked_configs import tracked_configs
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_generation_pipeline_failures import finished, no_sleep
from tests.unit.test_generation_resume_pipeline import crash, job_of, restart

ROOT = Path(__file__).resolve().parents[2]


def record_on() -> GenerationPromptTextRecordSettings:
    return GenerationPromptTextRecordSettings.model_validate({"enabled": True, "max_bytes": 64})


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_off_stores_nothing() -> None:
    off = GenerationPromptTextRecordSettings.model_validate({"enabled": False, "max_bytes": 64})
    assert prompt_text_record("a cat", "a small cat", off) == {}


def test_on_stores_both_texts_and_skips_an_absent_enhancement() -> None:
    assert prompt_text_record("a cat", "a small cat", record_on()) == {
        "generator_prompt_text": "a cat",
        "enhanced_prompt_text": "a small cat",
    }
    assert prompt_text_record("a cat", None, record_on()) == {"generator_prompt_text": "a cat"}


def test_a_text_over_the_utf8_bound_is_named_never_cut() -> None:
    # 32 three-byte characters are 96 UTF-8 bytes: over 64 although only 32 characters long.
    long = "ạ" * 32
    record = prompt_text_record("short", long, record_on())
    assert record == {
        "generator_prompt_text": "short",
        "prompt_text_omitted": {"enhanced_prompt_text": "too_large"},
    }
    exact = "x" * 64
    assert prompt_text_record(exact, None, record_on()) == {"generator_prompt_text": exact}


def test_a_stored_text_is_rechecked_against_its_digest() -> None:
    block: dict[str, Any] = {
        "generator_prompt_sha256": sha("a cat"),
        "enhanced_prompt_sha256": sha("a small cat"),
        **prompt_text_record("a cat", "a small cat", record_on()),
    }
    assert recorded_prompt_texts(block) == {
        "generator_prompt_text": "a cat",
        "enhanced_prompt_text": "a small cat",
    }
    assert recorded_prompt_texts({"generator_prompt_sha256": sha("a cat")}) == {}
    for key, value in (("generator_prompt_text", "a dog"), ("enhanced_prompt_text", 7)):
        tampered = {**block, key: value}
        with pytest.raises(GenerationPipelineError, match="prompt_text_digest_mismatch"):
            recorded_prompt_texts(tampered)


@pytest.mark.asyncio
async def test_the_job_record_keeps_the_text_and_a_tampered_text_refuses_the_resume(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings(
        prompt_text_record=GenerationPromptTextRecordSettings.model_validate(
            {"enabled": True, "max_bytes": 16384}
        )
    )
    crashed = await crash(tmp_path, at="generate2", seed=41, settings=settings)
    summary = dict(job_of(crashed).record["prompt"])
    assert sha(summary["generator_prompt_text"]) == summary["generator_prompt_sha256"]
    summary["generator_prompt_text"] = summary["generator_prompt_text"] + " "
    crashed.store.merge_record(
        crashed.job_id, expected_resumes=0, record_update={"prompt": summary}
    )
    service, second, recovered = await restart(crashed, tmp_path)
    assert recovered == ((crashed.job_id, GenerationJobState.FAILED, PROMPT_UNAVAILABLE),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_the_committed_default_keeps_the_text_out_of_the_record(tmp_path: Path) -> None:
    crashed = await crash(tmp_path, at="generate2", seed=42)
    prompt = job_of(crashed).record["prompt"]
    assert "generator_prompt_text" not in prompt and "enhanced_prompt_text" not in prompt


@pytest.mark.asyncio
async def test_the_planner_down_path_records_the_same_opt_in_text(tmp_path: Path) -> None:
    settings = pipeline_settings(
        prompt_text_record=GenerationPromptTextRecordSettings.model_validate(
            {"enabled": True, "max_bytes": 16384}
        )
    )
    service, scripted, _ = make_service(tmp_path, settings=settings, sleep=no_sleep)

    def down(_context: Any) -> None:
        raise StageFailureError(PLANNER_UNAVAILABLE)

    scripted.on_plan = down
    job = await finished(service, n=2)
    prompt = job.record["prompt"]
    assert prompt["generator_prompt_text"] == PROMPT_TAGS
    assert sha(PROMPT_TAGS) == prompt["generator_prompt_sha256"]
    assert "enhanced_prompt_text" not in prompt
    await service.aclose()


def dev_block() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    return dict(raw["generation_pipeline"])


def test_every_committed_generation_pipeline_declares_the_record_off() -> None:
    seen = 0
    for path in tracked_configs(ROOT, "*.yaml"):
        if path.parent.name == "overlays":
            continue  # An overlay deep-merges onto its base profile and inherits the key.
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        pipeline = raw.get("generation_pipeline") if isinstance(raw, dict) else None
        memory = pipeline.get("model_memory_pass") if isinstance(pipeline, dict) else None
        if isinstance(memory, dict) and "stage_seconds" in memory:
            assert isinstance(pipeline, dict)
            seen += 1
            assert pipeline.get("prompt_text_record") == {
                "enabled": False,
                "max_bytes": 16384,
            }, path.name
    assert seen


def test_a_non_default_record_setting_loads() -> None:
    block = dev_block()
    block["prompt_text_record"] = {"enabled": True, "max_bytes": 2048}
    parsed = GenerationPipelineSettings.model_validate(block)
    assert parsed.prompt_text_record.model_dump() == {"enabled": True, "max_bytes": 2048}


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="missing"),
        pytest.param({"enabled": True}, id="partial"),
        pytest.param({"enabled": True, "max_bytes": 0}, id="zero"),
        pytest.param({"enabled": "yes", "max_bytes": 10}, id="not-bool"),
        pytest.param({"enabled": True, "max_bytes": 10, "extra": 1}, id="extra"),
    ],
)
def test_an_invalid_record_setting_is_refused(value: dict[str, Any] | None) -> None:
    block = dev_block()
    if value is None:
        block.pop("prompt_text_record")
    else:
        block["prompt_text_record"] = value
    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(block)
