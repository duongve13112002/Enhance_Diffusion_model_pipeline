"""R3 GEN-GEMINI: optional hosted Gemini text-to-image generator.

Fail-closed invariants under test (allowlists, not denylists):

* Nothing is sent without ``policy.allow_cloud`` and an enabled registry entry, and an
  exhausted call budget fails the request without any other generator being tried.
* A reference is sent only in ``rights_checked`` mode and only when its frozen rights grant
  cloud transfer, outlast the call and stay inside the configured bounds; every offered
  reference gets one recorded outcome with its hash.
* A prompt never names an image the model does not see.

Doubles are labelled: ``FakeInteractions`` stands in for the Gemini transport and
``FakeSecretLoader`` for the credential file; no provider is called, no key is read.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import dataclasses
import hashlib
import io
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from google.genai import errors as genai_errors
from google.genai import types
from google.genai._gaos.lib import compat_errors as nextgen_errors
from google.genai._gaos.types import interactions
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    LoopbackTestSecuritySettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.gemini_call_ledger import (
    GEMINI_GENERATION_CALL_SAFETY_MAXIMUM,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.gemini_generator import (
    GEMINI_GENERATOR_MODEL_REVISION,
    MAX_PROMPT_CHARACTERS,
    GeminiGenerator,
    GeminiGeneratorError,
    GeminiReference,
)
from image_correction.generation_registry import (
    GEMINI_CALL_BUDGET_SANITY_BOUND,
    GeminiGeneratorSettings,
)
from image_correction.image_generation import GenerationError
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.knowledge_auto_bundles import AutoBundleRights
from image_correction.paths import ProjectPathError
from image_correction.references import RightsAction
from image_correction.secrets import LoadedSecret, SecretLoadError
from tests.config_factories import gemini_generator_payload
from tests.sqlite_support import TEST_SQLITE_POLICY

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/gemini-generator.example.yaml"
DUMMY_KEY = "unit-test-gemini-key-never-sent"
KEY_FILE = "./.secrets/gemini.api-key"
NOW = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
CLOUD_OK = frozenset({RightsAction.SEND_TO_CLOUD, RightsAction.USE_AS_EDITOR_INPUT})


# Configuration -------------------------------------------------------------------------


def merged(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merged(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def committed(name: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs" / f"{name}.yaml").read_text(encoding="utf-8"))


def overlaid(name: str = "dev") -> dict[str, Any]:
    return merged(committed(name), yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))


def gemini_block(raw: dict[str, Any]) -> dict[str, Any]:
    block = raw["generation_pipeline"]["generators"]["gemini"]
    assert isinstance(block, dict)
    return block


def gemini_settings(**changes: Any) -> GeminiGeneratorSettings:
    block = {**gemini_block(overlaid()), **changes}
    return GeminiGeneratorSettings.model_validate(block)


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_committed_profiles_register_no_gemini_generator(name: str) -> None:
    settings = RuntimeSettings.model_validate(committed(name))
    assert settings.enabled_gemini_generators() == {}
    assert not settings.policy.allow_cloud
    assert all(
        generator.kind == "openai_images"
        for generator in settings.generation_pipeline.generators.values()  # type: ignore[union-attr]
    )


def test_overlay_is_a_fragment_not_a_profile() -> None:
    fragment = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert "schema_version" not in fragment and "profile" not in fragment
    block = fragment["generation_pipeline"]["generators"]["gemini"]
    assert block["cloud_references"] == "forbidden"
    assert set(block) == set(GeminiGeneratorSettings.model_fields)
    assert block == gemini_generator_payload()  # The factory cannot drift from the example.


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_overlay_applies_to_each_committed_profile(name: str) -> None:
    settings = RuntimeSettings.model_validate(overlaid(name))
    (enabled,) = settings.enabled_gemini_generators().items()
    assert enabled[0] == "gemini" and settings.policy.allow_cloud
    # The cloud generator is not an OpenAI-Images client and never joins that inventory.
    plain = RuntimeSettings.model_validate(committed(name))
    assert settings.enabled_generation_clients() == plain.enabled_generation_clients()


VALUE_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    "image_size": ("2K", ("8K", "1k", 512, None, "")),
    "aspect_ratio": ("16:9", ("7:5", "", 1)),
    "thinking_level": ("high", ("medium", "HIGH", None)),
    "max_calls_per_job": (2, (0, GEMINI_CALL_BUDGET_SANITY_BOUND + 1, True, "2", 2.5)),
    "max_calls_total": (30, (0, GEMINI_CALL_BUDGET_SANITY_BOUND + 1, 3, True)),
    "call_ledger_path": ("./runs/gen-gemini.sqlite3", ("", 5, "x" * 513)),
    "max_transport_attempts": (3, (0, 4, True)),
    "max_concurrent_requests": (3, (0, 7, True)),
    "request_timeout_seconds": (90.0, (0.0, 600.5, "90", True)),
    "max_candidate_bytes": (1024, (0, 67_108_865, True)),
    "max_output_pixels": (1000, (0, 268_435_457, True)),
    "cloud_references": ("rights_checked", ("allowed", "Forbidden", True, None)),
    "require_cloud_retention": (False, ("yes", 1, None)),
    "max_reference_images": (2, (-1, 14, True)),
    "max_reference_image_bytes": (1000, (0, 134_217_729, True)),
    "max_total_reference_bytes": (33_554_432, (0, 536_870_913, 100, True)),
    "api_key_file": (
        "./.secrets/generation-gemini.api-key",
        ("", "other/key", ".secrets/a/b", "../.secrets/k", ".secrets/..", "/.secrets/k", 4),
    ),
}


def test_every_field_has_an_override_and_a_refusal_row() -> None:
    covered = set(VALUE_ROWS) | {"kind", "enabled", "model"}
    assert set(GeminiGeneratorSettings.model_fields) == covered


@pytest.mark.parametrize("field", sorted(VALUE_ROWS))
def test_non_default_value_is_accepted_and_reaches_the_settings(field: str) -> None:
    accepted, _ = VALUE_ROWS[field]
    raw = overlaid()
    gemini_block(raw)[field] = accepted
    settings = RuntimeSettings.model_validate(raw).enabled_gemini_generators()["gemini"]
    assert getattr(settings, field) == accepted


@pytest.mark.parametrize(
    ("field", "bad"),
    [(field, bad) for field, (_, refusals) in sorted(VALUE_ROWS.items()) for bad in refusals],
    ids=[
        f"{field}-{index}"
        for field, (_, refusals) in sorted(VALUE_ROWS.items())
        for index, _ in enumerate(refusals)
    ],
)
def test_invalid_value_is_refused(field: str, bad: Any) -> None:
    raw = overlaid()
    gemini_block(raw)[field] = bad
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("field", sorted(set(GeminiGeneratorSettings.model_fields)))
def test_every_field_must_be_declared_explicitly(field: str) -> None:
    raw = overlaid()
    del gemini_block(raw)[field]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_unknown_field_other_model_and_other_kind_are_refused() -> None:
    for change in ({"surprise": 1}, {"model": "gemini-3.1-flash-image"}, {"kind": "gemini2"}):
        raw = overlaid()
        gemini_block(raw).update(change)
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(raw)


def test_per_job_budget_may_equal_the_total() -> None:
    settings = gemini_settings(max_calls_per_job=4, max_calls_total=4)
    assert settings.max_calls_per_job == settings.max_calls_total == 4


def test_per_job_budget_cannot_exceed_total_and_reference_bytes_must_fit_one_image() -> None:
    with pytest.raises(ValidationError, match="max_calls_per_job cannot exceed"):
        gemini_settings(max_calls_per_job=5, max_calls_total=4)
    with pytest.raises(ValidationError, match="total reference bytes"):
        gemini_settings(max_reference_image_bytes=10, max_total_reference_bytes=9)


def test_enabled_generator_requires_the_cloud_policy_and_a_disabled_one_does_not() -> None:
    raw = overlaid()
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError, match=r"requires policy.allow_cloud"):
        RuntimeSettings.model_validate(raw)
    gemini_block(raw)["enabled"] = False
    settings = RuntimeSettings.model_validate(raw)
    assert settings.enabled_gemini_generators() == {}
    assert not settings.generation_pipeline.generators["gemini"].enabled  # type: ignore[union-attr]


def test_loopback_test_security_excludes_an_enabled_generator() -> None:
    settings = RuntimeSettings.model_validate(overlaid())
    loopback = settings.model_copy(
        update={
            "loopback_test_security": LoopbackTestSecuritySettings(
                mode="temporary_credentials_v1", credential_project_root=".tmp/gen-gemini-loopback"
            )
        }
    )
    with pytest.raises(ValueError, match="excludes loopback test security"):
        loopback.validate_gemini_generator_boundary()


def test_generator_ledger_must_be_its_own() -> None:
    raw = overlaid()
    planner_ledger = raw["requirement_planner"]["gemini_call_ledger_path"]
    gemini_block(raw)["call_ledger_path"] = planner_ledger
    with pytest.raises(ValidationError, match="needs its own call ledger"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid()
    gemini_block(raw)["call_ledger_path"] = raw["claude"]["ledger"]["path"]
    with pytest.raises(ValidationError, match="needs its own call ledger"):
        RuntimeSettings.model_validate(raw)
    raw = overlaid()
    gemini_block(raw)["call_ledger_path"] = "./.TMP/Gemini-Call-Ledger.sqlite3"
    raw["requirement_planner"]["gemini_call_ledger_path"] = "./.tmp/gemini-call-ledger.sqlite3"
    raw["generation_pipeline"]["generators"]["gemini-two"] = {
        **gemini_block(raw),
        "call_ledger_path": "./.tmp/gemini-call-ledger.sqlite3/../Gemini-Call-Ledger.sqlite3",
    }
    with pytest.raises(ValidationError, match="own call ledger"):
        RuntimeSettings.model_validate(raw)


def test_credential_file_cannot_be_shared_with_another_provider_role() -> None:
    raw = overlaid()
    gemini_block(raw)["api_key_file"] = raw["claude"]["api_key_file"]
    with pytest.raises(ValidationError, match="key file must not be shared"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("path", ["./data/gen.sqlite3", "./models/gen.sqlite3", "./.cache/g.db"])
def test_ledger_path_outside_approved_directories_is_refused_at_resolution(path: str) -> None:
    raw = overlaid()
    gemini_block(raw)["call_ledger_path"] = path
    settings = RuntimeSettings.model_validate(raw)
    with pytest.raises((ConfigurationError, ProjectPathError)):
        resolve_runtime_settings(settings, ROOT)


def test_disabled_generator_paths_are_still_checked_at_resolution() -> None:
    raw = overlaid()
    raw["policy"]["allow_cloud"] = False
    gemini_block(raw).update(enabled=False, call_ledger_path="./data/x.sqlite3")
    with pytest.raises((ConfigurationError, ProjectPathError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)


def test_registry_selects_the_gemini_kind_and_the_openai_client_refuses_it() -> None:
    raw = overlaid()
    settings = RuntimeSettings.model_validate(raw)
    pipeline = settings.generation_pipeline
    assert pipeline is not None
    name, generator = pipeline.select_generator("gemini")
    assert name == "gemini" and isinstance(generator, GeminiGeneratorSettings)
    resolved = resolve_runtime_settings(settings, ROOT)
    resolved = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"vlm": None})
    )
    with pytest.raises(GenerationError) as refused:
        AsyncImageGenerationClient.from_resolved(resolved, generator_id="gemini")
    assert refused.value.code == "generator_kind_mismatch"
    gemini_block(raw)["enabled"] = False
    raw["policy"]["allow_cloud"] = False
    disabled = RuntimeSettings.model_validate(raw).generation_pipeline
    assert disabled is not None
    with pytest.raises(GenerationError) as unavailable:
        disabled.select_generator("gemini")
    assert unavailable.value.code == "generator_disabled"


def test_an_enabled_pipeline_cannot_default_to_a_disabled_gemini_entry() -> None:
    raw = overlaid()
    raw["policy"]["allow_cloud"] = False
    gemini_block(raw)["enabled"] = False
    raw["generation_pipeline"].update(enabled=True, default_generator="gemini")
    with pytest.raises(ValidationError, match="enabled default_generator"):
        RuntimeSettings.model_validate(raw)


# Fakes ---------------------------------------------------------------------------------


class FakeSecretLoader:
    """Test double for the project credential file; returns a dummy value only."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def load(self, path: str) -> LoadedSecret:
        self.calls += 1
        assert path == KEY_FILE
        if self.fail:
            raise SecretLoadError()
        return LoadedSecret(DUMMY_KEY)


