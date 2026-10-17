"""CPU-only tests for the Qwen3 reranker backend and its offline artifact check.

Labelled doubles only: a character tokenizer and a logit model stand in for the pinned
snapshot. No weights are loaded; the live fp16 GPU run is the evaluation (step 22).
"""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import torch

import image_correction.qwen_reranker_backend as backend_module
from image_correction.model_artifacts import load_artifact_manifest
from image_correction.paths import ProjectPaths
from image_correction.qwen_reranker_artifacts import (
    QWEN3_RERANKER_MANIFEST_PATH,
    QwenRerankerArtifactError,
    _validate_manifest,
    verify_qwen3_reranker_snapshot,
)
from image_correction.qwen_reranker_backend import (
    QwenRerankerBackendError,
    QwenRerankerLibraries,
    TransformersQwenRerankerBackendFactory,
    format_qwen_reranker_pair,
)
from image_correction.reranker import RerankerServiceSettings, load_reranker_profile
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.support.pool_member_profiles import set_vram_budget, to_cpu
from tests.support.precision import configured_cudnn, precision_backends

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path("configs/services/reranker.example.yaml")
GIB = 1 << 30
YES, NO = 9693, 2152
# The card's judge template (README lines 110-149 at the pinned revision), restated here
# so a source edit of the template fails this test.
CARD_PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on the "
    'Query and the Instruct provided. Note that the answer can only be "yes" or "no".'
    "<|im_end|>\n<|im_start|>user\n"
)
CARD_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def cpu_settings(**changes: Any) -> RerankerServiceSettings:
    service = load_reranker_profile(ROOT, EXAMPLE).service.model_dump(mode="json")
    to_cpu(service, ram_budget_bytes=changes.pop("ram_budget_bytes", None))
    service.update(
        {
            "max_batch_pairs": 2,
            "max_documents_per_request": 4,
            "max_query_characters": 64,
            "max_document_characters": 64,
        }
    )
    identity = changes.pop("identity", {})
    service["identity"].update({"dtype": "float32", "max_length_tokens": 400, **identity})
    service.update(changes)
    return RerankerServiceSettings.model_validate(service)


def gpu_settings(**changes: Any) -> RerankerServiceSettings:
    service = load_reranker_profile(ROOT, EXAMPLE).service.model_dump(mode="json")
    budget = changes.pop("vram_budget_bytes", None)
    if budget is not None:
        set_vram_budget(service, budget)
    service.update(changes)
    return RerankerServiceSettings.model_validate(service)


class _Tokenizer:
    """One token per character (code point + 1, so 0 stays the pad id)."""

    def __init__(self, yes: int = YES, no: int = NO) -> None:
        self._answers = {"yes": yes, "no": no}
        self.pairs: list[list[str]] = []

    all_special_tokens: ClassVar[list[str]] = ["<|endoftext|>", "<|im_end|>"]

    def convert_tokens_to_ids(self, token: str) -> int:
        return self._answers[token]

    def get_added_vocab(self) -> dict[str, int]:
        return {"<|im_start|>": 1, "<|im_end|>": 2, "<think>": 3}

    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]:
        assert add_special_tokens is False
        return [ord(c) + 1 for c in text]

    def __call__(self, pairs: list[str], **kwargs: Any) -> dict[str, list[list[int]]]:
        assert kwargs["padding"] is False and kwargs["return_attention_mask"] is False
        self.pairs.append(list(pairs))
        rows = [[ord(c) + 1 for c in text] for text in pairs]
        if kwargs["truncation"] == "longest_first":
            rows = [row[: kwargs["max_length"]] for row in rows]
        else:
            assert kwargs["truncation"] is False
        return {"input_ids": rows}

    def pad(self, batch: dict[str, list[list[int]]], **kwargs: Any) -> dict[str, torch.Tensor]:
        assert kwargs["padding"] is True and kwargs["return_tensors"] == "pt"
        rows = batch["input_ids"]
        width = max(len(row) for row in rows)
        ids = [[0] * (width - len(row)) + row for row in rows]
        mask = [[0] * (width - len(row)) + [1] * len(row) for row in rows]
        return {"input_ids": torch.tensor(ids), "attention_mask": torch.tensor(mask)}


