"""Fresh CPU entrypoint checks; model callbacks are labelled stopping doubles."""

from __future__ import annotations

import faulthandler
import json
import os
import shutil
import sys
from dataclasses import asdict, replace
from pathlib import Path

import torch
from PIL import Image

import image_correction
from image_correction import resources as r

faulthandler.enable()
ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve() == ROOT / "src/image_correction/__init__.py"
sys.path[:0] = [str(ROOT), str(ROOT / "tests/unit")]
case, raw_policy = sys.argv[1:3]
policy = raw_policy == "true"


class StopBeforeModelsError(Exception):
    pass


def check_startup():
    before = r._precision_snapshot(torch)
    with r.torch_tf32_scope(torch, policy) as flags:
        assert flags == r.configured_tf32(policy)
        marker = r.torch_precision_ownership(torch, policy)
        assert marker["entrypoint"] == case
        assert marker["process_id"] == os.getpid()
    assert r._precision_snapshot(torch) == before
    raise StopBeforeModelsError


if case == "sam3_parity":
    from image_correction import sam3_parity as parity
    from image_correction.config import (
        VerificationSettings,
        resolve_runtime_settings,
    )
    from tests.config_factories import (
        make_runtime_settings,
        managed_segmentation_settings,
        verification_settings,
    )

    segmentation = managed_segmentation_settings()
    segmentation = type(segmentation).model_validate(
        {**segmentation.model_dump(mode="python"), "allow_tf32": policy}
    )
    settings = make_runtime_settings(
        profile="precision-followup",
        segmentation=segmentation,
        verification=VerificationSettings.model_validate(verification_settings("trust_all")),
    )
    resolved = resolve_runtime_settings(settings, ROOT)
    output = ROOT / ".tmp" / "precision-probe" / ("parity-" + str(os.getpid()))
    # The real startup precedes path access and every adapter construction.
    original = parity.resolve_project_path
    parity.resolve_project_path = lambda *args, **kwargs: check_startup()
    parity.load_runtime_settings = lambda *args: resolved
    # Labelled venv-location guard double; policy still comes from validated settings.
    sys.prefix = str(ROOT / ".venv")
    try:
        parity.main(
            [
                "--project-root",
                str(ROOT),
                "--config",
                "configs/dev.yaml",
                "--fixture",
                "runs/unread",
                "--output-dir",
                str(output),
            ]
        )
    except StopBeforeModelsError:
        pass
    else:
        raise AssertionError("entrypoint did not reach startup")
    finally:
        parity.resolve_project_path = original
elif case == "flux2_reference_smoke":
    from image_correction import flux2_reference_smoke as reference
    from tests.unit.test_flux2_smoke import _backend

    # This tiny project and its fixtures are test-owned; no real artifacts are read.
    # Project-local scratch, removed after the probe (CLAUDE.md s6, decision 109).
    scratch = ROOT / ".tmp" / "precision-probe" / ("reference-" + str(os.getpid()))
    try:
        config = replace(
            _backend(scratch),
            allow_tf32=policy,
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=2,
        )
        root = config.project_root
        output = root / "runs/probe"
        output.mkdir(parents=True)
        source = output / "source.png"
        Image.new("RGB", (64, 64)).save(source)
        entry = reference._input_image(root, source, 100_000, 4_096)
        backend = asdict(config)
        for name, value in backend.items():
            if isinstance(value, Path):
                backend[name] = str(value)
        launch = output / "launch.json"
        launch.write_text(
            json.dumps(
                {
                    "root": str(root),
                    "output": str(output),
                    "backend": backend,
                    "case": "a",
                    "reference_order": ["a"],
                    "source": entry,
                    "references": {"a": entry, "b": entry},
                    "prompt": "labelled CPU startup test",
                    "seed": 1,
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        # Labelled venv-location double for this scratch project. All other guards run.
        sys.prefix = str(root / ".venv")
        reference.Flux2KleinNativeMaskBackend = lambda config: check_startup()
        assert reference._child(launch, os.getppid()) == 1
        failure = json.loads((output / "child-a-failure.json").read_text(encoding="utf-8"))
        assert failure["error_type"] == "StopBeforeModelsError", failure
    finally:
        # shutil.rmtree does not follow links or junctions on Python 3.12.
        shutil.rmtree(scratch, ignore_errors=True)
elif case == "poisoned":
    r.initialize_owned_torch_precision((True,), "cli", torch=torch)
    try:
        with r.torch_tf32_scope(torch, True):
            # A same-policy legacy write changes independent highest -> high.
            torch.backends.cuda.matmul.allow_tf32 = True
    except RuntimeError:
        pass
    else:
        raise AssertionError("exact restoration failure was accepted")
    assert r._TF32_POISONED and r._TF32_USERS == 0 and not r._TF32_LEASES
    for action in ("scope", "startup"):
        try:
            if action == "scope":
                with r.torch_tf32_scope(torch, True):
                    raise AssertionError("poisoned scope entered")
            else:
                r.initialize_owned_torch_precision((True,), "cli", torch=torch)
        except r.TorchPrecisionError as error:
            assert error.code == "unsupported_precision_baseline"
        else:
            raise AssertionError("poisoned startup admitted")
else:
    raise AssertionError(case)
print(json.dumps({"ok": True, "case": case, "policy": policy}))