def encoded(
    image_format: str = "JPEG", *, color: str = "red", size: tuple[int, int] = (4, 3)
) -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", size, color).save(output, format=image_format)
        return output.getvalue()


def interaction(
    images: tuple[tuple[bytes | str, str], ...] = ((encoded(), "image/jpeg"),),
    *,
    status: str = "completed",
    with_error: bool = False,
    uri: bool = False,
) -> interactions.Interaction:
    content: list[dict[str, Any]] = []
    for data, mime_type in images:
        text = data if isinstance(data, str) else base64.b64encode(data).decode("ascii")
        block: dict[str, Any] = {"type": "image", "mime_type": mime_type}
        block["uri" if uri else "data"] = "https://provider.invalid/x" if uri else text
        content.append(block)
    step: dict[str, Any] = {"type": "model_output", "content": content}
    if with_error:
        step["error"] = {"code": 7, "message": "blocked"}
    return interactions.Interaction.model_validate(
        {"id": "provider/response/1", "status": status, "steps": [step]}
    )


class FakeInteractions:
    """Test double for ``client.aio.interactions``; records every request."""

    def __init__(
        self,
        response: object | None = None,
        *,
        script: list[object] | None = None,
        delay: float = 0.0,
        overlap: int = 0,
    ) -> None:
        self.response = response if response is not None else interaction()
        self.script = script
        self.delay = delay
        self.overlap = overlap
        self.barrier = asyncio.Event()
        self.calls: list[dict[str, Any]] = []
        self.active = 0
        self.peak = 0

    async def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.overlap:
                if self.active >= self.overlap:
                    self.barrier.set()
                await asyncio.wait_for(self.barrier.wait(), timeout=2.0)
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.script is not None:
                step = self.script.pop(0)
                if isinstance(step, BaseException):
                    raise step
                return step
            return self.response
        finally:
            self.active -= 1


