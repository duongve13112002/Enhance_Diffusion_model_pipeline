"""The evaluation adapter is explicit configuration; labelled CPU doubles only."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from scripts.r3_a0 import kb_embedding_compare as comparison


@pytest.mark.parametrize("missing", ["--backend-family", "--backend-factory", "--encoder-api"])
def test_adapter_choices_are_required(missing: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(_args):
        return 0

    monkeypatch.setattr(comparison, "run", run)
    args = [
        "--project-root",
        ".",
        "--profile",
        "unused",
        "--data-root",
        ".",
        "--out",
        "unused",
        "--keyword-map",
        "unused",
        "--backend",
        "qwen3",
        "--backend-family",
        "fixture_family",
        "--backend-factory",
        "image_correction.fixture:Factory",
        "--encoder-api",
        "encode",
        "--ks",
        "1",
    ]
    index = args.index(missing)
    del args[index : index + 2]
    with pytest.raises(SystemExit) as error:
        comparison.main(args)
    assert error.value.code == 2


def test_nondefault_adapter_inputs_reach_the_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(args):
        assert args.backend == "fixture_backend"
        assert args.backend_family == "fixture_family"
        assert args.backend_factory == "image_correction.fixture:Chosen"
        assert args.encoder_api == "encode_role"
        return 0

    monkeypatch.setattr(comparison, "run", run)
    assert (
        comparison.main(
            [
                "--project-root",
                ".",
                "--profile",
                "unused",
                "--data-root",
                ".",
                "--out",
                "unused",
                "--keyword-map",
                "unused",
                "--backend",
                "fixture_backend",
                "--backend-family",
                "fixture_family",
                "--backend-factory",
                "image_correction.fixture:Chosen",
                "--encoder-api",
                "encode_role",
                "--ks",
                "1",
            ]
        )
        == 0
    )


@pytest.mark.parametrize(
    "value",
    ["", "bad", "os:system", "image_correction.:Factory", "image_correction.fixture:not a class"],
)
def test_invalid_factory_identity_refuses_without_import(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args):
        raise AssertionError("invalid identity must not import a module")

    monkeypatch.setattr(comparison.importlib, "import_module", forbidden)
    with pytest.raises(ValueError):
        comparison.backend_factory(value)


def test_configured_factory_is_loaded_without_a_family_map(monkeypatch: pytest.MonkeyPatch) -> None:
    class Factory:
        async def __call__(self, _settings, *, device_id):
            return device_id

    def module(name):
        assert name == "image_correction.synthetic_adapter"
        return SimpleNamespace(Chosen=Factory)

    monkeypatch.setattr(comparison.importlib, "import_module", module)
    factory = comparison.backend_factory("image_correction.synthetic_adapter:Chosen")
    assert asyncio.run(factory(object(), device_id="cpu")) == "cpu"


@pytest.mark.parametrize("api", ["encode", "encode_role"])
def test_configured_encoder_contract_is_effective(api: str) -> None:
    class Backend:
        async def encode(self, inputs, *, instruction):
            assert api == "encode" and instruction == "fixture instruction"
            return SimpleNamespace(vectors=[(1.0,)] * len(inputs))

        async def encode_role(self, inputs, *, role):
            assert api == "encode_role" and role == "query"
            return SimpleNamespace(vectors=[(2.0,)] * len(inputs))

    settings = SimpleNamespace(max_batch_inputs=2, instruction="fixture instruction")
    result = asyncio.run(comparison.embed(api, Backend(), settings, ["a", "b", "c"], "query"))
    assert result == ([(1.0,)] * 3 if api == "encode" else [(2.0,)] * 3)


def test_an_unknown_encoder_contract_is_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(
            comparison.embed(
                "unknown", object(), SimpleNamespace(max_batch_inputs=1), ["fixture"], "query"
            )
        )


@pytest.mark.parametrize("api", ["encode", "encode_role"])
def test_profile_scheduler_uses_all_devices_and_closes_every_loaded_double(tmp_path, api):
    from image_correction.managed_embeddings import ManagedEmbeddingBackendResult
    from tests.unit.test_managed_embeddings import settings as managed_settings

    settings = managed_settings(
        tmp_path, gpus=(0, 1), idle_timeout_seconds=0, max_batch_inputs=1, batch_window_seconds=0.0
    )
    loaded, closed, roles = [], [], []

    async def exercise():
        gate = asyncio.Event()

        class Backend:
            def __init__(self, device):
                self.device = device

            async def encode(self, texts, *, instruction):
                assert api == "encode" and instruction is None
                return await self.output(texts, "document")

            async def encode_role(self, texts, *, role):
                assert api == "encode_role"
                return await self.output(texts, role)

            async def output(self, texts, role):
                roles.append(role)
                if len(set(loaded)) == len(settings.device_ids):
                    gate.set()
                await asyncio.wait_for(gate.wait(), timeout=settings.request_timeout_seconds)
                return ManagedEmbeddingBackendResult(
                    vectors=tuple((float(text), 1.0, 0.0) for text in texts),
                    token_counts=tuple(1 for _ in texts),
                )

            async def aclose(self):
                closed.append(self.device)

        async def factory(_settings, *, device_id):
            loaded.append(device_id)
            return Backend(device_id)

        return await comparison.embed_managed(
            api, factory, settings, ["1", "2", "3", "4"], "document"
        )

    vectors, reading = asyncio.run(exercise())
    assert [vector[0] for vector in vectors] == [1.0, 2.0, 3.0, 4.0]
    assert set(loaded) == set(settings.device_ids) == set(closed)
    assert sorted(loaded) == sorted(closed)
    assert set(roles) == {"document"} and reading["loads_total"] == len(loaded)


def test_blank_family_refuses_before_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    async def forbidden(_args):
        raise AssertionError("blank family must not dispatch")

    monkeypatch.setattr(comparison, "run", forbidden)
    with pytest.raises(SystemExit) as error:
        comparison.main(
            [
                "--project-root",
                ".",
                "--profile",
                "unused",
                "--data-root",
                ".",
                "--out",
                "unused",
                "--keyword-map",
                "unused",
                "--backend",
                "qwen3",
                "--backend-family",
                " ",
                "--backend-factory",
                "image_correction.fixture:Chosen",
                "--encoder-api",
                "encode",
                "--ks",
                "1",
            ]
        )
    assert error.value.code == 2
