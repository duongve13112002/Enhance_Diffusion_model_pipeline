"""CPU-only tests for the diacritics restorer (lever (c)) and the structural check (a1).

Labelled doubles only: a word tokenizer and a scripted seq2seq model stand in for the
pinned snapshot. No weights are loaded; the live GPU run is the evaluation (step 24).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
import torch
import yaml
from hypothesis import given
from hypothesis import strategies as st

import image_correction.diacritics_restoration as restoration
import image_correction.diacritics_restorer_backend as backend_module
from image_correction.concept_mentions import normalize_query, word_windows
from image_correction.diacritics_restoration import (
    RestorerArtifactError,
    RestorerSettings,
    load_restorer_profile,
    restoration_eligible,
    restoration_integrity,
    validate_restorer_manifest,
    verify_restorer_snapshot,
)
from image_correction.diacritics_restorer_backend import (
    RestorerBackendError,
    RestorerLibraries,
    TransformersRestorerBackendFactory,
    classify_restoration,
)
from image_correction.model_artifacts import (
    ArtifactManifestError,
    load_artifact_manifest,
    relocate_artifact_manifest,
)
from image_correction.negation_checks import structural_check
from image_correction.paths import ProjectPaths
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from tests.support.pool_member_profiles import set_vram_budget, to_cpu
from tests.support.precision import configured_cudnn, precision_backends

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path("configs/services/diacritics-restorer.example.yaml")
GIB = 1 << 30


def _profile_data() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))
    return dict(data["diacritics_restorer"])


def cpu_settings(**changes: Any) -> RestorerSettings:
    block = _profile_data()
    to_cpu(block, ram_budget_bytes=changes.pop("ram_budget_bytes", None))
    identity = changes.pop("identity", {})
    block["identity"] = {**block["identity"], **identity}
    block.update(changes)
    return RestorerSettings.model_validate(block)


def gpu_settings(**changes: Any) -> RestorerSettings:
    block = _profile_data()
    budget = changes.pop("vram_budget_bytes", None)
    if budget is not None:
        set_vram_budget(block, budget)
    block.update(changes)
    return RestorerSettings.model_validate(block)


# Rules 1 and 3 of diacritics_restoration.


@pytest.mark.parametrize(
    ("text", "eligible"),
    [
        ("khong co non la", True),
        ("a cat on a sofa", True),
        ("Chùa Một Cột", False),
        ("di cho đem", False),  # đ is a Vietnamese-only letter
        ("猫と犬", False),  # no ASCII letter to restore
        ("12 3", False),
        ("kh​ong co", True),  # invisible characters are removed first
    ],
)
def test_only_an_unaccented_latin_prompt_is_eligible(text: str, eligible: bool) -> None:
    assert restoration_eligible(text) is eligible


@pytest.mark.parametrize(
    ("original", "restored", "kept"),
    [
        ("khong co non la", "không có nón lá", True),
        ("bo ao dai", "bộ áo dài", True),
        ("Di cho", "Đi chợ", True),  # d -> đ and case are fold-equal
        ("khong co non la", "không có nán lá", False),  # a base letter changed
        ("khong co non la", "không, có nón lá", False),  # a delimiter was added
        ("khong co non la", "không\ncó nón lá", False),  # a newline ends a clause
        ("khong co non la", "không có nón", False),  # a word was dropped
        ("khong co non la", "không có  nón lá", False),  # spacing changed
        ("pho bo", "phở bò bún", False),  # a word was added
    ],
)
def test_integrity_keeps_only_mark_additions(original: str, restored: str, kept: bool) -> None:
    assert restoration_integrity(original, restored) is kept


_MARKS = ("̀", "́", "̃", "̉", "̣", "̂", "̆", "̛")
_WORD = st.text(alphabet="abcdeghiklmnopqrstuvxy", min_size=1, max_size=6)


@given(st.lists(_WORD, min_size=1, max_size=6), st.data())
def test_property_marks_pass_integrity_and_a_changed_letter_never_does(
    words: list[str], data: st.DataObject
) -> None:
    original = " ".join(words)
    marked = []
    for character in original:
        marked.append(character)
        if character.isalpha() and data.draw(st.booleans()):
            marked.append(data.draw(st.sampled_from(_MARKS)))
    restored = unicodedata.normalize("NFC", "".join(marked))
    # A mark with no precomposed letter lengthens the NFC text: refused, so an offset of
    # the original is always the same character of the restored text (pre-mortem U7).
    assert restoration_integrity(original, restored) is (len(restored) == len(original))
    letters = [i for i, character in enumerate(original) if character.isalpha()]
    position = data.draw(st.sampled_from(letters))
    replacement = data.draw(st.sampled_from([c for c in "fjwz" if c != original[position]]))
    changed = original[:position] + replacement + original[position + 1 :]
    assert not restoration_integrity(original, changed)


def test_classification_follows_rules_3_and_4() -> None:
    def status(decoded: str, finished: bool = True) -> str:
        return classify_restoration(
            "khong co non la", decoded, finished=finished, input_tokens=6, output_tokens=5
        ).status

    assert status("không có nón lá", finished=False) == "incomplete"
    assert status("không có nán lá") == "integrity_failed"
    assert status("khong co non la") == "unchanged"
    outcome = classify_restoration(
        "khong co non la", "không có nón lá", finished=True, input_tokens=6, output_tokens=5
    )
    assert outcome.status == "restored" and outcome.text == "không có nón lá"


# Profile validation (every key required; invalid values refused; overrides honoured).


def test_the_committed_profile_is_the_pinned_gpu_restorer() -> None:
    settings = load_restorer_profile(ROOT, EXAMPLE)
    identity = settings.identity
    assert (identity.model, identity.revision) == (
        restoration.RESTORER_MODEL,
        restoration.RESTORER_REVISION,
    )
    assert settings.manifest_sha256 == restoration.RESTORER_MANIFEST_SHA256
    assert (identity.dtype, identity.num_beams, identity.max_input_tokens) == ("float32", 1, 256)
    assert settings.device_ids == ("cuda:0",) and settings.gpu_sharing is not None
    assert settings.allow_download is False


@pytest.mark.parametrize("key", sorted(_profile_data()))
def test_a_missing_profile_key_is_refused(key: str) -> None:
    block = _profile_data()
    del block[key]
    with pytest.raises(ValueError, match=key):
        RestorerSettings.model_validate(block)


@pytest.mark.parametrize("key", sorted(_profile_data()["identity"]))
def test_a_missing_identity_key_is_refused(key: str) -> None:
    block = _profile_data()
    block["identity"] = {k: v for k, v in block["identity"].items() if k != key}
    with pytest.raises(ValueError, match=key):
        RestorerSettings.model_validate(block)


@pytest.mark.parametrize(
    "changes",
    [
        {"identity": {"dtype": "int8"}},
        {"identity": {"max_input_tokens": 0}},
        {"identity": {"max_new_tokens": 0}},
        {"identity": {"num_beams": 0}},
        {"identity": {"num_beams": 1.0}},
        {"identity": {"allow_tf32": "false"}},
        {"identity": {"family": "t5"}},
        {"identity": {"revision": "main"}},
        {"allow_download": True},
        {"manifest_sha256": "abc"},
        {"snapshot_path": "../models/x"},
        {"cache_path": "./models/cache"},
        {"temp_path": "/tmp/restorer"},
        {"gpu_lease": None},  # a GPU restorer needs the host lease
        {"request_timeout_seconds": float("nan")},
        {"load_timeout_seconds": 0.0},
        {"max_batch_prompts": 0},
        {"max_prompt_characters": None},
        {"attention_implementation": "flash_attention_2"},
        {"surprise": 1},
    ],
)
def test_an_invalid_profile_value_is_refused(changes: dict[str, Any]) -> None:
    block = _profile_data()
    identity = changes.pop("identity", None)
    if identity is not None:
        block["identity"] = {**block["identity"], **identity}
    block.update(changes)
    with pytest.raises(ValueError):
        RestorerSettings.model_validate(block)


def test_a_restorer_that_downloads_is_refused() -> None:
    # The restorer pins one verified snapshot acquired once; RestorerSettings.consistent refuses
    # allow_download on any device (a key that can only be false is a gate, not a choice).
    block = _profile_data()
    block["allow_download"] = True
    with pytest.raises(ValueError, match="verified, not downloaded"):
        RestorerSettings.model_validate(block)
    to_cpu(block)
    with pytest.raises(ValueError, match="verified, not downloaded"):
        RestorerSettings.model_validate(block)


def test_a_cpu_restorer_takes_no_lease_or_vram_and_overrides_are_kept() -> None:
    settings = cpu_settings(identity={"dtype": "bfloat16", "num_beams": 2}, max_batch_prompts=2)
    assert settings.identity.dtype == "bfloat16" and settings.identity.num_beams == 2
    assert settings.device_ids == ("cpu",) and settings.gpu_sharing is None
    with pytest.raises(ValueError, match="cannot configure a gpu_lease"):
        cpu_settings(gpu_lease=_profile_data()["gpu_lease"])


def test_a_profile_outside_configs_or_with_a_second_block_is_refused(project_tmp: Path) -> None:
    outside = project_tmp / "restorer.yaml"
    outside.write_text(yaml.safe_dump({"diacritics_restorer": _profile_data()}), "utf-8")
    with pytest.raises(ValueError, match="under configs"):
        load_restorer_profile(project_tmp, outside)
    inside = project_tmp / "configs" / "r.yaml"
    inside.parent.mkdir(parents=True)
    inside.write_text(yaml.safe_dump({"diacritics_restorer": _profile_data(), "x": 1}), "utf-8")
    with pytest.raises(ValueError, match="exactly one"):
        load_restorer_profile(project_tmp, inside)


# Artifact verification (pinned manifest, safetensors only, no unlisted file).


def test_the_committed_manifest_is_the_pinned_safetensors_snapshot() -> None:
    manifest = load_artifact_manifest(ProjectPaths(ROOT), restoration.RESTORER_MANIFEST_PATH)
    validate_restorer_manifest(manifest)
    names = {item.filename for item in manifest.files}
    assert "model.safetensors" in names and "training_args.bin" not in names


def _write_manifest(root: Path, files: dict[str, bytes], roles: dict[str, str]) -> str:
    entries = [
        {
            "role": roles[name],
            "filename": name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
        }
        for name, data in sorted(files.items())
    ]
    manifest = {
        "schema_version": 1,
        "source": "hugging_face",
        "repository": restoration.RESTORER_MODEL,
        "revision": restoration.RESTORER_REVISION,
        "destination": "models/restorers/tiny",
        "platform": None,
        "files": entries,
        "archives": [],
    }
    relative = "configs/artifacts/tiny-restorer.json"
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    (root / relative).write_text(json.dumps(manifest), encoding="utf-8")
    return relative


def test_a_pickle_in_the_manifest_or_the_snapshot_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import model_artifacts

    files = {"model.safetensors": b"weights", "config.json": b"{}"}
    roles = {"model.safetensors": "model", "config.json": "model_config", "x.bin": "model"}
    relative = _write_manifest(project_tmp, files, roles)
    paths = ProjectPaths(project_tmp)
    manifest = load_artifact_manifest(paths, relative)
    # A tiny stand-in for the pinned set (labelled double of the artifact constants).
    monkeypatch.setattr(restoration, "RESTORER_MANIFEST_PATH", relative)
    monkeypatch.setattr(restoration, "RESTORER_MANIFEST_SHA256", manifest.sha256)
    monkeypatch.setattr(
        restoration, "_RESTORER_FILES", {(item.role, item.filename) for item in manifest.files}
    )
    monkeypatch.setattr(restoration, "RESTORER_SNAPSHOT_BYTES", sum(map(len, files.values())))
    snapshot = project_tmp / "models" / "restorers" / "tiny"
    snapshot.mkdir(parents=True)
    for name, data in files.items():
        (snapshot / name).write_bytes(data)
    relocated = relocate_artifact_manifest(paths, manifest, snapshot)
    (snapshot / model_artifacts._MANIFEST_FILENAME).write_text(
        json.dumps(relocated.as_dict()), encoding="utf-8"
    )
    settings = cpu_settings(
        manifest_sha256=manifest.sha256, snapshot_path="./models/restorers/tiny"
    )
    assert verify_restorer_snapshot(project_tmp, settings) == snapshot
    # A pickle dropped beside the weights is an unlisted file: refused.
    (snapshot / "training_args.bin").write_bytes(b"\x80\x04pickle")
    with pytest.raises(RestorerArtifactError):
        verify_restorer_snapshot(project_tmp, settings)
    # A manifest that lists a pickle is refused before any file is read.
    pickled = load_artifact_manifest(
        paths, _write_manifest(project_tmp, {**files, "x.bin": b"p"}, roles)
    )
    with pytest.raises(ArtifactManifestError, match="pickle"):
        validate_restorer_manifest(pickled)


@pytest.mark.parametrize(
    "changes",
    [
        {"manifest_sha256": "a" * 64},
        {"identity": {"revision": "0" * 40}},
        {"identity": {"model": "nrl-ai/vn-diacritic-small"}},
    ],
)
def test_a_profile_off_the_pinned_identity_is_refused(project_tmp: Path, changes: Any) -> None:
    with pytest.raises(RestorerArtifactError):
        verify_restorer_snapshot(project_tmp, cpu_settings(**changes), manifest_root=ROOT)


def test_a_missing_snapshot_is_refused(project_tmp: Path) -> None:
    with pytest.raises(RestorerArtifactError):
        verify_restorer_snapshot(project_tmp, cpu_settings(), manifest_root=ROOT)


# Backend with labelled doubles.


class _Tokenizer:
    """One token per word: ids index ``vocab``; eos 1, pad 0, unk 2."""

    eos_token_id, pad_token_id, unk_token_id = 1, 0, 2

    def __init__(self) -> None:
        self.vocab = ["<pad>", "</s>", "<unk>"]

    def _id(self, word: str) -> int:
        if word not in self.vocab:
            self.vocab.append(word)
        return self.vocab.index(word)

    def __call__(self, text: str, *, truncation: bool) -> dict[str, list[int]]:
        assert truncation is False
        return {"input_ids": [self._id(word) for word in text.split()] + [1]}

    def pad(self, batch: dict[str, list[list[int]]], **kwargs: Any) -> dict[str, torch.Tensor]:
        assert kwargs == {"padding": True, "return_tensors": "pt"}
        rows = batch["input_ids"]
        width = max(len(row) for row in rows)
        ids = [row + [0] * (width - len(row)) for row in rows]
        mask = [[1] * len(row) + [0] * (width - len(row)) for row in rows]
        return {"input_ids": torch.tensor(ids), "attention_mask": torch.tensor(mask)}

    def decode(self, ids: list[int], *, skip_special_tokens: bool) -> str:
        assert skip_special_tokens is True
        return " ".join(self.vocab[i] for i in ids if i > 2)


class _Model:
    """Generates the scripted output per input text; ``unfinished`` drops the end token."""

    script: ClassVar[dict[str, str]] = {}
    unfinished: ClassVar[set[str]] = set()

    def __init__(self, tokenizer: _Tokenizer) -> None:
        self.tokenizer = tokenizer
        self.calls: list[dict[str, Any]] = []
        self.config = SimpleNamespace(
            architectures=["T5ForConditionalGeneration"], eos_token_id=1, pad_token_id=0
        )

    def eval(self) -> _Model:
        return self

    def generate(self, **kwargs: Any) -> torch.Tensor:
        self.calls.append(kwargs)
        rows = []
        for row in kwargs["input_ids"].tolist():
            source = " ".join(self.tokenizer.vocab[i] for i in row if i > 2)
            target = self.script.get(source, source)
            ids = [0] + [self.tokenizer._id(word) for word in target.split()]
            rows.append(ids if source in self.unfinished else [*ids, 1])
        width = max(len(row) for row in rows)
        return torch.tensor([row + [0] * (width - len(row)) for row in rows])


class _Loader:
    kwargs: ClassVar[dict[str, object]] = {}
    model: ClassVar[_Model | None] = None
    tokenizer: ClassVar[_Tokenizer] = _Tokenizer()
    architecture: ClassVar[str] = "T5ForConditionalGeneration"

    @classmethod
    def from_pretrained(cls, _path: str, **kwargs: object) -> object:
        cls.kwargs = kwargs
        cls.model = _Model(cls.tokenizer)
        cls.model.config.architectures = [cls.architecture]
        return cls.model

    @classmethod
    def fast_tokenizer(cls, **kwargs: object) -> object:
        cls.tokenizer_kwargs = kwargs
        return cls.tokenizer


def _libraries(transformers_version: str = "5.17.0") -> RestorerLibraries:
    return RestorerLibraries(
        torch=torch,
        auto_model=_Loader,  # type: ignore[arg-type]
        fast_tokenizer=_Loader.fast_tokenizer,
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


def _factory(root: Path, **changes: Any) -> TransformersRestorerBackendFactory:
    values: dict[str, Any] = {
        "artifact_verifier": lambda _root, _settings: root / "models/r",
        "library_loader": _libraries,
        "resource_probe": lambda _timeout, _gpus: _inventory(),
        "cuda_environment_validator": lambda: None,
        "host_memory_releaser": lambda: None,
    }
    values.update(changes)
    return TransformersRestorerBackendFactory(root, **values)


@pytest.fixture(autouse=True)
def reset_doubles() -> Any:
    _Loader.tokenizer = _Tokenizer()
    _Loader.architecture = "T5ForConditionalGeneration"
    _Model.script = {
        "khong co non la": "không có nón lá",
        "pho bo": "phở bò",
        "bo ao": "bộ ạo xanh",  # adds a word: integrity fails
        "a cat": "a cát",
    }
    _Model.unfinished = set()
    with configured_cudnn(torch, False):
        yield


async def test_restore_applies_every_rule_per_prompt(project_tmp: Path) -> None:
    _Model.unfinished = {"pho bo"}
    backend = await _factory(project_tmp)(cpu_settings(), device_id="cpu")
    try:
        outcomes = await backend.restore(
            ["khong co non la", "Chùa Một Cột", "pho bo", "bo ao", "x y", "a cat"]
        )
        statuses = [outcome.status for outcome in outcomes]
        assert statuses == [
            "restored",
            "not_eligible",
            "incomplete",
            "integrity_failed",
            "unchanged",
            "restored",
        ]
        assert outcomes[0].text == "không có nón lá" and outcomes[0].input_tokens == 5
        assert all(outcome.text is None for outcome in outcomes[1:5])
        model = _Loader.model
        assert model is not None and len(model.calls) == 1
        call = model.calls[0]
        # Greedy, bounded, never sampled; the ineligible prompt never reached the model.
        assert call["do_sample"] is False and call["num_beams"] == 1
        assert call["max_new_tokens"] == 256 and call["input_ids"].shape[0] == 5
    finally:
        await backend.aclose()


async def test_generation_and_attention_overrides_reach_the_model(project_tmp: Path) -> None:
    settings = cpu_settings(
        identity={"max_new_tokens": 32, "num_beams": 2}, attention_implementation="eager"
    )
    backend = await _factory(project_tmp)(settings, device_id="cpu")
    try:
        (outcome,) = await backend.restore(["khong co non la"])
        assert outcome.status == "restored"
        model = _Loader.model
        assert model is not None and _Loader.kwargs["attn_implementation"] == "eager"
        assert (model.calls[0]["max_new_tokens"], model.calls[0]["num_beams"]) == (32, 2)
    finally:
        await backend.aclose()


async def test_an_over_limit_prompt_is_refused_never_truncated(project_tmp: Path) -> None:
    settings = cpu_settings(identity={"max_input_tokens": 4}, max_prompt_characters=40)
    backend = await _factory(project_tmp)(settings, device_id="cpu")
    try:
        long_prompt, very_long = "a b c d e", "a " * 30
        outcomes = await backend.restore(["khong co non la", long_prompt, very_long])
        assert [o.status for o in outcomes] == ["over_limit", "over_limit", "over_limit"]
        assert outcomes[0].input_tokens == 5 and outcomes[2].input_tokens is None
        model = _Loader.model
        assert model is not None and model.calls == []
    finally:
        await backend.aclose()


async def test_a_request_outside_its_bounds_or_after_close_is_refused(project_tmp: Path) -> None:
    backend = await _factory(project_tmp)(cpu_settings(max_batch_prompts=2), device_id="cpu")
    for prompts in ([], ["a", "b", "c"], [None]):
        with pytest.raises(RestorerBackendError) as caught:
            await backend.restore(prompts)  # type: ignore[arg-type]
        assert caught.value.code == "restorer_request_invalid"
    await backend.aclose()
    with pytest.raises(RestorerBackendError) as closed:
        await backend.restore(["a"])
    assert closed.value.code == "restorer_backend_closed"


async def test_the_load_is_local_safetensors_only(project_tmp: Path) -> None:
    backend = await _factory(project_tmp)(cpu_settings(), device_id="cpu")
    await backend.aclose()
    kwargs = _Loader.kwargs
    assert kwargs["use_safetensors"] is True and kwargs["local_files_only"] is True
    assert kwargs["trust_remote_code"] is False and kwargs["dtype"] is torch.float32
    assert kwargs["attn_implementation"] == "sdpa" and kwargs["device_map"] == "cpu"
    assert _Loader.tokenizer_kwargs["tokenizer_file"] == str(
        project_tmp / "models/r/tokenizer.json"
    )


def _raise_artifact_error(_root: Path, _settings: RestorerSettings) -> Path:
    raise RestorerArtifactError()


@pytest.mark.parametrize(
    ("settings", "device", "factory_changes", "code"),
    [
        (cpu_settings(ram_budget_bytes=100_000_000), "cpu", {}, "restorer_ram_unavailable"),
        (gpu_settings(), "cuda:0", {}, "restorer_vram_unavailable"),
        (
            gpu_settings(vram_budget_bytes=500_000_000),
            "cuda:0",
            {"resource_probe": lambda _t, _g: _inventory(with_cuda=True)},
            "restorer_vram_unavailable",
        ),
        (cpu_settings(), "cuda:0", {}, "restorer_device_invalid"),
        (
            cpu_settings(),
            "cpu",
            {"artifact_verifier": _raise_artifact_error},
            "restorer_backend_unavailable",
        ),
        (
            cpu_settings(),
            "cpu",
            {"library_loader": lambda: _libraries("4.57.6")},
            "restorer_runtime_incompatible",
        ),
    ],
)
async def test_unsafe_or_mismatched_loads_are_refused(
    project_tmp: Path,
    settings: RestorerSettings,
    device: str,
    factory_changes: dict[str, Any],
    code: str,
) -> None:
    with pytest.raises(RestorerBackendError) as caught:
        await _factory(project_tmp, **factory_changes)(settings, device_id=device)
    assert caught.value.code == code


@pytest.mark.parametrize("reserve", [GIB, 3 * GIB], ids=["committed", "override"])
def test_the_vram_admission_needs_the_budget_plus_the_profile_reserve_free(reserve: int) -> None:
    # decision 366(3): a new worker needs budget + reserve free; both are profile values.
    block = _profile_data()
    set_vram_budget(block, 2 * GIB)
    block["resources"]["gpu_reserve_bytes"] = reserve
    settings = RestorerSettings.model_validate(block)
    selection = backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0)

    def inventory(free: int) -> ResourceInventory:
        device = DeviceMemory(device_id=0, total_bytes=64 * GIB, available_bytes=free)
        return ResourceInventory(
            host=HostMemory(total_bytes=32 * GIB, available_bytes=16 * GIB), devices=(device,)
        )

    backend_module._admit_resources(settings, selection, inventory(2 * GIB + reserve))
    with pytest.raises(RestorerBackendError) as caught:
        backend_module._admit_resources(settings, selection, inventory(2 * GIB + reserve - 1))
    assert caught.value.code == "restorer_vram_unavailable"


async def test_a_foreign_model_or_tokenizer_fails_the_load_and_releases(project_tmp: Path) -> None:
    released: list[str] = []
    _Loader.architecture = "BartForConditionalGeneration"
    factory = _factory(project_tmp, host_memory_releaser=lambda: released.append("host"))
    with pytest.raises(RestorerBackendError) as caught:
        await factory(cpu_settings(), device_id="cpu")
    assert caught.value.code == "restorer_runtime_incompatible" and released == ["host"]
    _Loader.architecture = "T5ForConditionalGeneration"
    _Loader.tokenizer = _Tokenizer()
    _Loader.tokenizer.eos_token_id = 2  # type: ignore[misc]
    with pytest.raises(RestorerBackendError) as tokens:
        await factory(cpu_settings(), device_id="cpu")
    assert tokens.value.code == "restorer_runtime_incompatible" and released == ["host"] * 2


class _ObservedCuda:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def synchronize(self, _device: int) -> None:
        self._events.append("synchronized")

    def empty_cache(self) -> None:
        self._events.append("cache_cleared")

    def max_memory_reserved(self, _device: int) -> int:
        return 456


class _ObservedCore:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def _cuda_clearCublasWorkspaces(self) -> None:  # noqa: N802
        self._events.append("cublas_cleared")


async def test_close_releases_the_device_then_host_memory() -> None:
    events: list[str] = []
    libraries = RestorerLibraries(
        torch=SimpleNamespace(  # type: ignore[arg-type]
            backends=precision_backends(), cuda=_ObservedCuda(events), _C=_ObservedCore(events)
        ),
        auto_model=_Loader,  # type: ignore[arg-type]
        fast_tokenizer=_Loader.fast_tokenizer,
        transformers_version="5.17.0",
        torch_version="2.14.0+cu130",
    )
    backend = backend_module.RestorerBackend(
        settings=gpu_settings(),
        device=backend_module._DeviceSelection(torch_device="cuda:0", inventory_id=0),
        libraries=libraries,
        model=object(),
        tokenizer=_Tokenizer(),
        host_memory_releaser=lambda: events.append("host_released"),
    )
    assert backend.peak_vram_bytes() == 456
    await backend.aclose()
    assert events == ["synchronized", "cublas_cleared", "cache_cleared", "host_released"]
    assert backend._executor._shutdown


# (a1) structural check: fail-closed; the catalogue tests are in test_negation_checks.py.


def _plan(text: str, *, flagged: bool = True) -> Any:
    return word_windows(
        normalize_query(text),
        max_words=4,
        max_unspaced_characters=4,
        max_windows=200,
        include_whole_prompt=True,
        uncovered_script_negation="exclude",
        negation_scope="phrase_v1",
        unaccented_cue_spans="keep_flagged" if flagged else "exclude",
    )


@pytest.mark.parametrize(
    ("text", "check"),
    [
        ("phở bò Hà Nội", "passed"),
        ("a cat on a sofa", "passed"),
        ("không có phở bò", "failed"),
        ("a cat, không có nón lá", "failed"),
        ("khong co non la", "failed"),  # unaccented negation without restoration
        ("a cat without a hat", "failed"),
        ("ภาพแมว", "failed"),  # an uncovered script cannot be proven negation-free
        ("   ", "failed"),  # nothing to read
    ],
)
def test_structural_check_passes_only_a_prompt_without_any_negation_span(
    text: str, check: str
) -> None:
    for flagged in (True, False):
        assert structural_check(_plan(text, flagged=flagged)) == check


@given(
    st.lists(
        st.sampled_from(["phở", "bò", "nón", "lá", "a", "cat", "hat"]), min_size=1, max_size=4
    ),
    st.sampled_from(["không", "khong", "no", "without", "chưa", "không có", "chẳng"]),
    st.lists(st.sampled_from(["phở", "bò", "nón", "lá", "hat"]), min_size=1, max_size=3),
)
def test_property_a_negated_prompt_never_passes_the_structural_check(
    before: list[str], cue: str, after: list[str]
) -> None:
    text = " ".join([*before, cue, *after])
    assert structural_check(_plan(text)) == "failed"


@pytest.mark.parametrize("field", ["excluded", "ambiguous", "ambiguous_windows", "flags"])
def test_each_structural_signal_fails_the_check_on_its_own(field: str) -> None:
    # The planner sets ambiguous_windows only with ambiguous spans, but the check takes any
    # MentionPlan: every signal must fail it alone (fail-closed, mutant M5 of step 25).
    clean = _plan("phở bò Hà Nội")
    negated = _plan("khong co non la")
    assert negated.ambiguous_windows and negated.excluded
    window = clean.windows[0]
    changes: dict[str, Any] = {
        "excluded": {"excluded": negated.excluded},
        "ambiguous": {"ambiguous": negated.ambiguous},
        "ambiguous_windows": {"ambiguous_windows": negated.ambiguous_windows},
        "flags": {
            "windows": (dataclasses.replace(window, negation_unverifiable=True),),
        },
    }[field]
    assert structural_check(clean) == "passed"
    assert structural_check(dataclasses.replace(clean, **changes)) == "failed"
    ambiguous = dataclasses.replace(window, negation_ambiguous=True)
    assert structural_check(dataclasses.replace(clean, windows=(ambiguous,))) == "failed"
    assert structural_check(dataclasses.replace(clean, refusal="refused")) == "failed"
    with pytest.raises(TypeError):
        structural_check("phở bò")  # type: ignore[arg-type]


def test_the_closed_gap_an_unaccented_negator_in_a_marked_prompt_fails() -> None:
    # Pre-mortem U2 (found by the property above, step 24): rule D2 reads an ASCII "chang"
    # in a marked prompt as a syllable; (a1) now fails a cue the planner lifted. The class
    # tests are in test_negation_checks.py.
    assert structural_check(_plan("phở chang phở")) == "failed"