class FakeAsyncClient:
    def __init__(self, transport: FakeInteractions) -> None:
        self.interactions = transport
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class FakeClient:
    def __init__(self, transport: FakeInteractions) -> None:
        self.aio = FakeAsyncClient(transport)
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeClientFactory:
    def __init__(self, transport: FakeInteractions) -> None:
        self.transport = transport
        self.keys: list[str] = []
        self.http_options: list[types.HttpOptions] = []
        self.clients: list[FakeClient] = []

    def __call__(self, *, api_key: str, http_options: types.HttpOptions) -> FakeClient:
        self.keys.append(api_key)
        self.http_options.append(http_options)
        client = FakeClient(self.transport)
        self.clients.append(client)
        return client


@pytest.fixture
def ledger_path(project_tmp: Path) -> Path:
    return project_tmp / "gemini-generation-ledger.sqlite3"


def build(
    transport: FakeInteractions | None = None,
    *,
    ledger_path: Path,
    loader: FakeSecretLoader | None = None,
    allow_cloud: bool = True,
    now: datetime = NOW,
    **changes: Any,
) -> tuple[GeminiGenerator, FakeClientFactory, FakeSecretLoader, GeminiCallLedger]:
    settings = gemini_settings(**changes)
    ledger = GeminiCallLedger(
        ROOT,
        ledger_path,
        sqlite_policy=TEST_SQLITE_POLICY,
        generation_limit=settings.max_calls_total,
    )
    factory = FakeClientFactory(transport or FakeInteractions())
    actual_loader = loader or FakeSecretLoader()
    generator = GeminiGenerator(
        settings,
        actual_loader,  # type: ignore[arg-type]
        ledger,
        allow_cloud=allow_cloud,
        client_factory=factory,
        clock=lambda: now,
    )
    return generator, factory, actual_loader, ledger