class _TokenizerLoader:
    kwargs: ClassVar[dict[str, object]] = {}
    tokenizer: ClassVar[_Tokenizer] = _Tokenizer()
    answers: ClassVar[tuple[int, int]] = (YES, NO)

    @classmethod
    def from_pretrained(cls, _path: str, **kwargs: object) -> object:
        cls.kwargs = kwargs
        cls.tokenizer = _Tokenizer(*cls.answers)
        return cls.tokenizer


class _Model:
    """Yes logit +2 when the row holds '!', else -2; the no logit is 0."""

    def __init__(self, value: float | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._value = value

    def eval(self) -> _Model:
        return self

    def __call__(self, **inputs: Any) -> object:
        self.calls.append(inputs)
        ids = inputs["input_ids"]
        logits = torch.zeros((ids.shape[0], 1, YES + 1))
        for row, tokens in enumerate(ids):
            marked = bool((tokens == ord("!") + 1).any())
            logits[row, -1, YES] = (
                self._value if self._value is not None else (2.0 if marked else -2.0)
            )
        return SimpleNamespace(logits=logits)


class _ModelLoader:
    kwargs: ClassVar[dict[str, object]] = {}
    model: ClassVar[_Model] = _Model()
    value: ClassVar[float | None] = None

    @classmethod
    def from_pretrained(cls, _path: str, **kwargs: object) -> object:
        cls.kwargs = kwargs
        cls.model = _Model(cls.value)
        return cls.model


def _libraries(transformers_version: str = "5.17.0") -> QwenRerankerLibraries:
    return QwenRerankerLibraries(
        torch=torch,
        auto_model=_ModelLoader,  # type: ignore[arg-type]
        auto_tokenizer=_TokenizerLoader,  # type: ignore[arg-type]
        transformers_version=transformers_version,
        torch_version="2.14.0+cpu",
    )


def _inventory(*, with_cuda: bool = False) -> ResourceInventory:
    devices = (
        (DeviceMemory(device_id=0, total_bytes=9_000_000_000, available_bytes=8_000_000_000),)
        if with_cuda
        else ()
    )
    return ResourceInventory(
        host=HostMemory(total_bytes=32_000_000_000, available_bytes=16_000_000_000),
        devices=devices,
    )


def _factory(root: Path, **changes: Any) -> TransformersQwenRerankerBackendFactory:
    values: dict[str, Any] = {
        "artifact_verifier": lambda _root, _settings: root / "models/r",
        "library_loader": _libraries,
        "resource_probe": lambda _timeout, _gpus: _inventory(),
        "cuda_environment_validator": lambda: None,
        "host_memory_releaser": lambda: None,
    }
    values.update(changes)
    return TransformersQwenRerankerBackendFactory(root, **values)


@pytest.fixture(autouse=True)
def reset_doubles() -> Any:
    _TokenizerLoader.answers = (YES, NO)
    _ModelLoader.value = None
    with configured_cudnn(torch, False):
        yield


def test_the_pair_and_template_follow_the_model_card() -> None:
    assert backend_module._PREFIX == CARD_PREFIX
    assert backend_module._SUFFIX == CARD_SUFFIX
    assert format_qwen_reranker_pair("I", "Q", "D") == "<Instruct>: I\n<Query>: Q\n<Document>: D"


@pytest.mark.asyncio
async def test_scores_are_the_yes_probability_in_document_order(project_tmp: Path) -> None:
    settings = cpu_settings()
    seen: list[tuple[float, bool]] = []
    factory = _factory(project_tmp, resource_probe=lambda t, g: seen.append((t, g)) or _inventory())
    backend = await factory(settings, device_id="cpu")
    result = await backend.score("phở bò", ["plain", "marked!", "x" * 60])

    assert result.scores == pytest.approx((1 / (1 + math.e**2), 1 / (1 + math.e**-2), 0.1192), 1e-3)
    # Batches follow max_batch_pairs: 2 + 1 documents give two forward passes.
    assert [len(call["input_ids"]) for call in _ModelLoader.model.calls] == [2, 1]
    assert all(call["use_cache"] is False for call in _ModelLoader.model.calls)
    assert all(call["logits_to_keep"] == 1 for call in _ModelLoader.model.calls)
    instruction = settings.identity.instruction
    assert _TokenizerLoader.tokenizer.pairs[0][0] == format_qwen_reranker_pair(
        instruction, "phở bò", "plain"
    )
    prefix, suffix = len(CARD_PREFIX), len(CARD_SUFFIX)
    pair = len(format_qwen_reranker_pair(instruction, "phở bò", "plain"))
    assert result.token_counts[0] == prefix + pair + suffix
    # The 60-character document overflows 400 tokens, is cut to the budget and flagged.
    assert result.truncated == (False, False, True)
    assert result.token_counts[2] == settings.identity.max_length_tokens
    assert seen == [(settings.resource_probe_timeout_seconds, False)]
    assert _TokenizerLoader.kwargs["padding_side"] == "left"
    assert _TokenizerLoader.kwargs["local_files_only"] is True
    assert _ModelLoader.kwargs["attn_implementation"] == settings.attention_implementation
    assert _ModelLoader.kwargs["dtype"] is torch.float32
    assert _ModelLoader.kwargs["trust_remote_code"] is False
    assert _ModelLoader.kwargs["use_safetensors"] is True
    assert _ModelLoader.kwargs["max_memory"] == {"cpu": settings.max_ram_bytes}
    assert backend.peak_vram_bytes() is None

    await backend.aclose()
    await backend.aclose()
    with pytest.raises(QwenRerankerBackendError) as closed:
        await backend.score("q", ["d"])
    assert closed.value.code == "reranker_backend_closed"


@pytest.mark.asyncio
async def test_a_call_may_use_another_instruction_without_a_reload(project_tmp: Path) -> None:
    # Batch 6 part B (d), D7: the entailment pass reuses the loaded model with its own
    # instruction; the identity instruction stays the default of every other call.
    settings = cpu_settings()
    backend = await _factory(project_tmp)(settings, device_id="cpu")
    await backend.score("q", ["d"], instruction="Judge entailment")
    await backend.score("q", ["d"])
    pairs = _TokenizerLoader.tokenizer.pairs
    assert pairs[0][0] == format_qwen_reranker_pair("Judge entailment", "q", "d")
    assert pairs[-1][0] == format_qwen_reranker_pair(settings.identity.instruction, "q", "d")
    for bad in ("", "  ", 3, "i" * 65):
        with pytest.raises(QwenRerankerBackendError) as caught:
            await backend.score("q", ["d"], instruction=bad)  # type: ignore[arg-type]
        assert caught.value.code == "reranker_request_invalid"
    # The tokenizer's special and added tokens, which (d) refuses inside a prompt (D1).
    assert backend.special_tokens() == ("<think>", "<|endoftext|>", "<|im_end|>", "<|im_start|>")
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "documents"),
    [
        ("", ["d"]),
        ("  ", ["d"]),
        ("q" * 65, ["d"]),
        ("q", []),
        ("q", ["d"] * 5),
        ("q", ["d", " "]),
        ("q", ["x" * 65]),
        ("q", ["d", 3]),
    ],
)
async def test_invalid_requests_are_refused(
    project_tmp: Path, query: str, documents: list[Any]
) -> None:
    backend = await _factory(project_tmp)(cpu_settings(), device_id="cpu")
    with pytest.raises(QwenRerankerBackendError) as caught:
        await backend.score(query, documents)
    assert caught.value.code == "reranker_request_invalid"
    assert _ModelLoader.model.calls == []
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "code"),
    [(float("nan"), "reranker_output_invalid"), (float("inf"), "reranker_output_invalid")],
)
async def test_non_finite_scores_are_refused(project_tmp: Path, value: float, code: str) -> None:
    _ModelLoader.value = value
    backend = await _factory(project_tmp)(cpu_settings(), device_id="cpu")
    with pytest.raises(QwenRerankerBackendError) as caught:
        await backend.score("q", ["d"])
    assert caught.value.code == code
    await backend.aclose()


