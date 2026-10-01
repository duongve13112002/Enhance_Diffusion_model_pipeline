"""Copied-source mutations prove that Qwen preflight gates are exercised."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.artifact_presence import artifact_absent

ROOT = Path(__file__).resolve().parents[2]
_PROCESSOR = ROOT / "models/editors/qwen-image-2.1/official/processor"

# Every mutant is killed by a preflight test that needs the approved processor bytes. A clean
# CI checkout lacks that ignored model directory, so skip only when nothing is there; a
# malformed entry still reaches the child preflight tests and fails.
pytestmark = pytest.mark.skipif(
    artifact_absent(_PROCESSOR),
    reason=f"approved Qwen processor is absent: {_PROCESSOR.relative_to(ROOT).as_posix()}",
)
SELECTION = "tests/unit/test_qwen_prompt_preflight.py::"

MUTATIONS = (
    (
        "review_wiring",
        "correction_production.py",
        "pre_review_check=pre_review_check if flux_budget_routes or qwen_budget_routes else None,",
        "pre_review_check=pre_review_check if flux_budget_routes else None,",
        "test_production_composition_wires_qwen_review_guard",
    ),
    (
        "registration",
        "correction_production.py",
        "if authorization.service_id in self.qwen_budget_routes and not _qwen_route_budget_fits(",
        "if False and not _qwen_route_budget_fits(",
        "test_selected_registration_and_import_refuse_before_registry",
    ),
    (
        "import",
        "correction_production.py",
        "and authorization.service_id in qwen_budget_routes",
        "and False",
        "test_selected_registration_and_import_refuse_before_registry",
    ),
    (
        "client_predispatch",
        "openai_images_editor.py",
        "if self._config.requires_prompt_token_guard:",
        (
            "if self._config.requires_prompt_token_guard and "
            'self._config.model_variant != "qwen-image-2.1":'
        ),
        "test_final_client_preflight_refuses_before_provider",
    ),
    (
        "model_runtime_mapping",
        "qwen_prompt_contract.py",
        "if model != QWEN_PROMPT_MODEL_ID or runtime_revision != QWEN_PROMPT_RUNTIME_REVISION:",
        "if False:",
        "test_descriptor_omission_and_managed_override_validation",
    ),
    (
        "condition_frames",
        "qwen_prompt_tokens.py",
        "frames += max(condition_width // _VAE_SCALE, condition_height // _VAE_SCALE)",
        "frames += 0",
        "test_real_processor_positive_position_boundary",
    ),
)


def test_copied_source_controls_pass_with_asserted_origins(project_tmp: Path) -> None:
    source = project_tmp / "control" / "src"
    shutil.copytree(ROOT / "src", source, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=str(source),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        QWEN_EXPECTED_SOURCE_ROOT=str(source / "image_correction"),
        TMP=str(project_tmp),
        TEMP=str(project_tmp),
        TMPDIR=str(project_tmp),
        HF_HOME=str(project_tmp / "hf-cache"),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        DIFFUSERS_OFFLINE="1",
    )
    selection = sorted({SELECTION + item[4] for item in MUTATIONS})
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            f"pythonpath={source}",
            *selection,
            "-q",
            f"--basetemp={project_tmp / 'pytest'}",
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0 and "5 passed" in output, output[-2500:]


@pytest.mark.parametrize("name,module,original,replacement,test_name", MUTATIONS)
def test_copied_source_mutation_is_killed(
    name: str,
    module: str,
    original: str,
    replacement: str,
    test_name: str,
    project_tmp: Path,
) -> None:
    copy = project_tmp / "mutation"
    source = copy / "src"
    shutil.copytree(ROOT / "src", source, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    target = source / "image_correction" / module
    text = target.read_text(encoding="utf-8")
    assert text.count(original) == 1, name
    target.write_text(text.replace(original, replacement, 1), encoding="utf-8")
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=str(source),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        QWEN_EXPECTED_SOURCE_ROOT=str(source / "image_correction"),
        TMP=str(project_tmp),
        TEMP=str(project_tmp),
        TMPDIR=str(project_tmp),
        HF_HOME=str(project_tmp / "hf-cache"),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        DIFFUSERS_OFFLINE="1",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            f"pythonpath={source}",
            SELECTION + test_name,
            "-q",
            f"--basetemp={project_tmp / 'pytest'}",
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0 and "1 failed" in output, (name, output[-2500:])
    assert "ModuleNotFoundError" not in output and "ERROR collecting" not in output, name