def rights(
    *,
    granted: frozenset[RightsAction] = CLOUD_OK,
    retention: bool | None = True,
    expires_at: datetime | None = None,
) -> AutoBundleRights:
    return AutoBundleRights(
        policy_id="rights-policy",
        version_id="rights-v1",
        payload_sha256="b" * 64,
        expires_at=expires_at,
        granted_actions=granted,
        cloud_retention_allowed=retention,
    )


def reference(
    name: str, *, color: str = "blue", size: tuple[int, int] = (6, 5), **rights_changes: Any
) -> GeminiReference:
    data = encoded("PNG", color=color, size=size)
    return GeminiReference(
        reference_id=name,
        data=data,
        media_type="image/png",
        sha256=hashlib.sha256(data).hexdigest(),
        rights=rights(**rights_changes),
    )


# Behaviour -----------------------------------------------------------------------------


async def test_text_only_call_uses_the_verified_interactions_shape(ledger_path: Path) -> None:
    generator, factory, loader, ledger = build(ledger_path=ledger_path)
    result = await generator.generate("a red cube on a table", job_id="job-1")
    (call,) = factory.transport.calls
    assert call == {
        "model": "gemini-3.1-flash-lite-image",
        "input": [{"type": "text", "text": "a red cube on a table"}],
        "response_format": {"type": "image", "image_size": "1K", "mime_type": "image/jpeg"},
        "generation_config": {"thinking_level": "minimal"},
        "background": False,
        "store": False,
        "stream": False,
        "timeout": 180.0,
    }
    assert factory.keys == [DUMMY_KEY] and loader.calls == 1
    options = factory.http_options[0]
    assert options.retry_options is not None and options.retry_options.attempts == -1
    assert options.client_args == {"follow_redirects": False}
    assert all(client.closed and client.aio.closed for client in factory.clients)
    (image,) = result["images"]
    assert result["image_sha256s"] == (hashlib.sha256(image).hexdigest(),)
    assert result["identity"]["model_revision"] == GEMINI_GENERATOR_MODEL_REVISION
    assert result["qualified"] is False and result["quality_acceptance"] == "not_evaluated"
    assert result["cloud"]["cloud_references"] == {
        "policy": "forbidden",
        "offered": 0,
        "sent": (),
        "withheld": (),
    }
    assert await ledger.used(GeminiCallRole.GENERATION) == 1
    assert DUMMY_KEY not in repr(result) and DUMMY_KEY not in repr(generator)


async def test_configured_size_ratio_and_thinking_reach_the_request(ledger_path: Path) -> None:
    generator, factory, _, _ = build(
        ledger_path=ledger_path,
        image_size="2K",
        aspect_ratio="16:9",
        thinking_level="high",
        request_timeout_seconds=42.5,
    )
    await generator.generate("a lighthouse", job_id="job-2")
    (call,) = factory.transport.calls
    assert call["response_format"] == {
        "type": "image",
        "image_size": "2K",
        "mime_type": "image/jpeg",
        "aspect_ratio": "16:9",
    }
    assert call["generation_config"] == {"thinking_level": "high"} and call["timeout"] == 42.5


async def test_refused_without_the_cloud_policy_or_an_enabled_entry(ledger_path: Path) -> None:
    with pytest.raises(GeminiGeneratorError) as refused:
        build(ledger_path=ledger_path, allow_cloud=False)
    assert refused.value.reason == "cloud_not_allowed"
    with pytest.raises(GeminiGeneratorError) as disabled:
        build(ledger_path=ledger_path, enabled=False)
    assert disabled.value.reason == "generator_disabled"
    with pytest.raises(GeminiGeneratorError) as truthy:
        build(ledger_path=ledger_path, allow_cloud=1)  # type: ignore[arg-type]
    assert truthy.value.reason == "cloud_not_allowed"


async def test_ledger_ceiling_must_equal_the_configured_total(ledger_path: Path) -> None:
    settings = gemini_settings()
    ledger = GeminiCallLedger(
        ROOT, ledger_path, sqlite_policy=TEST_SQLITE_POLICY, generation_limit=999
    )
    with pytest.raises(GeminiGeneratorError) as mismatch:
        GeminiGenerator(settings, FakeSecretLoader(), ledger, allow_cloud=True)  # type: ignore[arg-type]
    assert mismatch.value.reason == "gemini_ledger_budget_mismatch"
    no_role = GeminiCallLedger(ROOT, ledger_path, sqlite_policy=TEST_SQLITE_POLICY)
    with pytest.raises(GeminiCallLedgerError):
        GeminiGenerator(settings, FakeSecretLoader(), no_role, allow_cloud=True)  # type: ignore[arg-type]


async def test_generation_limit_is_bounded_and_off_by_default(ledger_path: Path) -> None:
    with pytest.raises(ValueError, match="generation limit"):
        GeminiCallLedger(
            ROOT,
            ledger_path,
            sqlite_policy=TEST_SQLITE_POLICY,
            generation_limit=GEMINI_GENERATION_CALL_SAFETY_MAXIMUM + 1,
        )
    plain = GeminiCallLedger(ROOT, ledger_path, sqlite_policy=TEST_SQLITE_POLICY)
    with pytest.raises(GeminiCallLedgerError):
        plain.limit_for(GeminiCallRole.GENERATION)