@pytest.mark.asyncio
async def test_a_model_failure_is_a_fixed_inference_error(project_tmp: Path) -> None:
    backend = await _factory(project_tmp)(cpu_settings(), device_id="cpu")

    def fail(**_inputs: Any) -> object:
        raise RuntimeError("secret detail")

    backend._model = fail
    with pytest.raises(QwenRerankerBackendError) as caught:
        await backend.score("q", ["d"])
    assert caught.value.code == "reranker_inference_failed"
    assert "secret" not in str(caught.value)
    await backend.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answers", "settings_changes", "code"),
    [
        ((YES + 1, NO), {}, "reranker_runtime_incompatible"),
        ((YES, NO + 1), {}, "reranker_runtime_incompatible"),
        # The template alone exceeds this bound, so no pair would fit.
        ((YES, NO), {"identity": {"max_length_tokens": 100}}, "reranker_length_invalid"),
    ],
)
async def test_a_mismatched_tokenizer_or_bound_fails_the_load(
    project_tmp: Path,
    answers: tuple[int, int],
    settings_changes: dict[str, Any],
    code: str,
) -> None:
    _TokenizerLoader.answers = answers
    released: list[str] = []
    factory = _factory(project_tmp, host_memory_releaser=lambda: released.append("host"))
    with pytest.raises(QwenRerankerBackendError) as caught:
        await factory(cpu_settings(**settings_changes), device_id="cpu")
    assert caught.value.code == code
    assert released == ["host"]


