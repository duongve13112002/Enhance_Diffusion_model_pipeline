"""T-VLM-GAPS-1A fix round 1 (B-F2): the new provider-neutral modules never need the Gemini SDK.

Bug class: a module-level import of a Gemini transport module (which imports ``google.genai``)
in a module every profile imports, so a host installed without ``requirements-editor.txt``
(``docs/dependencies-and-environments.md``: an absent SDK is the setup refusal
``vlm_gemini_sdk_unavailable``) fails at import even with every provider ``local``.

Fail-closed allowlist invariant: with every ``google.*`` import refused, each module below still
imports. The Gemini modules themselves (``gemini_*``) are the only ones allowed to need the SDK, and
they are imported lazily at the point of use. ``requirement_runtime`` already imports the SDK at the
base commit (``gemini_flash_lite_planner``) and is out of this invariant.

CPU only: a subprocess with a refusing import hook; nothing is imported from the network.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import image_correction

SDK_FREE_MODULES = (
    "image_correction.auto_reference_access",
    "image_correction.auto_reference_audit",
    "image_correction.auto_reference_evidence",
    "image_correction.auto_reference_judge_receipt",
    "image_correction.auto_reference_negation_judge",
    "image_correction.auto_reference_stage",
    "image_correction.capture_directory_guard",
    "image_correction.config",
    "image_correction.count_qualification",
    "image_correction.count_route_reading",
    "image_correction.count_source_counter",
    "image_correction.gemini_vlm_settings",
    "image_correction.planner_failure_capture",
    "image_correction.prompt_enhancement",
    "image_correction.reference_judge_providers",
)

HOOK = """
import importlib, importlib.abc, sys

class Refuse(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "google" or name.startswith("google."):
            raise ModuleNotFoundError("refused: " + name)

sys.meta_path.insert(0, Refuse())
failed = []
for name in sys.argv[1:]:
    try:
        importlib.import_module(name)
    except Exception as error:
        failed.append(name + ": " + repr(error)[:160])
print("\\n".join(failed))
sys.exit(1 if failed else 0)
"""


def run_without_sdk(modules: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    source = Path(image_correction.__file__).resolve().parent.parent
    return subprocess.run(
        [sys.executable, "-B", "-c", HOOK, *modules],
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
        env={**os.environ, "PYTHONPATH": str(source), "PYTHONNOUSERSITE": "1"},
    )


@pytest.mark.parametrize("module", SDK_FREE_MODULES)
def test_a_provider_neutral_module_imports_with_the_gemini_sdk_absent(module: str) -> None:
    done = run_without_sdk((module,))

    assert done.returncode == 0, done.stdout + done.stderr


def test_the_probe_does_detect_a_module_that_needs_the_sdk() -> None:
    # Guards the guard: the Gemini provider module imports the SDK at module level, so the
    # refusing hook must see it fail; otherwise the checks above prove nothing.
    done = run_without_sdk(("image_correction.gemini_vlm_provider",))

    assert done.returncode == 1 and "refused: google" in done.stdout