@pytest.mark.parametrize(
    ("prompt", "job_id", "n"),
    [
        ("", "job", 1),
        ("   ", "job", 1),
        ("x" * (MAX_PROMPT_CHARACTERS + 1), "job", 1),
        ("a cat", "", 1),
        ("a cat", "bad id", 1),
        ("a cat", "j" * 129, 1),
        ("a cat", "job", 0),
        ("a cat", "job", True),
        ("a cat", "job", 1.0),
        (None, "job", 1),
    ],
    ids=[f"case{n}" for n in range(10)],
)
async def test_invalid_requests_are_refused_before_any_work(
    ledger_path: Path, prompt: Any, job_id: Any, n: Any
) -> None:
    generator, factory, loader, ledger = build(ledger_path=ledger_path)
    with pytest.raises(GeminiGeneratorError) as refused:
        await generator.generate(prompt, job_id=job_id, n=n)
    assert refused.value.reason == "gemini_request_invalid"
    assert not factory.transport.calls and loader.calls == 0
    assert await ledger.used(GeminiCallRole.GENERATION) == 0


async def test_n_images_make_n_budgeted_calls_that_overlap(ledger_path: Path) -> None:
    transport = FakeInteractions(overlap=2)
    generator, _, _, ledger = build(transport, ledger_path=ledger_path, max_concurrent_requests=2)
    result = await generator.generate("two bowls", job_id="job-3", n=2)
    assert len(result["images"]) == 2 and len(transport.calls) == 2
    assert transport.peak == 2  # Non-sequential: both calls were in flight together.
    assert await ledger.used(GeminiCallRole.GENERATION) == 2
    assert result["request"]["n"] == 2


async def test_the_concurrency_limit_is_enforced_per_generator(ledger_path: Path) -> None:
    transport = FakeInteractions(delay=0.02)
    generator, _, _, _ = build(
        transport, ledger_path=ledger_path, max_concurrent_requests=1, max_calls_per_job=3
    )
    await generator.generate("three bowls", job_id="job-4", n=3)
    assert len(transport.calls) == 3 and transport.peak == 1


async def test_per_job_budget_fails_before_any_call(ledger_path: Path) -> None:
    generator, factory, loader, ledger = build(ledger_path=ledger_path, max_calls_per_job=2)
    with pytest.raises(GeminiGeneratorError) as refused:
        await generator.generate("a cat", job_id="job-5", n=3)
    assert refused.value.reason == "cloud_budget_exhausted" and refused.value.status == "refused"
    assert not factory.transport.calls and loader.calls == 0
    assert await ledger.used(GeminiCallRole.GENERATION) == 0


async def test_total_budget_exhaustion_fails_without_a_fallback(ledger_path: Path) -> None:
    generator, factory, _, ledger = build(
        ledger_path=ledger_path, max_calls_per_job=2, max_calls_total=3
    )
    await generator.generate("a cat", job_id="job-6", n=2)
    # One slot is left: a two-image request is refused before it spends that slot.
    with pytest.raises(GeminiGeneratorError) as short:
        await generator.generate("a cat", job_id="job-7", n=2)
    assert short.value.reason == "cloud_budget_exhausted"
    assert await ledger.used(GeminiCallRole.GENERATION) == 2
    await generator.generate("a cat", job_id="job-8", n=1)
    with pytest.raises(GeminiGeneratorError) as spent:
        await generator.generate("a cat", job_id="job-9", n=1)
    assert spent.value.reason == "cloud_budget_exhausted"
    assert len(factory.transport.calls) == 3 and await ledger.used(GeminiCallRole.GENERATION) == 3


async def test_concurrent_jobs_cannot_overspend_the_total(ledger_path: Path) -> None:
    transport = FakeInteractions(delay=0.01)
    generator, _, _, ledger = build(
        transport, ledger_path=ledger_path, max_calls_per_job=2, max_calls_total=3
    )
    outcomes = await asyncio.gather(
        generator.generate("a cat", job_id="job-a", n=2),
        generator.generate("a dog", job_id="job-b", n=2),
        return_exceptions=True,
    )
    failures = [item for item in outcomes if isinstance(item, GeminiGeneratorError)]
    assert len(failures) >= 1 and all(f.reason == "cloud_budget_exhausted" for f in failures)
    assert len(transport.calls) <= 3 and await ledger.used(GeminiCallRole.GENERATION) <= 3


async def test_a_resubmitted_job_id_never_pays_twice(ledger_path: Path) -> None:
    generator, factory, _, ledger = build(ledger_path=ledger_path)
    await generator.generate("a cat", job_id="job-10")
    with pytest.raises(GeminiGeneratorError) as again:
        await generator.generate("a cat", job_id="job-10")
    assert again.value.reason == "gemini_call_already_attempted"
    assert len(factory.transport.calls) == 1 and await ledger.used(GeminiCallRole.GENERATION) == 1


@pytest.mark.parametrize("mode", ["forbidden", "rights_checked"])
async def test_forbidden_default_withholds_and_records_every_reference(
    ledger_path: Path, mode: str
) -> None:
    changes: dict[str, Any] = {} if mode == "forbidden" else {"cloud_references": "rights_checked"}
    refs = (reference("ref-a"), reference("ref-b", color="green"))
    generator, factory, _, _ = build(ledger_path=ledger_path, **changes)
    result = await generator.generate("a mug", job_id=f"job-{mode}", references=refs)
    lineage = result["cloud"]["cloud_references"]
    if mode == "forbidden":
        (call,) = factory.transport.calls
        assert call["input"] == [{"type": "text", "text": "a mug"}]
        assert lineage["sent"] == () and lineage["offered"] == 2
        assert [item["reason"] for item in lineage["withheld"]] == [
            "cloud_references_forbidden"
        ] * 2
        assert [item["sha256"] for item in lineage["withheld"]] == [r.sha256 for r in refs]
    else:
        (call,) = factory.transport.calls
        assert [block["type"] for block in call["input"]] == ["image", "image", "text"]
        assert lineage["withheld"] == ()


