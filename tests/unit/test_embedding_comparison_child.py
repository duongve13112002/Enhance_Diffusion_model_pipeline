"""Real E3 child composition; CUDA, artifacts, credentials and serving are labelled doubles."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import image_correction
import image_correction.embedding_comparison as comparison_module
from image_correction.embedding_comparison import ComparisonConfig

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SOURCE = Path(os.environ["PYTHONPATH"]).resolve()
assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE
assert Path(comparison_module.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.fixture
def child_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    import uvicorn

    import image_correction.cli as cli
    import image_correction.embedding_gemma2_artifacts as artifacts
    import image_correction.embedding_server as server
    from image_correction.config import load_runtime_settings
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
    from image_correction.service_boundary import InboundSecurity

    selected = Path(
        os.environ.get("E3_RUNNER_PATH", str(ROOT / "scripts/r3_e3_compare_embeddings.py"))
    )
    specification = importlib.util.spec_from_file_location("e3_child_runner", selected)
    assert specification and specification.loader
    runner = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(runner)
    events: list[Any] = []
    compositions = []
    configs = []
    served_prompts = []
    for directory in (".venv", ".venv-embedding-gemma2"):
        (tmp_path / directory).mkdir()

    class CudaDouble:
        def is_available(self) -> bool:
            events.append("cuda-availability")
            return False

        def init(self) -> None:
            events.append("cuda-init-double")

        def reset_peak_memory_stats(self, device: int) -> None:
            events.append(("cuda-reset-double", device))

        def max_memory_allocated(self, device: int) -> int:
            return 0

        def max_memory_reserved(self, device: int) -> int:
            return 0

    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            cuda=CudaDouble(),
            backends=SimpleNamespace(
                cuda=SimpleNamespace(matmul=SimpleNamespace(allow_tf32=True)),
                cudnn=SimpleNamespace(allow_tf32=True),
            ),
        ),
    )

    class BackendFactoryDouble:
        async def __call__(self, settings: Any, *, device_id: str) -> Any:
            pytest.fail("Child construction must never load a backend or model")

    def security_double(*args: Any, **kwargs: Any) -> InboundSecurity:
        events.append("credential-loader-double")
        return InboundSecurity("service", tmp_path / "dummy-cert.pem", tmp_path / "dummy-key.pem")

    monkeypatch.setattr(server, "load_inbound_security", security_double)

    def prompts_double(settings: Any) -> artifacts.EmbeddingGemma2Prompts:
        events.append("artifact-prompt-double")
        return artifacts.EmbeddingGemma2Prompts(
            settings.query_prompt_name,
            "task: search result | query: ",
            settings.document_prompt_name,
            "title: none | text: ",
        )

    monkeypatch.setattr(artifacts, "load_embeddinggemma2_prompts", prompts_double)
    monkeypatch.setattr(server, "load_embeddinggemma2_prompts", prompts_double)
    real_identity = server.served_embedding_identity

    def record_real_identity(settings: Any, prompts: Any) -> Any:
        served_prompts.append(prompts)
        return real_identity(settings, prompts)

    monkeypatch.setattr(server, "served_embedding_identity", record_real_identity)
    real_compose = server.compose_managed_embedding_service

    def compose_with_backend_double(resolved: Any, *, prompt_loader: Any = None) -> Any:
        composition = real_compose(
            resolved, backend_factory=BackendFactoryDouble(), prompt_loader=prompt_loader
        )
        compositions.append(composition)
        events.append("real-composition")
        return composition

    monkeypatch.setattr(server, "compose_managed_embedding_service", compose_with_backend_double)

    def bootstrap_equivalent_double(arguments: list[str], *, config_bytes: bytes) -> int:
        assert arguments[0] == "embedding-bootstrap"
        root = Path(arguments[arguments.index("--project-root") + 1])
        profile = Path(arguments[arguments.index("--config") + 1])
        resolved = load_runtime_settings(profile, root, config_bytes=config_bytes)
        cli._require_embedding_environment(resolved)
        runtime = assemble_knowledge_runtime_settings(resolved)
        assert runtime.managed_embedding is not None
        assert runtime.managed_embedding.allow_download is False
        setup = resolved.settings.model_setup
        assert setup is not None
        assert setup.allow_network is False
        assert setup.download_missing is False
        assert setup.inference_local_only is True
        assert setup.hf_token_file is None
        events.append("bootstrap-equivalent-artifact-double")
        return 0

    monkeypatch.setattr(cli, "main", bootstrap_equivalent_double)

    class ServerDouble:
        should_exit = False

        def __init__(self, config: uvicorn.Config) -> None:
            # Config is real and has not loaded TLS files or bound a listener.
            assert config.loaded is False
            assert config.proxy_headers is False
            assert config.ssl_certfile == str(tmp_path / "dummy-cert.pem")
            configs.append(config)
            events.append("real-config-no-bind")

        async def serve(self) -> None:
            events.append("serve-double-no-socket")

    monkeypatch.setattr(uvicorn, "Server", ServerDouble)

    def arguments(
        family: str, arm: str, cpu: bool, reference: dict[str, Any] | None = None
    ) -> argparse.Namespace:
        cfg = ComparisonConfig.model_validate(
            yaml.safe_load((ROOT / "configs/evaluation/r3-e3.example.yaml").read_text())
        )
        if reference is not None:
            cfg = ComparisonConfig.model_validate(cfg.model_dump() | {"reference": reference})
        backend = next(b for b in cfg.backends if b.family == family)
        owned = SimpleNamespace(
            run=tmp_path / ".tmp/b3-20261008t000000-0000000000000000", root=tmp_path
        )
        owned.run.mkdir(parents=True, exist_ok=True)
        base = (
            "embedding-b3-single-gpu.example.yaml"
            if family == "qwen3_embedding"
            else "embedding-gemma2.example.yaml"
        )
        raw = runner.overlay(
            ROOT / "configs/services" / base,
            tmp_path,
            owned,
            cfg,
            backend,
            False,
            cpu,
            reference=reference is not None,
        )
        profile = tmp_path / "configs/evaluation/child-test.local.yaml"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
        run = tmp_path / "runs/r3-e3/child-test"
        output = run / "variant"
        output.mkdir(parents=True)
        frozen_inputs = {}
        for selected_family, relative in runner.embedding_manifest_inputs().items():
            data = (ROOT / relative).read_bytes()
            staged = f"configs/evaluation/{selected_family}-manifest.local.json"
            (tmp_path / staged).write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            frozen_inputs[relative] = {"sha256": digest, "staged_path": staged}
            snapshot = run / "inputs" / relative
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes(data)
            if selected_family == family:
                raw["knowledge"]["embedding"]["manifest_binding"] = {
                    "path": staged,
                    "sha256": digest,
                }
        profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
        runner.write_json(
            output / "profile-sha256.json",
            {
                "config_path": profile.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
            },
        )
        runner.write_json(run / "tracked-inputs.json", frozen_inputs)
        runner.write_json(
            run / "source.json",
            {
                "files": runner.source_hashes(ROOT),
                "script_sha256": hashlib.sha256(selected.read_bytes()).hexdigest(),
            },
        )
        prefix = ".venv" if family == "qwen3_embedding" else ".venv-embedding-gemma2"
        monkeypatch.setattr(sys, "prefix", str(tmp_path / prefix))
        return argparse.Namespace(
            root=tmp_path,
            source=ROOT,
            output=output,
            run=run,
            profile=profile,
            arm=arm,
            stop=owned.run / "stop",
            poll=0.001,
            allow_tf32=str(cfg.reference.allow_tf32).lower() if reference is not None else None,
        )

    return SimpleNamespace(
        runner=runner,
        arguments=arguments,
        events=events,
        compositions=compositions,
        configs=configs,
        served_prompts=served_prompts,
        server_type=ServerDouble,
    )


def test_source_origin() -> None:
    assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE
    assert Path(comparison_module.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.mark.asyncio
@pytest.mark.parametrize("device", ["cpu", "cuda"])
@pytest.mark.parametrize("dtype", ["float32", "bfloat16"])
@pytest.mark.parametrize("allow_tf32", [False, True])
async def test_reference_child_applies_tf32_before_composition_and_records_precision(
    child_case: Any, monkeypatch: pytest.MonkeyPatch, device: str, dtype: str, allow_tf32: bool
) -> None:
    import image_correction.embedding_server as server

    reference = {"enabled": True, "device": device, "dtype": dtype, "allow_tf32": allow_tf32}
    args = child_case.arguments("embeddinggemma2", "baseline", device == "cpu", reference)
    real_compose = server.compose_managed_embedding_service

    def compose_after_policy(*arguments: Any, **kwargs: Any) -> Any:
        torch: Any = sys.modules["torch"]
        assert torch.backends.cuda.matmul.allow_tf32 is allow_tf32
        assert torch.backends.cudnn.allow_tf32 is allow_tf32
        return real_compose(*arguments, **kwargs)

    monkeypatch.setattr(server, "compose_managed_embedding_service", compose_after_policy)
    await child_case.runner.child(args)
    evidence = json.loads((args.output / "child-environment.json").read_bytes())["precision"]
    assert evidence == {
        "device": device,
        "device_ids": ["cpu"] if device == "cpu" else ["CUDA0"],
        "dtype": dtype,
        "tf32": {
            "requested_allow_tf32": allow_tf32,
            "cuda_matmul_allow_tf32": allow_tf32,
            "cudnn_allow_tf32": allow_tf32,
        },
    }
    assert child_case.compositions[0].service.snapshot().closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["cuda_matmul", "cudnn"])
async def test_reference_child_refuses_ineffective_tf32_policy_before_composition(
    child_case: Any, backend: str
) -> None:
    reference = {"enabled": True, "device": "cuda", "dtype": "float32", "allow_tf32": False}
    args = child_case.arguments("embeddinggemma2", "baseline", False, reference)

    class RefusingBackend:
        @property
        def allow_tf32(self) -> bool:
            return True

        @allow_tf32.setter
        def allow_tf32(self, value: bool) -> None:
            pass  # Labelled runtime double refuses the requested policy.

    torch: Any = sys.modules["torch"]
    if backend == "cuda_matmul":
        torch.backends.cuda.matmul = RefusingBackend()
    else:
        torch.backends.cudnn = RefusingBackend()
    with pytest.raises(RuntimeError, match="reference TF32 policy was not applied"):
        await child_case.runner.child(args)
    assert "real-composition" not in child_case.events
    assert not child_case.compositions
    assert not (args.output / "child-environment.json").exists()
    failure = json.loads((args.output / "child/failure.json").read_bytes())
    assert failure["reason"] == "reference TF32 policy was not applied"


@pytest.mark.asyncio
@pytest.mark.parametrize("family", ["qwen3_embedding", "embeddinggemma2"])
async def test_child_parses_verified_buffer_after_profile_path_changes(
    child_case: Any, monkeypatch: pytest.MonkeyPatch, family: str
) -> None:
    import image_correction.config as config

    args = child_case.arguments(family, "baseline", False)
    encoded = args.profile.read_bytes()
    real_loader = config.load_runtime_settings
    consumed = []

    def mutate_path_before_parse(
        path: Path, root: Path, *, config_bytes: bytes | None = None
    ) -> Any:
        assert config_bytes == encoded, "child discarded the verified profile buffer"
        path.write_bytes(b"changed: [")
        resolved = real_loader(path, root, config_bytes=config_bytes)
        assert resolved.settings.knowledge is not None
        consumed.append(resolved.settings.knowledge.embedding.family)
        return resolved

    monkeypatch.setattr(config, "load_runtime_settings", mutate_path_before_parse)
    await child_case.runner.child(args)
    assert consumed == [family]
    assert "bootstrap-equivalent-artifact-double" in child_case.events
    assert len(child_case.compositions) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing", "changed", "profile_binding"])
async def test_child_branch_binding_failure_precedes_bootstrap_and_model(
    child_case: Any, failure: str
) -> None:
    from image_correction.tracked_inputs import TrackedInputError

    args = child_case.arguments("embeddinggemma2", "baseline", False)
    raw = yaml.safe_load(args.profile.read_bytes())
    binding = raw["knowledge"]["embedding"]["manifest_binding"]
    if failure == "missing":
        (args.root / binding["path"]).unlink()
    elif failure == "changed":
        (args.root / binding["path"]).write_bytes(b"changed")
    else:
        raw["knowledge"]["embedding"]["manifest_binding"] = None
        args.profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(TrackedInputError):
        await child_case.runner.child(args)
    assert "bootstrap-equivalent-artifact-double" not in child_case.events
    assert "cuda-availability" not in child_case.events
    assert "real-composition" not in child_case.events
    assert not child_case.compositions
    failure_record = json.loads((args.output / "child/failure.json").read_bytes())
    assert failure_record["reason"].startswith("tracked input setup:")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "family,arm,cpu",
    [
        ("qwen3_embedding", "baseline", False),
        ("embeddinggemma2", "baseline", False),
        ("embeddinggemma2", "titled", False),
        ("embeddinggemma2", "baseline", True),
    ],
)
async def test_real_child_constructs_config_and_closes_without_loading(
    child_case: Any, family: str, arm: str, cpu: bool
) -> None:
    args = child_case.arguments(family, arm, cpu)
    await child_case.runner.child(args)
    assert len(child_case.configs) == 1
    assert child_case.events.index("real-composition") < child_case.events.index(
        "real-config-no-bind"
    )
    assert "bootstrap-equivalent-artifact-double" in child_case.events
    assert (args.output / "child-environment.json").is_file()
    lifecycle = json.loads((args.output / "child-lifecycle.json").read_text())
    assert lifecycle["closed"] is True
    assert lifecycle["worker_count"] == 0
    if cpu:
        assert "cuda-availability" in child_case.events
        assert "cuda-init-double" not in child_case.events
    else:
        assert ("cuda-reset-double", 0) in child_case.events
    if family == "embeddinggemma2":
        assert child_case.served_prompts[0].document == (
            "title: " if arm == "titled" else "title: none | text: "
        )
        assert "artifact-prompt-double" in child_case.events
    else:
        assert child_case.served_prompts and all(p is None for p in child_case.served_prompts)


@pytest.mark.asyncio
@pytest.mark.parametrize("family", ["qwen3_embedding", "embeddinggemma2"])
async def test_child_rejects_wrong_family_environment_before_composition(
    child_case: Any, family: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.config import ConfigurationError

    args = child_case.arguments(family, "baseline", False)
    monkeypatch.setattr(sys, "prefix", str(args.root / "wrong-environment"))
    with pytest.raises(ConfigurationError):
        await child_case.runner.child(args)
    assert not child_case.compositions
    failure = json.loads((args.output / "child/failure.json").read_text())
    assert failure["reason_type"] == "ConfigurationError"
    assert failure["frames"]


@pytest.mark.asyncio
async def test_child_config_failure_closes_real_composition_and_records_safe_frames(
    child_case: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uvicorn

    args = child_case.arguments("qwen3_embedding", "baseline", False)
    real_config = uvicorn.Config

    def construct_then_fail(*arguments: Any, **kwargs: Any) -> Any:
        real_config(*arguments, **kwargs)
        raise TypeError("dummy-credential-marker provider-payload-marker")

    monkeypatch.setattr(uvicorn, "Config", construct_then_fail)
    with pytest.raises(TypeError):
        await child_case.runner.child(args)
    assert child_case.compositions[0].service.snapshot().closed is True
    assert not (args.output / "child-environment.json").exists()
    failure = json.loads((args.output / "child/failure.json").read_text())
    assert failure["reason_type"] == "TypeError"
    assert failure["reason"] == "exception message redacted; inspect traceback frame locations"
    assert failure["stage"] == "child"
    assert failure["frames"]
    assert all(set(frame) == {"file", "line"} for frame in failure["frames"])
    assert all(isinstance(frame["line"], int) and frame["line"] > 0 for frame in failure["frames"])
    assert "credential-marker" not in json.dumps(failure)
    assert "payload-marker" not in json.dumps(failure)


@pytest.mark.asyncio
async def test_child_cancellation_stops_serve_task_and_closes_composition(
    child_case: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = child_case.arguments("embeddinggemma2", "titled", False)
    started, stopped = asyncio.Event(), asyncio.Event()

    async def serve_until_cancelled(self: Any) -> None:
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    monkeypatch.setattr(child_case.server_type, "serve", serve_until_cancelled)
    task = asyncio.create_task(child_case.runner.child(args))
    try:
        # Test-only hang guard, not a runtime deadline under test.
        await asyncio.wait_for(started.wait(), timeout=30.0)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()
    assert child_case.compositions[0].service.snapshot().closed is True
    failure = json.loads((args.output / "child/failure.json").read_text())
    assert failure["reason_type"] == "CancelledError"


def test_failure_scope_preserves_primary_and_cleanup_errors_without_payloads(
    child_case: Any, tmp_path: Path
) -> None:
    runner = child_case.runner
    with (
        pytest.raises(RuntimeError),
        runner.failure_scope(tmp_path / "diagnostic", "parent_variant"),
    ):
        try:
            raise TypeError("provider-payload-marker dummy-credential-marker")
        finally:
            raise RuntimeError("resource-return or graceful-lifecycle gate failed")
    failure = json.loads((tmp_path / "diagnostic/failure.json").read_text())
    assert failure["reason_type"] == "RuntimeError"
    assert failure["prior_failure"]["reason_type"] == "TypeError"
    assert failure["prior_failure"]["frames"]
    assert "payload-marker" not in json.dumps(failure)
    assert "credential-marker" not in json.dumps(failure)


def test_failure_diagnostics_bound_cycles_and_preserve_existing_evidence(
    child_case: Any, tmp_path: Path
) -> None:
    error = TypeError("private-marker")
    error.__context__ = error
    detail = child_case.runner.failure_reason(error)
    assert detail["prior_failure_omitted"] == "cycle or diagnostic depth bound"
    existing = tmp_path / "failure.json"
    existing.write_bytes(b"existing test-owned evidence")
    with pytest.raises(TypeError), child_case.runner.failure_scope(tmp_path, "child"):
        raise error
    assert existing.read_bytes() == b"existing test-owned evidence"
    assert child_case.runner.failure_reason(error)["failure_record_error"] == "FileExistsError"
    deep: BaseException = ValueError("private-marker")
    for _ in range(child_case.runner.MAX_FAILURE_CHAIN):
        outer = TypeError("private-marker")
        outer.__cause__ = deep
        deep = outer
    node = child_case.runner.failure_reason(deep)
    count = 1
    while "prior_failure" in node:
        node = node["prior_failure"]
        count += 1
    assert count == child_case.runner.MAX_FAILURE_CHAIN
    assert node["prior_failure_omitted"] == "cycle or diagnostic depth bound"


def test_parent_preflight_failure_gets_safe_json_in_fresh_run(
    child_case: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def failed_preflight(args: Any) -> None:
        raise TypeError("private-marker")

    monkeypatch.setattr(child_case.runner, "run", failed_preflight)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["e3", "--root", str(tmp_path)])
    assert child_case.runner.main() == 2
    failure_files = list((tmp_path / "runs/r3-e3").glob("*/failure.json"))
    assert len(failure_files) == 1
    failure = json.loads(failure_files[0].read_text())
    assert failure["stage"] == "parent_preflight"
    assert failure["reason_type"] == "TypeError"
    assert failure["frames"]
    assert "private-marker" not in capsys.readouterr().out


def test_parent_preflight_reports_failure_record_write_denial(
    child_case: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def failed_preflight(args: Any) -> None:
        raise TypeError("private-marker")

    def denied_writer(*args: Any, **kwargs: Any) -> None:
        raise PermissionError("credential-marker")

    monkeypatch.setattr(child_case.runner, "run", failed_preflight)
    monkeypatch.setattr(child_case.runner, "write_json", denied_writer)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["e3", "--root", str(tmp_path)])
    assert child_case.runner.main() == 2
    stdout = capsys.readouterr().out
    assert json.loads(stdout)["failure_record_error"] == "PermissionError"
    assert "private-marker" not in stdout
    assert "credential-marker" not in stdout


@pytest.mark.parametrize("hash_fail", [False, True])
def test_parent_metadata_and_finalization_failures_are_persisted(
    child_case: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hash_fail: bool
) -> None:
    runner = child_case.runner
    evaluation = tmp_path / "configs/evaluation/test.yaml"
    evaluation.parent.mkdir(parents=True)
    evaluation.write_bytes((ROOT / "configs/evaluation/r3-e3.example.yaml").read_bytes())
    data = ROOT / "evaluation-data/r3-e3-v1"
    # Labelled path resolution double: this test isolates failure persistence after admission.
    paths = {
        "source_root": ROOT,
        "dataset": data / "synthetic-v1.jsonl",
        "dataset_manifest": data / "manifest.json",
        "sanity_dataset": data / "sanity-v1.jsonl",
        "output_parent": tmp_path / "runs/r3-e3",
    }
    monkeypatch.setattr(runner.ComparisonConfig, "resolve_paths", lambda self, root: paths)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / ".venv"))
    monkeypatch.chdir(tmp_path)

    def metadata_failure(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("provider-payload-marker")

    monkeypatch.setattr(runner.subprocess, "run", metadata_failure)
    real_writer = runner.write_json

    def hash_writer_double(path: Path, value: Any) -> None:
        if hash_fail and path.name == "evidence-hashes.json":
            raise PermissionError("credential-marker")
        real_writer(path, value)

    monkeypatch.setattr(runner, "write_json", hash_writer_double)
    if not runner.file_owner().supports_removal:
        preflight = tmp_path / "preflight"
        with (
            pytest.raises(RuntimeError, match="E3 live cleanup unsupported"),
            runner.failure_scope(preflight, "parent_preflight"),
        ):
            runner.run(argparse.Namespace(root=tmp_path, config=evaluation))
        assert not paths["output_parent"].exists()
        assert (
            evaluation.read_bytes() == (ROOT / "configs/evaluation/r3-e3.example.yaml").read_bytes()
        )
        failure = json.loads((preflight / "failure.json").read_bytes())
        assert failure["reason"] == (
            "E3 live cleanup unsupported: shared_namespace_binding_unavailable"
        )
        return
    with pytest.raises(PermissionError if hash_fail else RuntimeError):
        runner.run(argparse.Namespace(root=tmp_path, config=evaluation))
    run_dir = next(paths["output_parent"].iterdir())
    failure = json.loads((run_dir / "failure.json").read_text())
    assert failure["stage"] == "parent_run"
    assert failure["reason_type"] == "RuntimeError"
    assert "payload-marker" not in json.dumps(failure)
    if hash_fail:
        finalization = json.loads((run_dir / "finalization/failure.json").read_text())
        assert finalization["reason_type"] == "PermissionError"
        assert finalization["prior_failure"]["reason_type"] == "RuntimeError"
        assert "credential-marker" not in json.dumps(finalization)
    else:
        hashes = json.loads((run_dir / "evidence-hashes.json").read_text())
        assert (
            hashes["failure.json"]
            == hashlib.sha256((run_dir / "failure.json").read_bytes()).hexdigest()
        )


def test_duplicate_keyword_message_is_sanitized(child_case: Any) -> None:
    error = TypeError(
        "credential-marker: Config() got multiple values for keyword argument 'proxy_headers'"
    )
    detail = child_case.runner.failure_reason(error)
    assert detail["reason"] == "duplicate keyword argument: proxy_headers"
    assert "credential-marker" not in json.dumps(detail)
