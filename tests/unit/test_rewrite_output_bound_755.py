"""Decision 755 (D4, C7): the per-provider rewrite bound on the local and Gemini routes.

Every provider here is a labelled test double (``LoopingTransport``, ``FakeGeminiProvider``);
nothing is live inference and no model, GPU or provider is called.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import gemini_vlm_provider as gvp
from image_correction import prompt_enhancement as pe
from image_correction.qwen_client import AsyncQwenClient
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerAttemptOutcome, PlannerProviderError
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError
from image_correction.vlm_selection import PromptEnhancementSettings
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.unit import test_qwen_client as qwen

LOOP_TEXT = '{"prompt": "' + "a red cup, " * 200
VALID_PREFIX = '{"prompt": "a red cup", "image_references": []}'


class LoopingTransport(qwen.AsyncFakeTransport):
    """Test double: a small local VLM that loops until the completion bound cuts it."""

    def __init__(self, content: str) -> None:
        super().__init__()
        self.content = content
        self.calls: list[dict[str, Any]] = []

    async def create_completion(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        response = qwen._response(self.content, finish="length")
        response["usage"] = {
            "prompt_tokens": 900,
            "completion_tokens": kwargs["max_output_tokens"],
            "total_tokens": 900 + kwargs["max_output_tokens"],
        }
        return response


def _settings(**overrides: Any) -> PromptEnhancementSettings:
    payload: dict[str, Any] = {
        "mode": "vlm",
        "verify_caller_supplied": False,
        "provider_id": "local",
        "gemini_max_calls_per_job": None,
        "same_intent": {
            "enabled": False,
            "max_calls_per_job": 1,
            "timeout_seconds": 30.0,
            "max_output_tokens": 256,
        },
        "rewrite_check_order": "reader_first",
        "calls_per_request": 1,
        "verification_calls_per_request": 1,
        "call_timeout_seconds": 30.0,
        "timeout_seconds": 60.0,
        "max_output_tokens": 8192,
        "rewrite_max_output_tokens": 1024,
    }
    return PromptEnhancementSettings.model_validate(payload | overrides)


def _call_kwargs() -> dict[str, Any]:
    # Only the arguments the rewrite call reads before the cut; the rest are never reached.
    return {
        "original": "a red cup on a table",
        "supplied": None,
        "ledger": None,
        "ledger_untrusted": False,
        "budget": None,
        "generator_identity": {},
        "generator_limit": 512,
        "request_id": "job-755-rewrite",
        "original_format": None,
        "system_text": "Rewrite the prompt.",
        "references": (),
        "reference_count": 0,
        "compose": None,
        "reference_roster": (),
        "model_writer": None,
    }


def _run_rewrite(client: Any, bound: int | None) -> tuple[tuple[str | None, str], dict[str, Any]]:
    enhancer = pe.PromptEnhancer(
        _settings(),
        client_context=None,
        call_identity={},
        project_root=Path(__file__).resolve().parents[2],
        limits=None,
        cleanup_timeout_seconds=1.0,
    )
    lineage: dict[str, Any] = {}
    kwargs = _call_kwargs() | {"lineage": lineage, "rewrite_max_output_tokens": bound}

    async def call() -> tuple[str | None, str]:
        deadline = asyncio.get_running_loop().time() + enhancer.settings.timeout_seconds
        return await enhancer._calls(client, work_deadline=deadline, **kwargs)

    return asyncio.run(call()), lineage


@pytest.mark.parametrize("content", [LOOP_TEXT, VALID_PREFIX], ids=["loop", "parsable_prefix"])
def test_local_rewrite_loop_cut_at_the_bound_is_truncated(tmp_path, content):
    # Replays the measured replay-2 shape: the 2B loops until the bound ends it (finish length).
    transport = LoopingTransport(content)
    config = QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local")
    client = AsyncQwenClient(project_root=tmp_path, config=config, transport=transport)
    bound = min(1024, config.max_output_tokens)
    (prompt, reason), lineage = _run_rewrite(client, bound)
    assert (prompt, reason) == (None, pe.REWRITE_OUTPUT_TRUNCATED)
    # One call at the profile bound, no retry of any kind (186: plain prompt).
    assert [call["max_output_tokens"] for call in transport.calls] == [bound]
    record = lineage["rewrite_output_bound"]
    assert record["provider_id"] == "local"
    assert record["finish_reason"] == "length"
    assert record["max_output_tokens"] == bound
    assert record["completion_tokens"] == bound
    assert record["prompt_tokens"] == 900


def test_local_call_bound_above_the_stage_budget_is_refused_before_sending(tmp_path):
    transport = LoopingTransport(VALID_PREFIX)
    config = QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local")
    client = AsyncQwenClient(project_root=tmp_path, config=config, transport=transport)
    for bad in (config.max_output_tokens + 1, 0, True):
        with pytest.raises(ValueError, match="within the stage budget"):
            _run_rewrite(client, bad)
    assert transport.calls == []


def test_unbounded_rewrite_keeps_its_own_truncation_code(tmp_path):
    transport = LoopingTransport(VALID_PREFIX)
    config = QwenClientConfig(base_url="http://127.0.0.1:8080/v1", expected_model="qwen-local")
    client = AsyncQwenClient(project_root=tmp_path, config=config, transport=transport)
    with pytest.raises(Exception) as caught:
        _run_rewrite(client, None)
    assert getattr(caught.value, "code", None) == "truncated_response"
    assert transport.calls[0]["max_output_tokens"] == config.max_output_tokens


def test_gemini_cut_maps_to_the_closed_code():
    error = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
    )
    record = pe._rewrite_cut_record(error, 1024)
    assert record is not None
    assert (record["provider_id"], record["finish_reason"]) == ("gemini", "MAX_TOKENS")
    assert pe._rewrite_cut_record(error, None) is None
    other = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
    assert pe._rewrite_cut_record(other, 1024) is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"rewrite_max_output_tokens": 8193}, "at most vlm.enhancement.max_output_tokens"),
        ({"rewrite_max_output_tokens": 0}, "greater than or equal to 1"),
        ({"rewrite_max_output_tokens": "1024"}, "valid integer"),
        ({"provider_id": "claude"}, "null on the claude route"),
    ],
)
def test_rewrite_bound_field_refusals(overrides, message):
    with pytest.raises(ValueError, match=message):
        _settings(**overrides)


def test_rewrite_bound_is_absent_from_the_dump_when_unset():
    unset = _settings(rewrite_max_output_tokens=None)
    assert "rewrite_max_output_tokens" not in unset.model_dump()
    assert _settings().model_dump()["rewrite_max_output_tokens"] == 1024


def _gemini_shape_owner(bound: int) -> Any:
    return SimpleNamespace(
        _settings=SimpleNamespace(images=None, send_images=False, max_output_tokens=bound)
    )


def test_gemini_request_bound_shape_and_projection():
    owner = _gemini_shape_owner(2048)
    schema = pe.EnhancementOutput.model_json_schema()

    def request(bound: Any) -> ProviderRequest:
        return ProviderRequest("call-1", "rewrite", "system", "user", schema, (), bound)

    # The rewrite schema stays inside the provider's JSON Schema subset (C7).
    gvp.GeminiVlmProvider._checked_shape(owner, request(1024))
    gvp.GeminiVlmProvider._checked_shape(owner, request(None))
    for bad in (2049, 0, True, 10.0):
        with pytest.raises(ProviderSetupError, match="wrong shape"):
            gvp.GeminiVlmProvider._checked_shape(owner, request(bad))
    settings = owner._settings
    assert gvp._call_bound(request(None), settings) == 2048
    assert gvp._call_bound(request(1024), settings) == 1024


class FakeGeminiProvider:
    """Test double of the Gemini stage provider (no SDK, no ledger, no network)."""

    model_id = "gemini-test-model"
    timeout_seconds = 30.0

    def __init__(self, images_per_call: int = 4, shortfall: str | None = None) -> None:
        self.requests: list[ProviderRequest] = []
        self.call_id_keys: list[str] = []
        self.images_per_call = images_per_call
        self.shortfall = shortfall
        self.previews: list[tuple[str, ProviderRequest, int, int]] = []

    def admission_refusal(self, **_: Any) -> None:
        return None

    async def rewrite_with_checks_refusal(
        self, job_id: str, rewrite: ProviderRequest, check_calls: int, check_bytes: int
    ) -> str | None:
        self.previews.append((job_id, rewrite, check_calls, check_bytes))
        return self.shortfall

    def usd_call(self, request: ProviderRequest) -> Any:
        # Text bytes as the input bound (the real one adds the per-image bound).
        return SimpleNamespace(
            input_tokens_upper=len((request.system_text + request.user_text).encode())
        )

    async def call_id(self, job_id: str, key: str) -> str:
        self.call_id_keys.append(key)
        return f"{job_id}:{key}"

    async def complete(self, request: ProviderRequest, _validate: Any, **kwargs: Any) -> Any:
        self.requests.append(request)
        kwargs["seen"].image_transfers = ({"sent_sha256": "0" * 64},)
        return SimpleNamespace(content="{}", sha256="1" * 64, identity_verified=True)


class _Reference:
    def __init__(self, data: bytes) -> None:
        self.media_type = "image/png"
        self.data = data


CHECK_BYTES = 64  # test-only check bound (verification.max_prompt_bytes in a profile)


def _gemini_client(provider: FakeGeminiProvider) -> Any:
    route = pe.GeminiEnhancerRoute(provider, True, CHECK_BYTES)
    return pe.GeminiEnhancementClient(
        route, job_id="job-1", original_prompt_sha256="2" * 64, role_cap=2
    )


def test_gemini_rewrite_carries_closed_labelled_images_and_the_bound():
    provider = FakeGeminiProvider()
    client = _gemini_client(provider)
    asyncio.run(
        client.request_inline_completion(
            system_text="s",
            user_text="u",
            images=(_Reference(b"one"), _Reference(b"two")),
            owner_run_id="run-1",
            stage=pe.REWRITE_STAGE,
            response_schema={},
            max_output_tokens=1024,
        )
    )
    (sent,) = provider.requests
    assert [image.label for image in sent.images] == ["REFERENCE:1", "REFERENCE:2"]
    assert [image.data for image in sent.images] == [b"one", b"two"]
    assert sent.max_output_tokens == 1024
    assert client.image_transfers == [{"sent_sha256": "0" * 64}]


def test_gemini_ledger_call_with_images_is_refused_before_sending():
    provider = FakeGeminiProvider()
    client = _gemini_client(provider)
    with pytest.raises(pe.GeminiEnhancementRefusedError, match="images_unsupported"):
        asyncio.run(
            client.request_inline_completion(
                system_text="s",
                user_text="u",
                images=(_Reference(b"one"),),
                owner_run_id="run-1",
                stage="enhancement_ledger",
                response_schema={},
            )
        )
    assert provider.requests == []


@pytest.mark.parametrize(
    ("capacity", "count", "code"),
    [(0, 1, "provider_images_unsupported"), (2, 3, "images_over_provider_cap")],
)
def test_gemini_rewrite_images_beyond_the_profile_are_refused_unsent(
    capacity: int, count: int, code: str
) -> None:
    # Scenarios 11/12: never truncated, never a text-only retry, no call id reserved.
    provider = FakeGeminiProvider(images_per_call=capacity)
    client = _gemini_client(provider)
    with pytest.raises(pe.GeminiEnhancementRefusedError) as raised:
        asyncio.run(
            client.request_inline_completion(
                system_text="s",
                user_text="u",
                images=tuple(_Reference(bytes([index])) for index in range(count)),
                owner_run_id="run-1",
                stage=pe.REWRITE_STAGE,
                response_schema={},
                max_output_tokens=1024,
            )
        )
    assert raised.value.code == code
    assert provider.requests == [] and provider.call_id_keys == [] and client.call_ids == []


def _inline(client: Any, stage: str, *, images: tuple[Any, ...] = (), text: str = "u") -> Any:
    return asyncio.run(
        client.request_inline_completion(
            system_text="s",
            user_text=text,
            images=images,
            owner_run_id="run-1",
            stage=stage,
            response_schema={},
            max_output_tokens=1024 if stage == pe.REWRITE_STAGE else None,
        )
    )


def test_gemini_rewrite_is_refused_unsent_when_it_and_its_check_do_not_fit():
    # (d) rules 672/673: the rewrite with its images and the ledger check are previewed together.
    provider = FakeGeminiProvider(shortfall="usd_short")
    client = _gemini_client(provider)
    with pytest.raises(pe.GeminiEnhancementRefusedError) as raised:
        _inline(client, pe.REWRITE_STAGE, images=(_Reference(b"one"), _Reference(b"two")))
    assert raised.value.code == "rewrite_check_capacity_short:usd_short"
    assert provider.requests == [] and client.call_ids == []
    ((job_id, previewed, checks, check_bytes),) = provider.previews
    assert job_id == "job-1" and checks == pe.ENHANCER_LEDGER_CALLS and check_bytes == CHECK_BYTES
    assert [image.label for image in previewed.images] == ["REFERENCE:1", "REFERENCE:2"]
    assert previewed.max_output_tokens == 1024


def test_gemini_ledger_check_longer_than_its_projection_is_refused_unsent():
    provider = FakeGeminiProvider()
    client = _gemini_client(provider)
    _inline(client, "enhancement_ledger", text="u" * (CHECK_BYTES - 1))  # s + u = the bound
    with pytest.raises(pe.GeminiEnhancementRefusedError, match="ledger_check_over_projection"):
        _inline(client, "enhancement_ledger", text="u" * CHECK_BYTES)
    assert len(provider.requests) == 1 and provider.previews == []


class _PreviewLedger:
    """Test double of the Gemini window ledger's read-only ``batch_capacity``."""

    def __init__(self, refusal: str | None) -> None:
        self.refusal = refusal
        self.seen: list[tuple[Any, ...]] = []

    def batch_capacity(self, stage: str, calls: Any, *, job: Any = None) -> Any:
        self.seen.append((stage, tuple(calls), job))
        return SimpleNamespace(refusal=self.refusal)