async def test_rights_checked_sends_only_references_with_cloud_rights(ledger_path: Path) -> None:
    ok = reference("ref-ok")
    no_grant = reference("ref-nogrant", color="green", granted=frozenset({RightsAction.STORE}))
    no_retention = reference("ref-noret", color="white", retention=None)
    expired = reference("ref-expired", color="black", expires_at=NOW - timedelta(days=1))
    ends_mid_call = reference("ref-short", color="gray", expires_at=NOW + timedelta(seconds=10))
    durable = reference("ref-durable", color="cyan", expires_at=NOW + timedelta(days=30))
    generator, factory, _, _ = build(
        ledger_path=ledger_path, cloud_references="rights_checked", max_reference_images=4
    )
    result = await generator.generate(
        "a mug",
        job_id="job-r1",
        references=(ok, no_grant, no_retention, expired, ends_mid_call, durable),
    )
    (call,) = factory.transport.calls
    assert call["input"] == [
        {
            "type": "image",
            "data": base64.b64encode(ok.data).decode("ascii"),
            "mime_type": "image/png",
        },
        {
            "type": "image",
            "data": base64.b64encode(durable.data).decode("ascii"),
            "mime_type": "image/png",
        },
        {"type": "text", "text": "a mug"},
    ]
    lineage = result["cloud"]["cloud_references"]
    assert lineage["policy"] == "rights_checked" and lineage["offered"] == 6
    assert [item["reference_id"] for item in lineage["sent"]] == ["ref-ok", "ref-durable"]
    assert lineage["sent"][0] == {
        "reference_id": "ref-ok",
        "sha256": ok.sha256,
        "media_type": "image/png",
        "byte_count": len(ok.data),
        "rights_policy_id": "rights-policy",
        "rights_version_id": "rights-v1",
        "rights_payload_sha256": "b" * 64,
    }
    assert {item["reference_id"]: item["reason"] for item in lineage["withheld"]} == {
        "ref-nogrant": "cloud_rights_not_granted",
        "ref-noret": "cloud_retention_not_granted",
        "ref-expired": "rights_expiring",
        "ref-short": "rights_expiring",
    }
    assert all(len(item["sha256"]) == 64 for item in lineage["withheld"])


async def test_rights_ending_exactly_when_the_call_may_end_are_withheld(
    ledger_path: Path,
) -> None:
    generator, _, _, _ = build(
        ledger_path=ledger_path, cloud_references="rights_checked", request_timeout_seconds=60.0
    )
    edge = reference("ref-edge", expires_at=NOW + timedelta(seconds=60))
    inside = reference("ref-inside", color="green", expires_at=NOW + timedelta(seconds=61))
    sent, withheld = generator.partition_references((edge, inside))
    assert sent == (inside,) and [item["reason"] for item in withheld] == ["rights_expiring"]


async def test_retention_grant_is_only_required_when_configured(ledger_path: Path) -> None:
    without = reference("ref-noret", retention=None)
    generator, _, _, _ = build(
        ledger_path=ledger_path, cloud_references="rights_checked", require_cloud_retention=False
    )
    sent, withheld = generator.partition_references((without,))
    assert sent == (without,) and withheld == ()


async def test_prompt_never_names_an_image_the_model_does_not_see(ledger_path: Path) -> None:
    generator, factory, _, ledger = build(
        ledger_path=ledger_path, cloud_references="rights_checked"
    )
    ok = reference("ref-ok")
    bad = reference("ref-bad", color="green", granted=frozenset())
    cases = (
        ("the mug from image 2", (ok,)),  # Index beyond the images sent.
        ("the mug from image 1", (ok, bad)),  # A withheld reference shifts the roster.
        ("the mug from Picture 1", ()),  # Text-only but the prompt names a picture.
    )
    for number, (prompt, refs) in enumerate(cases):
        with pytest.raises(GeminiGeneratorError) as refused:
            await generator.generate(prompt, job_id=f"job-m{number}", references=refs)
        assert refused.value.reason == "gemini_prompt_references_mismatch"
    await generator.generate("the mug from image 1", job_id="job-m9", references=(ok,))
    assert len(factory.transport.calls) == 1 and await ledger.used(GeminiCallRole.GENERATION) == 1


async def test_reference_count_and_byte_bounds_refuse_before_any_call(ledger_path: Path) -> None:
    refs = tuple(
        reference(f"ref-{n}", color=color) for n, color in enumerate(("red", "green", "blue"))
    )
    generator, factory, loader, _ = build(
        ledger_path=ledger_path, cloud_references="rights_checked", max_reference_images=2
    )
    with pytest.raises(GeminiGeneratorError) as many:
        await generator.generate("a mug", job_id="job-c1", references=refs)
    assert many.value.reason == "gemini_reference_limit_exceeded"
    size = len(refs[0].data)
    for changes in (
        {"max_reference_image_bytes": size - 1, "max_total_reference_bytes": size * 4},
        {"max_reference_image_bytes": size, "max_total_reference_bytes": size},
    ):
        generator, factory, loader, _ = build(
            ledger_path=ledger_path.with_name(f"b{len(changes)}{size}.sqlite3"),
            cloud_references="rights_checked",
            max_reference_images=3,
            **changes,
        )
        with pytest.raises(GeminiGeneratorError) as heavy:
            await generator.generate("a mug", job_id="job-c2", references=refs[:2])
        assert heavy.value.reason == "gemini_reference_bytes_exceeded"
        assert not factory.transport.calls and loader.calls == 0


