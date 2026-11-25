"""Production startup functions with labelled listener/model doubles, fresh Torch state."""

from __future__ import annotations

import atexit
import faulthandler
import io
import json
import os
import sys
from contextlib import nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import image_correction
from image_correction import resources as r
from image_correction.config import RuntimeSettings, load_runtime_settings

faulthandler.enable()
ROOT = Path(__file__).resolve().parents[2]
assert (
    Path(image_correction.__file__).resolve().parent
    == (Path(os.environ["PYTHONPATH"]) / "image_correction").resolve()
)
sys.path.insert(0, str(ROOT / "tests/unit"))
sys.path.insert(0, str(ROOT))
# The script directory, not the cwd, is sys.path[0]: the repository root must precede this import.
from tests.support.qualification import TEST_QUALIFICATION  # noqa: E402


def remove_owned_tree(path):
    assert not path.is_symlink() and not path.is_junction()
    if path.is_dir():
        for child in path.iterdir():
            remove_owned_tree(child)
        path.rmdir()
    else:
        path.unlink()


def owned_model_fixture():
    # Empty directories/tiny dummy bytes only; no loader can consume these fixtures.
    path = ROOT / "models" / ("precision-probe-" + uuid4().hex)
    path.mkdir(parents=True)
    atexit.register(remove_owned_tree, path)
    return path


entrypoint, value = sys.argv[1:3]
policy = value == "true"
observed = {}
calls = 0


def compute():
    global calls
    import torch

    before = r._precision_snapshot(torch)
    with r.torch_tf32_scope(torch, policy) as evidence:
        observed.update(precision_owner=r.torch_precision_ownership(torch, policy), tf32=evidence)
    assert r._precision_snapshot(torch) == before
    calls += 1


# The embedding hosts read the standalone ``embedding`` section (svcres B1, decision 364); the
# knowledge listener owns no model and no torch policy, so it has no entry here.
EMBEDDING_PROFILE = ROOT / "configs/services/embedding.example.yaml"

if entrypoint in ("embedding_server", "cli"):
    resolved = load_runtime_settings(EMBEDDING_PROFILE, ROOT)
    raw = resolved.settings.model_dump(mode="python")
    raw["embedding"]["engine"]["allow_tf32"] = policy
    resolved = replace(resolved, settings=RuntimeSettings.model_validate(raw))
    if entrypoint == "cli":
        from image_correction import cli

        cli.load_runtime_settings = lambda *args: resolved

        def handler(args):
            compute()
            return 0

        cli._embedding_live_smoke = handler

        def start():
            return cli.main(
                [
                    "embedding-live-smoke",
                    "--project-root",
                    str(ROOT),
                    "--config",
                    str(EMBEDDING_PROFILE),
                    "--output-dir",
                    "runs/test-owned",
                    "--confirm-live",
                ]
            )

        assert start() == 0
    else:
        from image_correction import host_service_set

        host_service_set.validate_host_service_set = lambda *args: (
            None
        )  # Labelled host-coordination double.

        def listener(*args, **kwargs):
            compute()

        security = SimpleNamespace(uvicorn_kwargs=lambda: {})  # No real credential/TLS reads.
        from image_correction import embedding_server as server
        from image_correction.knowledge_runtime import assemble_embedding_service_settings

        _, embedding_api = assemble_embedding_service_settings(resolved)
        from image_correction.service_drain import DrainController

        # The real composition dataclass, so a field added to it fails here at construction
        # instead of as an AttributeError in the entrypoint. declaration=None: the double
        # holds no gpu-lease/2 declaration to retract. The drain is a real controller (the
        # listener double never serves, so its deadline is never used).
        server.compose_managed_embedding_service = lambda *args: server.ManagedEmbeddingComposition(
            app=None,
            service=None,  # type: ignore[arg-type]  # Never reached: the listener is a double.
            api_settings=embedding_api,
            security=security,  # type: ignore[arg-type]  # Only uvicorn_kwargs() is read.
            declaration=None,
            drain=DrainController(deadline_seconds=1),
            # Labelled double: the committed profile preloads at start-up (R-261); this probe
            # checks TF32 baseline ownership, so no real library import runs here.
            preload_libraries=lambda: None,
        )
        server.run_listener = listener

        def start():
            return server.serve_managed_embedding_service(resolved)

        start()
    if sys.argv[3:] == ["second"]:
        raw["embedding"]["engine"]["allow_tf32"] = not policy
        resolved = replace(resolved, settings=RuntimeSettings.model_validate(raw))
        if entrypoint == "cli":
            assert start() == 2
        else:
            try:
                start()
            except r.TorchPrecisionError as error:
                assert error.code == "unsupported_precision_baseline"
            else:
                raise AssertionError("second hosted policy reached model callback")
        assert calls == 1
