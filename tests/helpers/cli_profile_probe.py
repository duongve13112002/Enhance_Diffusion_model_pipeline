"""Subprocess-only dependency admission probe; all compute and listeners are doubles."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.abc
import importlib.metadata as metadata
import importlib.util
import json
import os
import re
import sys
import sysconfig
import tomllib
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def requirements(path: Path) -> list[Requirement]:
    """Expand the tracked pip includes without installing or accessing an index."""
    result = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-r "):
            result.extend(requirements(path.parent / line[3:].strip()))
        elif not line.startswith("--"):
            result.append(Requirement(line))
    return result


def install_blocker(root: Path, profile: str) -> set[str]:
    """Derive allowed distributions and deny all other installed import owners."""
    if profile == "gemma":
        paths = [root / "requirements-embedding-gemma2.txt"]
    else:
        docker = (root / f"deploy/docker/{profile}.Dockerfile").read_text(encoding="utf-8")
        paths = [root / name for name in re.findall(r"-r (requirements[\w-]*\.txt)", docker)]
        # Build tools are installed in a separate build step, not a service runtime profile.
        paths = [path for path in paths if path.name != "requirements-build.txt"]
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        paths.extend(
            root / name for name in project["tool"]["setuptools"]["dynamic"]["dependencies"]["file"]
        )
    assert paths, "A tracked runtime dependency profile is required"
    distributions = list(metadata.distributions())
    by_name = {canonicalize_name(d.metadata["Name"]): d for d in distributions}
    if profile == "gemma":
        canonical = Path(sys.prefix).resolve().parent
        prefix = str(canonical / ".venv-embedding-gemma2")
        isolated = Path(sysconfig.get_path("purelib", vars={"base": prefix, "platbase": prefix}))
        # Read metadata only. Prefer the actual isolated environment's pinned versions.
        by_name.update(
            (canonicalize_name(d.metadata["Name"]), d)
            for d in metadata.distributions(path=[str(isolated)])
        )
    pending = [req for path in paths for req in requirements(path)]
    allowed: set[str] = set()
    expanded: set[tuple[str, str]] = set()
    while pending:
        req = pending.pop()
        if req.marker is not None and not req.marker.evaluate():
            continue
        name = canonicalize_name(req.name)
        dist = by_name[name]  # Missing metadata fails rather than widening the profile.
        allowed.add(name)
        for extra in {"", *req.extras}:
            if (name, extra) in expanded:
                continue
            expanded.add((name, extra))
            for text in dist.requires or []:
                dependency = Requirement(text)
                if dependency.marker is None or dependency.marker.evaluate({"extra": extra}):
                    # The parent's extra marker has already been evaluated.
                    dependency.marker = None
                    pending.append(dependency)
    owners: dict[str, set[str]] = {}
    for package, names in metadata.packages_distributions().items():
        owners[package] = {canonicalize_name(name) for name in names}
    for dist in distributions:
        name = canonicalize_name(dist.metadata["Name"])
        for file in dist.files or []:
            parts = file.parts
            if not parts or not parts[0].isidentifier():
                if len(parts) == 1 and parts[0].endswith(".py"):
                    owners.setdefault(parts[0][:-3], set()).add(name)
                continue
            if parts[-1].endswith((".py", ".pyd", ".so")):
                # Namespace ownership is tracked at each package depth.
                for depth in range(1, len(parts)):
                    package_parts = parts[:depth]
                    if all(part.isidentifier() for part in package_parts):
                        owners.setdefault(".".join(package_parts), set()).add(name)

    override = json.loads(os.environ.get("E3_PROFILE_OVERRIDE", "{}"))
    for module, file in override.items():
        assert module.startswith("image_correction.")
        assert Path(file).resolve().is_relative_to(root / ".tmp/e3fix3")

    class ProfileFinder(importlib.abc.MetaPathFinder):
        def find_spec(
            self, fullname: str, path: Any = None, target: Any = None
        ) -> ModuleSpec | None:
            if fullname in override:
                return importlib.util.spec_from_file_location(fullname, override[fullname])
            if (
                fullname.split(".")[0] in sys.stdlib_module_names
                or fullname.split(".")[0] == "image_correction"
            ):
                return None
            candidates = fullname.split(".")
            while candidates:
                names = owners.get(".".join(candidates))
                if names is not None:
                    if not names.intersection(allowed):
                        raise ModuleNotFoundError(f"Profile {profile} forbids import {fullname}")
                    return None
                candidates.pop()
            return None

    sys.meta_path.insert(0, ProfileFinder())
    return allowed


def load_cli() -> Any:
    historical = os.environ.get("E3_CLI_PROBE_PATH")
    if historical:
        spec = importlib.util.spec_from_file_location("image_correction.cli", historical)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    import image_correction.cli as cli

    return cli


def embedding_probe(root: Path, scratch: Path, mode: str, family: str) -> None:
    import uvicorn
    import yaml

    import image_correction.embedding_gemma2_artifacts as artifacts
    import image_correction.embedding_server as server
    import image_correction.qwen_embedding_artifacts as qwen_artifacts
    from image_correction.embedding_comparison import ComparisonConfig
    from image_correction.service_boundary import InboundSecurity

    cli = load_cli()
    spec = importlib.util.spec_from_file_location(
        "profile_e3_runner", root / "scripts/r3_e3_compare_embeddings.py"
    )
    assert spec is not None and spec.loader is not None
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    cfg = ComparisonConfig.model_validate(
        yaml.safe_load((root / "configs/evaluation/r3-e3.example.yaml").read_text())
    )
    backend = next(b for b in cfg.backends if b.family == family)
    prefix = ".venv-embedding-gemma2" if family == "embeddinggemma2" else ".venv"
    (scratch / prefix).mkdir()
    owned = SimpleNamespace(root=scratch, run=scratch / ".tmp/b3-20261008t000000-0000000000000000")
    owned.run.mkdir(parents=True)
    base = (
        "embedding-gemma2.example.yaml"
        if family == "embeddinggemma2"
        else "embedding-b3-single-gpu.example.yaml"
    )
    raw = runner.overlay(
        root / "configs/services" / base, scratch, owned, cfg, backend, False, True
    )
    profile = scratch / "configs/evaluation/probe.local.yaml"
    profile.parent.mkdir(parents=True)
    profile.write_text(yaml.safe_dump(raw), encoding="utf-8")
    events: list[str] = []
    compositions: list[Any] = []

    class BackendDouble:
        async def __call__(self, settings: Any, *, device_id: str) -> Any:
            raise AssertionError("No model or backend load is authorized")

    def prompt_double(settings: Any) -> Any:
        return artifacts.EmbeddingGemma2Prompts(
            settings.query_prompt_name,
            "task: search result | query: ",
            settings.document_prompt_name,
            "title: none | text: ",
        )

    real_compose = server.compose_managed_embedding_service

    def compose(resolved: Any, **kwargs: Any) -> Any:
        composition = real_compose(resolved, backend_factory=BackendDouble(), **kwargs)
        compositions.append(composition)
        events.append("composition")
        return composition

    def bootstrap_double(settings: Any, **kwargs: Any) -> Any:
        assert kwargs["policy"].enabled is False
        events.append("artifact-double")
        return SimpleNamespace(manifest_sha256="0" * 64, downloaded=False)

    class ServerDouble:
        should_exit = False

        def __init__(self, config: uvicorn.Config) -> None:
            assert config.loaded is False
            events.append("config-no-bind")

        async def serve(self) -> None:
            events.append("serve-no-bind")

    real_serve = server.serve_managed_embedding_service

    def serve_double(resolved: Any) -> None:
        def no_bind(app: Any, **kwargs: Any) -> None:
            config = uvicorn.Config(app, **kwargs)
            assert config.loaded is False
            events.append("config-no-bind")

        try:
            real_serve(resolved, run_server=no_bind)
        finally:
            for composition in compositions:
                asyncio.run(composition.service.close())

    security = InboundSecurity("service", scratch / "dummy-cert.pem", scratch / "dummy-key.pem")
    with (
        patch.object(sys, "prefix", str(scratch / prefix)),
        patch.object(server, "load_inbound_security", return_value=security),
        patch.object(server, "compose_managed_embedding_service", compose),
        patch.object(server, "load_embeddinggemma2_prompts", prompt_double),
        patch.object(artifacts, "load_embeddinggemma2_prompts", prompt_double),
        patch.object(artifacts, "bootstrap_embeddinggemma2_snapshot", bootstrap_double),
        patch.object(qwen_artifacts, "bootstrap_qwen3_embedding_snapshot", bootstrap_double),
        patch.object(server, "serve_managed_embedding_service", serve_double),
        patch.object(uvicorn, "Server", ServerDouble),
        patch.dict(
            sys.modules,
            {"torch": SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))},
        ),
    ):
        arguments = ["--project-root", str(scratch), "--config", str(profile)]
        assert cli.main(["embedding-bootstrap", *arguments]) == 0
        if mode == "embedding":
            assert cli.main(["embedding-serve", *arguments]) == 0
        else:
            run = scratch / "runs/r3-e3/probe"
            output = run / "variant"
            output.mkdir(parents=True)
            frozen_inputs = {}
            for selected_family, relative in runner.embedding_manifest_inputs().items():
                data = (root / relative).read_bytes()
                staged = f"configs/evaluation/{selected_family}-manifest.local.json"
                (scratch / staged).write_bytes(data)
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
                    "config_path": profile.relative_to(scratch).as_posix(),
                    "sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
                },
            )
            runner.write_json(run / "tracked-inputs.json", frozen_inputs)
            runner.write_json(
                run / "source.json",
                {
                    "files": runner.source_hashes(root),
                    "script_sha256": hashlib.sha256(
                        (root / "scripts/r3_e3_compare_embeddings.py").read_bytes()
                    ).hexdigest(),
                },
            )
            asyncio.run(
                runner.child(
                    argparse.Namespace(
                        root=scratch,
                        source=root,
                        profile=profile,
                        output=output,
                        run=run,
                        arm="titled" if mode == "child-titled" else "baseline",
                        stop=owned.run / "stop",
                        poll=0.001,
                    )
                )
            )
            assert json.loads((output / "child-lifecycle.json").read_text())["closed"] is True
    assert "artifact-double" in events and "composition" in events and "config-no-bind" in events
    assert all(composition.service.snapshot().closed for composition in compositions)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    allowed = install_blocker(root, args.profile)
    import image_correction

    assert (
        Path(image_correction.__file__).resolve().parent.parent
        == Path(os.environ["PYTHONPATH"]).resolve()
    )
    if args.profile in {"gemma", "embedding"}:
        embedding_probe(
            root,
            args.scratch,
            args.mode,
            "embeddinggemma2" if args.profile == "gemma" else "qwen3_embedding",
        )
    else:
        cli = load_cli()

        class AdmissionReachedError(Exception):
            """Labelled stop before settings, credentials, runtime or listener access."""

        def stop(*values: Any, **kwargs: Any) -> Any:
            raise AdmissionReachedError

        command = [args.mode, "--project-root", str(args.scratch), "--config", "configs/dummy.yaml"]
        if args.mode == "editor-serve":
            command.extend(["--service-id", "project_editor_v1"])
        with patch.object(cli, "load_service_settings", stop):
            try:
                cli.main(command)
            except AdmissionReachedError:
                pass
            else:
                raise AssertionError("Real handler did not reach settings admission")
    print(
        json.dumps(
            {"profile": args.profile, "mode": args.mode, "allowed": sorted(allowed), "status": "ok"}
        )
    )


if __name__ == "__main__":
    main()