def _raise_artifact_error(_root: Path, _settings: RerankerServiceSettings) -> Path:
    raise QwenRerankerArtifactError()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("settings", "device", "factory_changes", "code"),
    [
        (
            cpu_settings(identity={"dtype": "float16"}, ram_budget_bytes=1_000_000_000),
            "cpu",
            {},
            "reranker_ram_unavailable",
        ),
        # Float32 doubles the 16-bit weight bytes, so 2 GB no longer covers them.
        (
            cpu_settings(identity={"dtype": "float32"}, ram_budget_bytes=2_000_000_000),
            "cpu",
            {},
            "reranker_ram_unavailable",
        ),
        (gpu_settings(), "cuda:0", {}, "reranker_vram_unavailable"),
        (
            gpu_settings(vram_budget_bytes=1_000_000_000),
            "cuda:0",
            {"resource_probe": lambda _t, _g: _inventory(with_cuda=True)},
            "reranker_vram_unavailable",
        ),
        (cpu_settings(), "cuda:0", {}, "reranker_device_invalid"),
        (
            cpu_settings(),
            "cpu",
            {"artifact_verifier": _raise_artifact_error},
            "reranker_backend_unavailable",
        ),
        (
            cpu_settings(),
            "cpu",
            {"library_loader": lambda: _libraries("4.51.0")},
            "reranker_runtime_incompatible",
        ),
    ],
)
async def test_unsafe_or_mismatched_loads_are_refused(
    project_tmp: Path,
    settings: RerankerServiceSettings,
    device: str,
    factory_changes: dict[str, Any],
    code: str,
) -> None:
    with pytest.raises(QwenRerankerBackendError) as caught:
        await _factory(project_tmp, **factory_changes)(settings, device_id=device)
    assert caught.value.code == code