elif entrypoint == "sam3_worker":
    # The original interpreter/project/source guards run; no worktree workaround.
    from image_correction import sam3_adapter
    from image_correction import sam3_worker as worker
    from image_correction.sam3_contracts import SamProvenance, SamQueryResult, SamResponse
    from image_correction.sam3_worker_protocol import batch_payload, encode_frame
    from tests.unit.test_sam3_worker import launch_config, work_item

    launch = launch_config(ROOT)
    launch["adapter"]["allow_tf32"] = policy

    class AdapterDouble:
        def __init__(self, config):
            self.config = config

        def load(self):
            compute()

        def process_batch(self, items):
            return tuple(
                SamResponse(
                    request_id=item.request.request_id,
                    image_id=item.request.image_id,
                    provenance=SamProvenance(
                        model_revision=self.config.model_revision,
                        transformers_version=self.config.transformers_version,
                        device="cpu",
                        dtype="float32",
                        tf32=r.configured_tf32(policy),
                    ),
                    results=tuple(
                        SamQueryResult(query_id=query.query_id, status="resource_limited")
                        for query in item.request.queries
                    ),
                )
                for item in items
            )

        def unload(self):
            observed["unloaded"] = True

    sam3_adapter.Sam3Adapter = AdapterDouble
    sys.argv = [
        "sam3-worker",
        "--parent-pid",
        str(os.getppid()),
        "--generation",
        "1",
        "--launch",
        json.dumps(launch),
    ]
    sys.stdin = SimpleNamespace(
        buffer=io.BytesIO(encode_frame(batch_payload((work_item(),), 1), 4096))
    )
    os.dup2 = lambda *args: (
        None
    )  # Keep final JSON on stdout; the wire remains a real duplicated fd.
    assert worker.main() == 0
elif entrypoint == "editor_worker":
    from image_correction import editor_worker as worker
    from image_correction.editor_worker_protocol import batch_payload, encode_frame
    from tests.unit.test_local_editor import backend_config, failed_result, make_request

    backend = asdict(
        backend_config(
            owned_model_fixture(),
            project_root=ROOT,
            allow_tf32=policy,
            weights_variant="fp16",
            artifact_manifest_path="configs/test-owned.json",
            artifact_manifest_sha256="0" * 64,
            device="cpu",
            dtype="float32",
            gpu_id=None,
            enable_model_cpu_offload=False,
        )
    )
    backend["project_root"] = str(ROOT)
    backend["snapshot_path"] = str(backend["snapshot_path"])
    launch = {
        "project_root": str(ROOT),
        "backend_id": "sdxl_inpaint",
        "backend": backend,
        "max_image_bytes": 1000000,
        "max_request_body_bytes": 2000000,
        "max_frame_bytes": 4000000,
        "max_output_bytes": 1000000,
        "max_batch_size": 1,
        "startup_timeout_seconds": 30.0,
        "request_timeout_seconds": 45.0,
        "memory_poll_seconds": 0.2,
        "shutdown_seconds": 30.0,
        "kill_seconds": 30.0,
        "cpu_threads": 1,
        "max_process_rss_bytes": 1 << 30,
        "persistent": False,
    }

    class BackendDouble:
        def __init__(self, config):
            self.config = config

        def load(self):
            compute()

        def unload(self):
            observed["unloaded"] = True

    class RegistryDouble:
        def register(self, backend):
            self.backend = backend

        def edit_batch(self, requests):
            return tuple(failed_result(item.request, "test_model_not_loaded") for item in requests)

        def unload(self):
            self.backend.unload()

    # These classes are imported inside the real generation function.
    import image_correction.local_editor as local

    local.SdxlDiffusersBackend = BackendDouble
    local.EditorBackendRegistry = RegistryDouble
    sys.argv = [
        "editor-worker",
        "--parent-pid",
        str(os.getppid()),
        "--generation",
        "1",
        "--launch",
        json.dumps(launch),
    ]
    sys.stdin = SimpleNamespace(
        buffer=io.BytesIO(encode_frame(batch_payload((make_request(),), 1), 4000000))
    )
    os.dup2 = lambda *args: None
    assert worker.main() == 0
    assert observed["unloaded"]