async def test_forbidden_mode_ignores_reference_limits_because_nothing_is_sent(
    ledger_path: Path,
) -> None:
    refs = tuple(reference(f"ref-{n}") for n in range(6))
    generator, factory, _, _ = build(ledger_path=ledger_path, max_reference_images=0)
    result = await generator.generate("a mug", job_id="job-f1", references=refs)
    assert len(result["cloud"]["cloud_references"]["withheld"]) == 6
    assert factory.transport.calls[0]["input"] == [{"type": "text", "text": "a mug"}]


async def test_sdk_request_logging_refuses_reference_bytes(
    ledger_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_DEBUG", "1")
    generator, factory, _, _ = build(ledger_path=ledger_path, cloud_references="rights_checked")
    with pytest.raises(GeminiGeneratorError) as refused:
        await generator.generate("a mug", job_id="job-d1", references=(reference("ref-ok"),))
    assert refused.value.reason == "gemini_reference_logging_unsafe"
    assert not factory.transport.calls
    # Text-only requests carry no reference data, so the debug switch does not block them.
    await generator.generate("a mug", job_id="job-d2")


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (interaction(status="failed"), "gemini_provider_blocked"),
        (interaction(status="in_progress"), "gemini_interaction_incomplete"),
        (interaction(with_error=True), "gemini_provider_blocked"),
        (interaction(images=()), "gemini_image_missing"),
        (
            interaction(images=((encoded(), "image/jpeg"), (encoded(), "image/jpeg"))),
            "gemini_multiple_images",
        ),
        (interaction(uri=True), "gemini_inline_image_required"),
        (interaction(images=((encoded("PNG"), "image/png"),)), "gemini_image_mime_invalid"),
        (interaction(images=(("not base64!", "image/jpeg"),)), "gemini_image_data_invalid"),
        (interaction(images=((b"not an image", "image/jpeg"),)), "gemini_image_decode_invalid"),
        (
            interaction(images=((encoded("PNG"), "image/jpeg"),)),
            "gemini_image_mime_invalid",
        ),
    ],
)
async def test_unusable_responses_fail_the_request_and_stay_charged(
    ledger_path: Path, response: object, reason: str
) -> None:
    generator, factory, _, ledger = build(FakeInteractions(response), ledger_path=ledger_path)
    with pytest.raises(GeminiGeneratorError) as failed:
        await generator.generate("a cat", job_id="job-x1")
    assert failed.value.reason == reason and failed.value.status == "failed"
    assert await ledger.used(GeminiCallRole.GENERATION) == 1  # A dispatched call is spent.
    assert all(client.closed for client in factory.clients)


async def test_candidate_size_and_pixel_bounds(ledger_path: Path) -> None:
    big = encoded(size=(64, 64))
    for changes, reason in (
        ({"max_candidate_bytes": len(big) - 1}, "gemini_image_size_invalid"),
        ({"max_output_pixels": 64 * 64 - 1}, "gemini_image_decode_invalid"),
    ):
        generator, _, _, _ = build(
            FakeInteractions(interaction(images=((big, "image/jpeg"),))),
            ledger_path=ledger_path.with_name(f"{reason}.sqlite3"),
            **changes,
        )
        with pytest.raises(GeminiGeneratorError) as failed:
            await generator.generate("a cat", job_id="job-s1")
        assert failed.value.reason == reason


async def test_one_failed_candidate_fails_the_request_without_a_partial_result(
    ledger_path: Path,
) -> None:
    broken = genai_errors.APIError(500, {"status": "INTERNAL", "message": DUMMY_KEY})
    transport = FakeInteractions(script=[interaction(), broken])
    generator, _, _, ledger = build(transport, ledger_path=ledger_path, max_concurrent_requests=1)
    with pytest.raises(GeminiGeneratorError) as failed:
        await generator.generate("two cats", job_id="job-p1", n=2)
    assert failed.value.reason == "gemini_provider_unavailable" and failed.value.status == "failed"
    assert DUMMY_KEY not in str(failed.value) and failed.value.__cause__ is None
    assert await ledger.used(GeminiCallRole.GENERATION) == 2


async def test_rate_limit_retry_is_bounded_and_one_logical_call(ledger_path: Path) -> None:
    limited = genai_errors.APIError(429, {"status": "RESOURCE_EXHAUSTED", "message": DUMMY_KEY})
    transport = FakeInteractions(script=[limited, interaction()])
    generator, factory, _, ledger = build(
        transport, ledger_path=ledger_path, max_transport_attempts=2
    )
    result = await generator.generate("a cat", job_id="job-t1")
    assert len(result["images"]) == 1 and len(transport.calls) == 2
    assert len(factory.clients) == 2 and all(client.closed for client in factory.clients)
    assert await ledger.used(GeminiCallRole.GENERATION) == 1


@pytest.mark.parametrize(
    ("status", "attempts", "reason", "calls"),
    [
        (429, 1, "gemini_rate_limited", 1),  # Default: no retry at all.
        (429, 2, "gemini_rate_limited", 2),  # Retries stop at the configured bound.
        (500, 3, "gemini_provider_unavailable", 1),  # Ambiguous 5xx is never retried.
        (401, 3, "gemini_credential_rejected", 1),
    ],
)
async def test_retries_follow_the_configured_attempts_and_safe_statuses_only(
    ledger_path: Path, status: int, attempts: int, reason: str, calls: int
) -> None:
    error = genai_errors.APIError(status, {"status": "X", "message": DUMMY_KEY})
    transport = FakeInteractions(script=[error] * 3)
    generator, _, _, _ = build(transport, ledger_path=ledger_path, max_transport_attempts=attempts)
    with pytest.raises(GeminiGeneratorError) as failed:
        await generator.generate("a cat", job_id="job-t2")
    assert failed.value.reason == reason and len(transport.calls) == calls