@pytest.mark.parametrize("reserve", [GIB, 3 * GIB], ids=["committed", "override"])
def test_the_vram_admission_needs_the_budget_plus_the_profile_reserve_free(reserve: int) -> None:
    # decision 366(3): a new worker needs budget + reserve free; both are profile values.
    service = load_reranker_profile(ROOT, EXAMPLE).service.model_dump(mode="json")
    set_vram_budget(service, 3 * GIB)
    service["resources"]["gpu_reserve_bytes"] = reserve
    settings = RerankerServiceSettings.model_validate(service)
    selection = backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0)

    def inventory(free: int) -> ResourceInventory:
        device = DeviceMemory(device_id=0, total_bytes=64 * GIB, available_bytes=free)
        return ResourceInventory(
            host=HostMemory(total_bytes=32 * GIB, available_bytes=16 * GIB), devices=(device,)
        )

    backend_module._admit_resources(settings, selection, inventory(3 * GIB + reserve))
    with pytest.raises(QwenRerankerBackendError) as caught:
        backend_module._admit_resources(settings, selection, inventory(3 * GIB + reserve - 1))
    assert caught.value.code == "reranker_vram_unavailable"


class _ObservedCuda:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def synchronize(self, _device: int) -> None:
        self._events.append("synchronized")

    def empty_cache(self) -> None:
        self._events.append("cache_cleared")

    def max_memory_reserved(self, _device: int) -> int:
        return 123


class _ObservedCore:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def _cuda_clearCublasWorkspaces(self) -> None:  # noqa: N802
        self._events.append("cublas_cleared")


@pytest.mark.asyncio
async def test_close_releases_the_device_then_host_memory(project_tmp: Path) -> None:
    events: list[str] = []
    libraries = QwenRerankerLibraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            backends=precision_backends(), cuda=_ObservedCuda(events), _C=_ObservedCore(events)
        ),
        auto_model=_ModelLoader,  # type: ignore[arg-type]
        auto_tokenizer=_TokenizerLoader,  # type: ignore[arg-type]
        transformers_version="5.17.0",
        torch_version="2.14.0+cu130",
    )
    backend = backend_module.QwenRerankerBackend(
        settings=gpu_settings(),
        device=backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0),
        libraries=libraries,
        model=object(),
        tokenizer=_Tokenizer(),
        host_memory_releaser=lambda: events.append("host_released"),
    )
    assert backend.peak_vram_bytes() == 123
    await backend.aclose()
    assert events == ["synchronized", "cublas_cleared", "cache_cleared", "host_released"]
    assert backend._executor._shutdown


def test_the_committed_manifest_is_the_pinned_snapshot() -> None:
    manifest = load_artifact_manifest(ProjectPaths(ROOT), QWEN3_RERANKER_MANIFEST_PATH)
    _validate_manifest(manifest)


@pytest.mark.parametrize(
    "changes",
    [
        {"allow_download": True, "manifest_sha256": None},
        {"manifest_sha256": "a" * 64},
        {"identity": {"revision": "0" * 40}},
        {"identity": {"model": "Qwen/Qwen3-Reranker-4B"}},
    ],
)
def test_a_profile_off_the_pinned_identity_is_refused(project_tmp: Path, changes: Any) -> None:
    with pytest.raises(QwenRerankerArtifactError):
        verify_qwen3_reranker_snapshot(project_tmp, cpu_settings(**changes), manifest_root=ROOT)


def test_a_missing_snapshot_or_manifest_is_refused(project_tmp: Path) -> None:
    # Weights are absent under this root; the committed manifest comes from the checkout.
    with pytest.raises(QwenRerankerArtifactError):
        verify_qwen3_reranker_snapshot(project_tmp, cpu_settings(), manifest_root=ROOT)
    # No manifest under the root itself.
    with pytest.raises(QwenRerankerArtifactError):
        verify_qwen3_reranker_snapshot(project_tmp, cpu_settings())