elif entrypoint == "embedding_live_smoke":
    import asyncio

    from image_correction import embedding_live_smoke as smoke

    resolved = load_runtime_settings(EMBEDDING_PROFILE, ROOT)
    raw = resolved.settings.model_dump(mode="python")
    raw["embedding"]["engine"]["allow_tf32"] = policy
    resolved = replace(resolved, settings=RuntimeSettings.model_validate(raw))

    def no_model_artifact(settings):
        compute()
        raise ValueError("test-owned stop after verified startup, before artifact/model access")

    try:
        asyncio.run(
            smoke.run_managed_embedding_live_smoke(
                resolved, output_directory="runs/test-owned", artifact_verifier=no_model_artifact
            )
        )
    except smoke.EmbeddingLiveSmokeError:
        assert observed  # The real startup ran before the labelled artifact stop.
elif entrypoint in {
    "editor_server",
    "editor_qualification",
    "flux2_qualification",
    "qwen21_qualification",
}:
    import image_correction.editor_service as service
    from image_correction import (
        editor_smoke,
        flux2_smoke,
        managed_service_server,
        qwen21_qualification,
    )

    profile = {
        "editor_server": "dev.yaml",
        "editor_qualification": "dev.yaml",
        "flux2_qualification": "flux2-klein-native-mask.example.yaml",
        "qwen21_qualification": "qwen-image-2-1.example.yaml",
    }[entrypoint]
    resolved = load_runtime_settings(ROOT / "configs" / profile, ROOT)
    raw = resolved.settings.model_dump(mode="python")
    raw["editor"]["local"]["allow_tf32"] = policy
    for local in raw["editor"]["local_services"].values():
        local["allow_tf32"] = policy
    resolved = replace(resolved, settings=RuntimeSettings.model_validate(raw))

    class StopBeforeModelsError(Exception):
        pass

    def stop(*args, **kwargs):
        compute()
        raise StopBeforeModelsError

    try:
        if entrypoint == "editor_server":
            managed_service_server._inbound_security = stop
            managed_service_server.serve_editor_service(
                resolved, service_id=resolved.settings.editor.local.service.service_id
            )
        elif entrypoint == "editor_qualification":
            service.editor_resource_envelope_from_settings = stop
            if sys.argv[3:] == ["service"]:
                from image_correction import editor_concurrency_smoke

                editor_concurrency_smoke.editor_resource_envelope_from_settings = stop
                editor_concurrency_smoke.run_sdxl_editor_service_concurrency_smoke(
                    resolved, "runs/unread", "runs/unread"
                )
            else:
                editor_smoke.run_sdxl_editor_live_smoke(resolved, "runs/unread", "runs/unread")
        elif entrypoint == "flux2_qualification":
            service.editor_resource_envelope_from_settings = stop
            if sys.argv[3:] == ["service"]:
                from image_correction import flux2_service_concurrency_smoke

                flux2_service_concurrency_smoke.editor_resource_envelope_from_settings = stop
                flux2_service_concurrency_smoke.run_flux2_service_concurrency_qualification(
                    resolved, "runs/unread", "runs/unread"
                )
            else:
                flux2_smoke.run_flux2_live_qualification(
                    resolved, "runs/unread", "runs/unread", prompt="test startup"
                )
        else:
            qwen21_qualification.qualification_environment = lambda *args: nullcontext()
            if sys.argv[3:] == ["service"]:
                qwen21_qualification._run_service_qualification = stop
                qwen21_qualification.run_qwen21_service_concurrency_qualification(
                    resolved, "runs/unread", "runs/unread", prompts=("test", "test"), seeds=(1, 2)
                )
            elif sys.argv[3:] == ["http"]:
                qwen21_qualification._run_http_qualification = stop
                route_id = next(iter(resolved.settings.editor.local_services))
                qwen21_qualification.run_qwen21_http_qualification(
                    resolved,
                    config_path=ROOT / "configs" / profile,
                    route_id=route_id,
                    prompt="test",
                    reference_prompt=None,
                    seed_a=1,
                    seed_b=2,
                )
            else:
                qwen21_qualification._run_live_qualification = stop
                qwen21_qualification.run_qwen21_live_qualification(
                    resolved, "runs/unread", "runs/unread", prompt="test startup", seed=1
                )
    except StopBeforeModelsError:
        assert calls == 1
