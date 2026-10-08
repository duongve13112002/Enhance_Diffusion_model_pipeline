"""Branch-input CPU regressions; artifact/model entry points are labelled doubles."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.cli import main
from image_correction.model_artifacts import ArtifactBootstrapper
from image_correction.tracked_inputs import TrackedInputBinding, TrackedInputError, setup_detail
from tests.unit.e3_platform_contracts import adapt_staging, assert_staging_cleanup

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SOURCE = Path(os.environ["PYTHONPATH"]).resolve()
assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.fixture
def runner() -> Any:
    path = Path(os.environ.get("E3_RUNNER_PATH", str(ROOT / "scripts/r3_e3_compare_embeddings.py")))
    spec = importlib.util.spec_from_file_location("e3_binding_runner", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return adapt_staging(module)


def test_source_origin() -> None:
    assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE


@pytest.mark.parametrize("family", ["qwen3_embedding", "embeddinggemma2"])
@pytest.mark.parametrize(
    "failure", ["missing", "mismatch", "semantic", "read_race", "ordinary_missing", "ok"]
)
def test_bootstrap_binding_no_fallback_before_model_entry(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    family: str,
    failure: str,
) -> None:
    base = "embedding-gemma2" if family == "embeddinggemma2" else "embedding-b3-single-gpu"
    raw = yaml.safe_load((ROOT / f"configs/services/{base}.example.yaml").read_bytes())
    if failure == "ordinary_missing":
        raw["knowledge"]["embedding"].pop("manifest_binding", None)
    if failure == "ordinary_missing":
        raw["knowledge"]["embedding"].pop("manifest_binding", None)
    relative = runner.embedding_manifest_inputs()[family]
    data = (ROOT / relative).read_bytes()
    staged = "configs/evaluation/custom-manifest.local.json"
    (tmp_path / "configs/evaluation").mkdir(parents=True)
    (tmp_path / staged).write_bytes(data)
    # A valid canonical sibling must never substitute for the configured binding.
    if failure != "ordinary_missing":
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_bytes(data)
        raw["knowledge"]["embedding"]["manifest_binding"] = {
            "path": staged,
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    if failure == "missing":
        (tmp_path / staged).unlink()
    elif failure == "mismatch":
        (tmp_path / staged).write_bytes(b"changed")
    elif failure == "semantic":
        manifest = json.loads(data)
        manifest["revision"] = "unapproved"
        data = json.dumps(manifest).encode()
        (tmp_path / staged).write_bytes(data)
        raw["knowledge"]["embedding"]["manifest_binding"]["sha256"] = hashlib.sha256(
            data
        ).hexdigest()
    elif failure == "read_race":
        import importlib

        module = importlib.import_module(
            "image_correction.embedding_gemma2_artifacts"
            if family == "embeddinggemma2"
            else "image_correction.qwen_embedding_artifacts"
        )
        real_selection = module.manifest_input_path

        def mutate_after_selection(*args: Any) -> str:
            selected: str = real_selection(*args)
            (tmp_path / selected).write_bytes(data + b"\n")
            return selected

        monkeypatch.setattr(module, "manifest_input_path", mutate_after_selection)
    profile = tmp_path / "configs/evaluation/test.local.yaml"
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    prefix = ".venv-embedding-gemma2" if family == "embeddinggemma2" else ".venv"
    (tmp_path / prefix).mkdir()
    monkeypatch.setattr(sys, "prefix", str(tmp_path / prefix))
    calls = []

    def verified_artifacts_double(self: Any, manifest: Any) -> Any:
        calls.append(manifest)
        return SimpleNamespace(
            directory=tmp_path / manifest.destination,
            manifest_sha256=manifest.sha256,
            downloaded=False,
        )

    monkeypatch.setattr(ArtifactBootstrapper, "ensure", verified_artifacts_double)
    code = main(["embedding-bootstrap", "--project-root", str(tmp_path), "--config", str(profile)])
    output = capsys.readouterr()
    if failure == "ok":
        assert code == 0 and len(calls) == 1
        assert json.loads(output.out)["model_loaded"] is False
    else:
        assert code == 2 and not calls
        assert json.loads(output.out) == {"status": "failed", "reason": "embedding_artifact_setup"}
        detail = json.loads(output.err)
        assert detail["path"] == (relative if failure == "ordinary_missing" else staged)
        assert (
            detail["exception_class"]
            == {
                "missing": "ProjectPathError",
                "ordinary_missing": "ProjectPathError",
                "mismatch": "sha256_mismatch",
                "semantic": "ArtifactManifestError",
                "read_race": "ArtifactManifestError",
            }[failure]
        )


@pytest.mark.parametrize("exit_path", ["success", "failure", "timeout", "interrupt", "cancel"])
def test_tracked_closure_cleanup_on_every_exit(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_path: str
) -> None:
    import asyncio

    source = tmp_path / "branch"
    source.mkdir()
    run = tmp_path / "runs/r3-e3/test"
    run.mkdir(parents=True)
    inputs = ["configs/evaluation/custom.yaml", "contracts/custom.md", "prompts/custom.md"]
    inputs += list(runner.embedding_manifest_inputs().values())
    committed = {}
    for relative in inputs:
        data = (
            (ROOT / relative).read_bytes()
            if relative in runner.embedding_manifest_inputs().values()
            else b"branch input"
        )
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        committed[relative] = data

    def git_double(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        assert command[:2] == ["git", "show"] and kwargs["cwd"] == source
        return subprocess.CompletedProcess(command, 0, committed[command[2].removeprefix("HEAD:")])

    monkeypatch.setattr(runner.subprocess, "run", git_double)
    exits: dict[str, BaseException] = {
        "failure": RuntimeError("labelled failure"),
        "timeout": TimeoutError(),
        "interrupt": KeyboardInterrupt(),
        "cancel": asyncio.CancelledError(),
    }
    try:
        with runner.tracked_inputs(
            tmp_path, source, run, [source / p for p in inputs], 5.0
        ) as bindings:
            frozen = json.loads((run / "tracked-inputs.json").read_bytes())
            assert set(frozen) == set(inputs)
            assert len(bindings) == 2
            assert not (tmp_path / runner.embedding_manifest_inputs()["embeddinggemma2"]).exists()
            for binding in bindings.values():
                binding.read(tmp_path)
            runner.verify_tracked_inputs(tmp_path, source, run)
            if exit_path != "success":
                raise exits[exit_path]
    except BaseException as error:
        assert error is exits[exit_path]
    assert_staging_cleanup(runner, tmp_path)
    assert all((source / p).read_bytes() == committed[p] for p in inputs)
    assert (run / "tracked-inputs.json").is_file()


@pytest.mark.parametrize(
    "failure",
    [
        "missing_source",
        "dirty_source",
        "untracked",
        "missing_stage",
        "changed_stage",
        "changed_contract",
    ],
)
def test_closure_setup_failure_blocks_consumer_and_cleans(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    source = tmp_path / "branch"
    source.mkdir()
    run = tmp_path / "runs/r3-e3/test"
    run.mkdir(parents=True)
    relative = runner.embedding_manifest_inputs()["embeddinggemma2"]
    required = [*runner.embedding_manifest_inputs().values(), "contracts/custom.md"]
    committed = {}
    for name in required:
        data = (ROOT / name).read_bytes() if name != "contracts/custom.md" else b"contract"
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        committed[name] = data
    if failure == "missing_source":
        (source / relative).unlink()
    if failure == "dirty_source":
        (source / relative).write_bytes(b"changed")

    def git_double(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        name = command[2].removeprefix("HEAD:")
        return subprocess.CompletedProcess(
            command, int(failure == "untracked" and name == relative), committed[name]
        )

    monkeypatch.setattr(runner.subprocess, "run", git_double)
    model_entries = []
    with (
        pytest.raises(TrackedInputError) as caught,
        runner.tracked_inputs(
            tmp_path, source, run, [source / "contracts/custom.md"], 5.0
        ) as bindings,
    ):
        stage = tmp_path / bindings["embeddinggemma2"].path
        if failure == "missing_stage":
            stage.unlink()
        elif failure == "changed_stage":
            stage.write_bytes(b"changed")
        elif failure == "changed_contract":
            (run / "inputs/contracts/custom.md").write_bytes(b"changed")
        runner.verify_tracked_inputs(tmp_path, source, run)
        model_entries.append("must never load")
    assert not model_entries
    assert setup_detail(caught.value)["path"].endswith(
        "custom.md"
        if failure == "changed_contract"
        else ("manifest.local.json" if "stage" in failure else Path(relative).name)
    )
    assert_staging_cleanup(runner, tmp_path)


@given(st.text())
def test_binding_path_cannot_escape_or_name_credentials(path: str) -> None:
    try:
        binding = TrackedInputBinding(path=path, sha256="a" * 64)
    except ValueError:
        return
    assert not Path(binding.path).is_absolute()
    assert all(p not in {"..", ".", ".secrets"} for p in binding.path.split("/"))
    assert binding.path.split("/")[0] in {"configs", "contracts", "prompts", "evaluation-data"}


@pytest.mark.parametrize("mode", ["valid", "missing_hash", "outside", "wrong_parent", "external"])
def test_profile_binding_schema_and_runtime_assembly(tmp_path: Path, mode: str) -> None:
    from image_correction.config import (
        KnowledgeEmbeddingSettings,
        RuntimeSettings,
        resolve_runtime_settings,
    )
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings

    name = "knowledge" if mode == "external" else "embedding-gemma2"
    raw = yaml.safe_load((ROOT / f"configs/services/{name}.example.yaml").read_bytes())
    binding = {"path": "configs/evaluation/custom.local.json", "sha256": "b" * 64}
    if mode == "missing_hash":
        del binding["sha256"]
    elif mode == "outside":
        binding["path"] = "configs/../outside.json"
    elif mode == "wrong_parent":
        binding["path"] = "contracts/custom.json"
    raw["knowledge"]["embedding"]["manifest_binding"] = binding
    if mode == "valid":
        resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
        managed = assemble_knowledge_runtime_settings(resolved).managed_embedding
        assert managed is not None
        assert managed.manifest_binding == TrackedInputBinding.model_validate(binding)
    else:
        with pytest.raises(ValueError):
            KnowledgeEmbeddingSettings.model_validate(raw["knowledge"]["embedding"])


def test_arbitrary_exception_payload_is_not_diagnostic() -> None:
    assert setup_detail(ValueError("credential-marker private-payload")) == {
        "exception_class": "ValueError"
    }


@pytest.mark.parametrize("failure", ["missing", "yaml", "schema"])
def test_initial_comparison_config_has_safe_path_diagnostic(
    runner: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    profile = tmp_path / "branch/configs/evaluation/missing.yaml"
    if failure != "missing":
        profile.parent.mkdir(parents=True)
        profile.write_text(
            "private-payload-marker: [" if failure == "yaml" else "private-payload-marker: true"
        )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        runner.sys, "argv", ["e3", "--root", str(tmp_path), "--config", str(profile)]
    )
    assert runner.main() == 2
    detail = json.loads(capsys.readouterr().out)
    if runner.retaining:
        assert detail["reason"] == (
            "E3 live cleanup unsupported: shared_namespace_binding_unavailable"
        )
        assert not (tmp_path / "configs").exists()
        return
    assert detail["reason_type"] == "TrackedInputError"
    assert "configs/evaluation/missing.yaml" in detail["reason"]
    assert "private-payload-marker" not in json.dumps(detail)


@pytest.mark.parametrize(
    "failure",
    [
        "manifest_missing",
        "manifest_changed",
        "profile_missing",
        "dataset_missing",
        "canonical_profile",
        "parsed_config_restored",
        "branch_changes_after_freeze",
    ],
)
def test_parent_setup_stops_before_any_variant(
    runner: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    source = tmp_path / "branch"
    (source / "src/image_correction").mkdir(parents=True)
    (source / "src/image_correction/__init__.py").write_text("# Labelled source fixture")
    raw = yaml.safe_load((ROOT / "configs/evaluation/r3-e3.example.yaml").read_bytes())
    raw["source_root"] = "branch"
    committed = {}
    for name in ("dataset", "dataset_manifest", "sanity_dataset"):
        relative = "evaluation-data/r3-e3-v1/" + Path(raw[name]).name
        raw[name] = "branch/" + relative
        committed[relative] = (ROOT / relative).read_bytes()
    for backend in raw["backends"]:
        relative = "configs/services/" + Path(backend["profile"]).name
        backend["profile"] = "branch/" + relative
        committed[relative] = (ROOT / relative).read_bytes()
        executable = tmp_path / backend["interpreter"]
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("Labelled interpreter fixture; never executed")
    if failure == "canonical_profile":
        relative = "configs/services/embedding-gemma2.example.yaml"
        raw["backends"][1]["profile"] = relative
        (tmp_path / relative).parent.mkdir(parents=True)
        (tmp_path / relative).write_bytes(committed[relative])
    for relative in runner.embedding_manifest_inputs().values():
        committed[relative] = (ROOT / relative).read_bytes()
    config_path = "configs/evaluation/r3-e3.example.yaml"
    committed[config_path] = yaml.safe_dump(raw).encode()
    for relative, data in committed.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    relative = {
        "manifest_missing": runner.embedding_manifest_inputs()["embeddinggemma2"],
        "manifest_changed": runner.embedding_manifest_inputs()["embeddinggemma2"],
        "profile_missing": "configs/services/embedding-gemma2.example.yaml",
        "dataset_missing": "evaluation-data/r3-e3-v1/synthetic-v1.jsonl",
        "canonical_profile": "configs/services/embedding-gemma2.example.yaml",
        "parsed_config_restored": config_path,
        "branch_changes_after_freeze": config_path,
    }[failure]
    # A canonical-root manifest is explicitly irrelevant to this branch binding.
    canonical = tmp_path / runner.embedding_manifest_inputs()["embeddinggemma2"]
    canonical.parent.mkdir(parents=True)
    canonical.write_bytes(committed[runner.embedding_manifest_inputs()["embeddinggemma2"]])
    if failure == "parsed_config_restored":
        dirty = dict(raw, query_limit=297)
        (source / config_path).write_bytes(yaml.safe_dump(dirty).encode())
    elif failure == "manifest_changed":
        (source / relative).write_bytes(b"changed")
    elif failure not in {"canonical_profile", "branch_changes_after_freeze"}:
        (source / relative).unlink()

    def git_double(command: list[str], **kwargs: Any) -> Any:
        if command[1] == "rev-parse":
            if failure == "parsed_config_restored":
                (source / config_path).write_bytes(committed[config_path])
            return SimpleNamespace(stdout="labelled-branch-head")
        assert command[2].startswith("labelled-branch-head:")
        return subprocess.CompletedProcess(command, 0, committed[command[2].split(":", 1)[1]])

    monkeypatch.setattr(runner.subprocess, "run", git_double)
    monkeypatch.setattr(sys, "prefix", str(tmp_path / ".venv"))
    monkeypatch.chdir(tmp_path)

    def fixture_origin(selected: Path) -> None:
        assert selected == source / "src"
        assert Path(image_correction.__file__).resolve().parent.parent == EXPECTED_SOURCE

    monkeypatch.setattr(runner, "assert_origin", fixture_origin)
    entries = []

    if failure == "branch_changes_after_freeze":
        original_read = Path.read_bytes
        branch_paths = {source / name for name in committed}
        reads: set[Path] = set()

        def read_then_mutate(path: Path) -> bytes:
            encoded = original_read(path)
            if path in branch_paths:
                assert path not in reads, "parent reopened an already acquired tracked input"
                reads.add(path)
                if reads == branch_paths:
                    for selected in branch_paths:
                        selected.write_bytes(b"dirty after frozen acquisition")
            return encoded

        monkeypatch.setattr(Path, "read_bytes", read_then_mutate)

    def forbidden_variant(*args: Any, **kwargs: Any) -> None:
        if failure == "branch_changes_after_freeze":
            assert kwargs["frozen_inputs"] == committed
            assert args[3].query_limit == 296
            entries.append("verified CPU sentinel")
            raise TrackedInputError(config_path, "labelled_stop")
        entries.append("model entry forbidden")
        pytest.fail("Setup must finish before model, GPU or variant entry")

    monkeypatch.setattr(runner, "run_variant", forbidden_variant)
    if runner.retaining:
        with pytest.raises(
            runner.CleanupUnsupportedError, match="shared_namespace_binding_unavailable"
        ):
            runner.run(argparse.Namespace(root=tmp_path, config=Path("branch") / config_path))
        assert not entries
        assert not list((tmp_path / "configs/evaluation").glob("*"))
        return
    with pytest.raises(TrackedInputError) as caught:
        runner.run(argparse.Namespace(root=tmp_path, config=Path("branch") / config_path))
    assert setup_detail(caught.value) == {
        "exception_class": {
            "manifest_changed": "sha256_mismatch",
            "canonical_profile": "outside_selected_branch",
            "parsed_config_restored": "sha256_mismatch",
            "branch_changes_after_freeze": "labelled_stop",
        }.get(failure, "ProjectPathError"),
        "path": relative,
    }
    assert entries == (
        ["verified CPU sentinel"] if failure == "branch_changes_after_freeze" else []
    )
    run = next((tmp_path / "runs/r3-e3").iterdir())
    detail = json.loads((run / "failure.json").read_bytes())
    assert relative in detail["reason"]
    assert not list((tmp_path / "configs/evaluation").glob("*.local.*"))
    assert (
        canonical.read_bytes() == committed[runner.embedding_manifest_inputs()["embeddinggemma2"]]
    )
