"""Local and Claude entry points import with the OpenAI transport unavailable."""

from __future__ import annotations

import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

IMPORT_TIMEOUT_SECONDS = 60
SOURCE = Path(__file__).resolve().parents[2] / "src"
MODULES = (
    "audit_provider_clients",
    "audit_receipt",
    "audit_service",
    "auto_reference_negation_judge",
    "auto_reference_stage",
    "cli",
    "config",
    "correction_gate",
    "correction_production",
    "flux2_private_http",
    "gemini_reference_smoke",
    "generation_pipeline",
    "generation_pipeline_runtime",
    "generation_untrusted_keywords",
    "image_generation_client",
    "images_edit_served_evidence",
    "model_text_reader",
    "openai_planner_schema",
    "openai_vlm_ledger",
    "openai_vlm_settings",
    "prompt_enhancement",
    "qwen21_qualification",
    "reader_judges",
    "requirement_runtime",
    "route_a_provider",
    "verification_contracts",
    "verifier_attestation",
    "vlm_backends",
    "vlm_providers",
    "vlm_selection",
)


def test_imports_without_openai_transport() -> None:
    completed = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve())],
        env={**os.environ, "PYTHONPATH": str(SOURCE), "PYTHONNOUSERSITE": "1"},
        capture_output=True,
        text=True,
        timeout=IMPORT_TIMEOUT_SECONDS,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


if __name__ == "__main__":
    with patch.dict(sys.modules, {"openai": None, "httpx2": None}):
        package = import_module("image_correction")
        origin = package.__file__
        assert origin is not None and Path(origin).resolve().is_relative_to(SOURCE)
        for name in MODULES:
            import_module(f"image_correction.{name}")
        try:
            import_module("image_correction.openai_vlm_provider")
        except ModuleNotFoundError as error:
            assert error.name in {"openai", "httpx2"}
        else:
            raise AssertionError("OpenAI transport unexpectedly imported with its SDKs blocked")