async def test_timeout_and_connection_failures_are_ambiguous_and_redacted(
    ledger_path: Path,
) -> None:
    request = httpx.Request("POST", "https://provider.invalid/interactions")
    for number, (failure, reason) in enumerate(
        (
            (nextgen_errors.APITimeoutError(request), "gemini_timeout_ambiguous"),
            (nextgen_errors.APIConnectionError(request=request), "gemini_connection_failed"),
            (TimeoutError(DUMMY_KEY), "gemini_timeout_ambiguous"),
            (httpx.ConnectError(DUMMY_KEY), "gemini_connection_failed"),
        )
    ):
        generator, _, _, ledger = build(
            FakeInteractions(script=[failure]),
            ledger_path=ledger_path.with_name(f"t{number}.sqlite3"),
            max_transport_attempts=3,
        )
        with pytest.raises(GeminiGeneratorError) as failed:
            await generator.generate("a cat", job_id="job-t3")
        assert failed.value.reason == reason and DUMMY_KEY not in repr(failed.value)
        assert await ledger.used(GeminiCallRole.GENERATION) == 1


async def test_credential_failure_is_redacted_and_spends_nothing(ledger_path: Path) -> None:
    generator, factory, loader, ledger = build(
        ledger_path=ledger_path, loader=FakeSecretLoader(fail=True)
    )
    with pytest.raises(GeminiGeneratorError) as failed:
        await generator.generate("a cat", job_id="job-k1")
    assert failed.value.reason == "gemini_credential_unavailable" and loader.calls == 1
    assert not factory.clients and await ledger.used(GeminiCallRole.GENERATION) == 0


async def test_cancellation_settles_the_ledger_and_never_resends(ledger_path: Path) -> None:
    transport = FakeInteractions(delay=5.0)
    generator, factory, _, ledger = build(transport, ledger_path=ledger_path)
    task = asyncio.create_task(generator.generate("a cat", job_id="job-z1"))
    for _ in range(100):
        if transport.calls:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(transport.calls) == 1 and all(client.closed for client in factory.clients)
    assert await ledger.used(GeminiCallRole.GENERATION) == 1
    with pytest.raises(GeminiGeneratorError) as again:
        await generator.generate("a cat", job_id="job-z1")
    assert again.value.reason == "gemini_call_already_attempted"


@pytest.mark.parametrize(
    "change",
    [
        {"reference_id": ""},
        {"reference_id": "bad id"},
        {"data": b""},
        {"media_type": "image/gif"},
        {"sha256": "0" * 64},
        {"sha256": "A" * 64},
        {"rights": None},
    ],
)
def test_reference_carrier_rejects_inconsistent_material(change: dict[str, Any]) -> None:
    data = encoded("PNG")
    base: dict[str, Any] = {
        "reference_id": "ref-1",
        "data": data,
        "media_type": "image/png",
        "sha256": hashlib.sha256(data).hexdigest(),
        "rights": rights(),
    }
    with pytest.raises(GeminiGeneratorError) as refused:
        GeminiReference(**{**base, **change})
    assert refused.value.reason == "gemini_reference_invalid"


# Property: the rights partition ---------------------------------------------------------

ACTIONS = st.frozensets(st.sampled_from(list(RightsAction)))
EXPIRY = st.one_of(
    st.none(),
    st.integers(min_value=-86_400, max_value=86_400 * 3).map(lambda s: NOW + timedelta(seconds=s)),
)


@given(
    mode=st.sampled_from(["forbidden", "rights_checked"]),
    require_retention=st.booleans(),
    grants=st.lists(
        st.tuples(ACTIONS, st.sampled_from([None, True, False]), EXPIRY), min_size=0, max_size=6
    ),
)
def test_partition_sends_only_references_that_pass_every_gate(
    mode: str, require_retention: bool, grants: list[tuple[Any, Any, Any]]
) -> None:
    settings = gemini_settings(cloud_references=mode, require_cloud_retention=require_retention)
    generator = GeminiGenerator.__new__(GeminiGenerator)
    generator._settings = settings  # type: ignore[misc]
    generator._clock = lambda: NOW
    offered = tuple(
        reference(
            f"r{n}",
            color=("red", "green", "blue", "white", "black", "gray")[n],
            granted=granted,
            retention=retention,
            expires_at=expires,
        )
        for n, (granted, retention, expires) in enumerate(grants)
    )
    sent, withheld = generator.partition_references(offered)
    horizon = NOW + timedelta(seconds=settings.request_timeout_seconds)
    assert {r.reference_id for r in sent}.isdisjoint(w["reference_id"] for w in withheld)
    assert len(sent) + len(withheld) == len(offered)
    assert [r.reference_id for r in offered if r in sent] == [r.reference_id for r in sent]
    for item in sent:
        rule = item.rights
        assert mode == "rights_checked"
        assert RightsAction.SEND_TO_CLOUD in rule.granted_actions
        assert not require_retention or rule.cloud_retention_allowed is True
        assert rule.expires_at is None or (
            rule.expires_at.tzinfo is not None and rule.expires_at > horizon
        )
    if mode == "forbidden":
        assert sent == ()


@pytest.fixture(autouse=True)
def _no_ambient_debug(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.delenv("GOOGLE_GENAI_DEBUG", raising=False)
    yield