elif entrypoint in {"editor_smoke", "flux2_smoke"}:
    # Real environment and path guards run. Only runtime/model callbacks are doubles.
    from PIL import Image

    from image_correction import editor_smoke, flux2_smoke
    from tests.config_factories import make_flux2_backend_config
    from tests.unit.test_local_editor import backend_config

    output = ROOT / "runs" / ("precision-startup-" + uuid4().hex)
    output.mkdir(parents=True)
    try:
        source = output / "source.png"
        Image.new("RGB", (64, 64)).save(source)
        launch = output / "launch.json"
        if entrypoint == "editor_smoke":
            backend = backend_config(
                owned_model_fixture(),
                project_root=ROOT,
                allow_tf32=policy,
                weights_variant="fp16",
                artifact_manifest_path="configs/test-owned.json",
                artifact_manifest_sha256="0" * 64,
                device="cuda",
                dtype="float32",
            )
            masks = editor_smoke._write_masks(output, 64, 64)
            plan = editor_smoke.SdxlQualificationPlan(
                project_root=ROOT,
                output_directory=output,
                source_path=source,
                source_sha256=editor_smoke._sha256(source.read_bytes()),
                masks=masks,
                prompt="test startup",
                backend=backend,
                timeout_seconds=30.0,
                qualification=TEST_QUALIFICATION,
            )
            editor_smoke._write_new_json(launch, editor_smoke._launch_payload(plan))

            def stop(config):
                compute()
                raise ValueError("labelled stop before runtime/model load")

            editor_smoke._initialize_qualification_backend = stop
            assert editor_smoke._run_child(launch, os.getppid()) == 1
        else:
            model_root = owned_model_fixture()
            components = model_root / "components"
            components.mkdir()
            transformer = model_root / "transformer.gguf"
            text_encoder = model_root / "text.gguf"
            transformer.write_bytes(b"labelled fixture, never loaded")
            text_encoder.write_bytes(b"labelled fixture, never loaded")
            backend = make_flux2_backend_config(
                project_root=ROOT,
                component_snapshot_path=components,
                transformer_gguf_path=transformer,
                text_encoder_gguf_path=text_encoder,
                device="cuda",
                dtype="float32",
                allow_tf32=policy,
                gpu_id=0,
                source_min_side=64,
                source_max_side=1024,
                source_max_pixels=1_048_576,
                source_size_multiple=16,
                inference_steps=4,
                guidance_scale=8.0,
                strength=0.99,
                max_output_bytes=16_777_216,
                enable_vae_tiling=True,
                enable_vae_slicing=True,
                prefetch=True,
                cache_to_ram=False,
                vram_budget_bytes=5 << 28,
                vram_reserve_bytes=1 << 28,
                ram_budget_bytes=4 << 30,
                prompt_max_tokens=512,
            )
            masks = flux2_smoke._write_masks(output, 64, 64)
            plan = flux2_smoke.Flux2QualificationPlan(
                project_root=ROOT,
                output_directory=output,
                source_path=source,
                source_sha256=flux2_smoke._sha256(source.read_bytes()),
                masks=masks,
                prompt="test startup",
                backend=backend,
                timeout_seconds=30.0,
                qualification=TEST_QUALIFICATION,
            )
            flux2_smoke._write_new_json(launch, flux2_smoke._launch_payload(plan, ("empty",)))

            class NoModel:
                def __init__(self, config):
                    pass

                def unload(self):
                    pass

            def stop(config):
                compute()
                raise ValueError("labelled stop before runtime/model load")

            flux2_smoke.Flux2KleinNativeMaskBackend = NoModel
            flux2_smoke._runtime_identity = stop
            assert flux2_smoke._run_child(launch, os.getppid()) == 1
    finally:
        # Only this test-created flat directory: refuse replacement/link cleanup.
        assert not output.is_symlink() and not output.is_junction()
        for path in output.iterdir():
            assert path.is_file() and not path.is_symlink() and not path.is_junction()
            path.unlink()
        output.rmdir()
else:
    raise AssertionError(entrypoint)
assert observed["tf32"] == r.configured_tf32(policy)
assert observed["precision_owner"]["entrypoint"] == entrypoint
print("\n" + json.dumps({"entrypoint": entrypoint, "policy": policy, "ok": True}))