@pytest.mark.parametrize("refusal", [None, "window_short"])
def test_provider_prices_the_rewrite_with_its_images_and_the_check_as_text(refusal):
    settings = SimpleNamespace(
        model="gemini-test-model",
        max_output_tokens=4096,
        thinking_tokens_upper=0,
        images=SimpleNamespace(max_images_per_call=4, image_tokens_upper=1000),
    )
    provider = object.__new__(gvp.GeminiVlmProvider)
    ledger = _PreviewLedger(refusal)
    rewrite_call = gvp.GeminiUsdCall("gemini-test-model", 2000 + 10, 1024, 0)
    provider.__dict__.update(_settings=settings, _ledger=ledger, _stage="prompt_enhancement")
    provider.__dict__["usd_call"] = lambda request: rewrite_call

    async def preview() -> str | None:
        token = gvp._JOB_BINDING.set(("generate", "2" * 64))
        try:
            return await provider.rewrite_with_checks_refusal("job-1", object(), 1, 300)
        finally:
            gvp._JOB_BINDING.reset(token)

    assert asyncio.run(preview()) == refusal
    ((stage, calls, job),) = ledger.seen
    assert stage == "prompt_enhancement" and job == ("job-1", "generate", "2" * 64)
    assert calls[0] is rewrite_call
    assert calls[1:] == (gvp.GeminiUsdCall("gemini-test-model", 300, 4096, 0),)


def test_provider_preview_without_an_admitted_job_is_refused():
    provider = object.__new__(gvp.GeminiVlmProvider)
    refusal = asyncio.run(provider.rewrite_with_checks_refusal("job-1", object(), 1, 300))
    assert refusal == gvp.JOB_NOT_ADMITTED
