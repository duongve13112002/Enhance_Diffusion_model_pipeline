"""CPU tests of the Vast.ai shell kit, host profiles and artifact manifests.

Evidence class: ``unit`` / ``contract``. Scripts run only with ``--dry-run`` (every command is
printed, nothing is installed, downloaded or started); no GPU, network or credential is used.
Syntax and dry-run tests are skipped when no usable bash exists on the machine.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

import image_correction
from image_correction import vast_host
from image_correction.model_artifacts import load_artifact_manifest
from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")

SCRIPT_DIR = ROOT / "scripts/vast"
SCRIPTS = sorted(SCRIPT_DIR.glob("*.sh"))
ENTRY_SCRIPTS = [
    "bootstrap.sh",
    "run_plan.sh",
    "serve_sglang.sh",
    "serve_vllm.sh",
    "serve_vlm.sh",
    "serve_vlm_runtime.sh",
    "make_bundle.sh",
    "unpack_bundle.sh",
]
HOST_PROFILES = [ROOT / "configs/vast/l40s-host.json", ROOT / "configs/vast/rtx5090-host.json"]
EXTERNAL_MANIFESTS = [
    "configs/artifacts/external-qwen-image-2.1-diffusers-"
    "b3179ad355be050328e483a9dfdd9e60cd62adfa.json",
    "configs/artifacts/external-flux2-klein-4b-diffusers-"
    "e7b7dc27f91deacad38e78976d1f2b499d76a294.json",
]


def _find_bash() -> str | None:
    if sys.platform == "win32":
        git_bash = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git/bin/bash.exe"
        candidates = [str(git_bash)] if git_bash.is_file() else []
    else:
        found = shutil.which("bash")
        candidates = [found] if found else []
    for candidate in candidates:
        try:
            done = subprocess.run(
                [candidate, "-c", "exit 0"], capture_output=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return candidate
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no usable bash on this machine")


def _text(name: str) -> str:
    return (SCRIPT_DIR / name).read_text(encoding="utf-8")


def _profile_json(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# --------------------------------------------------------------------------------------
# Script hygiene (no bash needed)
# --------------------------------------------------------------------------------------


def test_script_set_is_the_documented_kit() -> None:
    names = {path.name for path in SCRIPTS}
    # with_source_digest.sh is a command wrapper used by the requal-*-images-edit steps (Batch C);
    # run_flow.sh starts the listeners of one flow around its driver (Batch F, tested in
    # test_vast_flow_profile.py).
    assert names == {
        *ENTRY_SCRIPTS,
        "common.sh",
        "serve_common.sh",
        "with_source_digest.sh",
        "run_flow.sh",
    }


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_scripts_are_lf_only_and_start_with_the_bash_shebang(script: Path) -> None:
    data = script.read_bytes()
    assert b"\r" not in data
    assert data.startswith(b"#!/usr/bin/env bash\n")
    assert data.endswith(b"\n")


@pytest.mark.parametrize("name", ENTRY_SCRIPTS)
def test_entry_scripts_fail_fast_and_support_a_dry_run(name: str) -> None:
    text = _text(name)
    assert "set -euo pipefail" in text
    if name not in {"serve_sglang.sh", "serve_vllm.sh", "serve_vlm.sh"}:
        assert "--dry-run" in text
    assert 'source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/' in text


def test_gitattributes_forces_lf_for_shell_scripts() -> None:
    lines = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "*.sh text eol=lf" in lines


def test_every_shell_script_in_the_repository_resolves_to_lf_and_is_lf_on_disk() -> None:
    # The host runs these under bash: one CRLF byte breaks a shebang or a here-document.
    scripts = sorted(
        path
        for base in (ROOT / "scripts", ROOT / "tools", ROOT / "tests")
        if base.is_dir()
        for path in base.rglob("*.sh")
    )
    assert scripts, "no shell script found"
    relative = [path.relative_to(ROOT).as_posix() for path in scripts]
    attrs = subprocess.run(
        ["git", "-C", str(ROOT), "check-attr", "text", "eol", "--", *relative],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(attrs) == 2 * len(relative)
    for line in attrs:
        assert line.endswith(("text: set", "eol: lf")), line
    for path in scripts:
        assert b"\r" not in path.read_bytes(), path


def test_scripts_never_read_or_print_secret_files() -> None:
    reader = re.compile(r"\b(cat|head|tail|less|more|sha256sum|md5sum|base64|echo|grep)\b")
    for script in SCRIPTS:
        for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#") or ".secrets" not in stripped:
                continue
            if reader.search(stripped):
                raise AssertionError(f"{script.name}:{number} reads .secrets: {stripped}")
    # The HF token appears only in an existence test, an install -m 600 or an scp hint.
    for script in SCRIPTS:
        for line in script.read_text(encoding="utf-8").splitlines():
            if "huggingface.token" in line and not line.lstrip().startswith("#"):
                harmless = (
                    r"-f \"|store-token|vast_remote_session stage|requires_credentials|printf"
                    r"|warn |log |die |unpack_bundle|TOKEN_FILE="
                )
                assert re.search(harmless, line), line
    # The only .secrets content a script handles is the key it generates itself, mode 0600.
    assert "umask 077" in _text("serve_common.sh")
    assert 'rm -f "${ROOT}/${LC_KEY_REL}"' in _text("serve_common.sh")


def test_every_cache_and_temp_variable_stays_under_the_project_root() -> None:
    exports = re.findall(r"^  export (\w+)=\"([^\"]*)\"$", _text("common.sh"), flags=re.MULTILINE)
    rooted = {name: value for name, value in exports if "${ROOT}" in value}
    for name in (
        "PIP_CACHE_DIR",
        "HF_HOME",
        "XDG_CACHE_HOME",
        "TORCH_HOME",
        "TRITON_CACHE_DIR",
        "UV_CACHE_DIR",
        "UV_PYTHON_INSTALL_DIR",
        "CARGO_HOME",
        "HOME",
        "TMPDIR",
        "TEMP",
        "TMP",
        "CUDA_CACHE_PATH",
        "MPLCONFIGDIR",
    ):
        assert rooted.get(name, "").startswith("${ROOT}/"), name
    assert "nvcc" in _text("common.sh") and "CUDA_HOME" in _text("common.sh")


def test_pins_in_the_scripts_match_the_requirement_files_and_docs() -> None:
    common = _text("common.sh")

    def pin(name: str) -> str:
        match = re.search(rf'^{name}="([^"]+)"$', common, flags=re.MULTILINE)
        assert match, name
        return match.group(1)

    cu130 = (ROOT / "requirements-sam3-cu130.txt").read_text(encoding="utf-8")
    assert f"torch=={pin('TORCH_VERSION')}+cu130" in cu130
    assert f"torchvision=={pin('TORCHVISION_VERSION')}+cu130" in cu130
    assert pin("TORCH_INDEX_URL").endswith("/whl/cu130")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert f"pysqlite3=={pin('SQLITE_WHEEL_VERSION')};" in requirements
    docs = (ROOT / "docs/dependencies-and-environments.md").read_text(encoding="utf-8")
    assert pin("SQLITE_WHEEL_SHA256") in docs
    for name in ("UV_VERSION", "CMAKE_PIP_VERSION", "NINJA_PIP_VERSION"):
        assert re.fullmatch(r"\d+\.\d+\.\d+", pin(name))


def test_serving_runtime_installs_use_exact_pins_and_binary_wheels() -> None:
    for name in ("serve_sglang.sh", "serve_vllm.sh"):
        text = _text(name)
        logical = text.replace("\\\n", " ").splitlines()
        installs = [line for line in logical if "pip install" in line]
        assert installs, name
        for line in installs:
            assert 'run "${UV_BIN}" pip install' in line, line
            assert "--torch-backend" in line, line
            assert re.search(r"==(\d|\"?\$\{)", line), line
        for variable in re.findall(r"^[A-Z_]+_VERSION=(.*)$", text, flags=re.MULTILINE):
            assert re.fullmatch(r"\"\d+\.\d+\.\d+(rc\d+)?\"", variable), variable
        assert "127.0.0.1" in text and "serve_lifecycle" in text
    sglang, vllm = _text("serve_sglang.sh"), _text("serve_vllm.sh")
    assert "--only-binary :all:" in sglang and "--prerelease=allow" in sglang
    assert 'SGLANG_VERSION="0.5.21"' in sglang and 'SGLANG_TORCH_VERSION="2.13.0"' in sglang
    assert 'VLLM_VERSION="0.29.0"' in vllm and 'VLLM_GGUF_PLUGIN_VERSION="0.0.5"' in vllm
    # The first vLLM install is binary-only; the editable vllm-omni install is the one source
    # build, bound to an exact commit that is verified after checkout.
    vllm_installs = [
        line for line in vllm.replace("\\\n", " ").splitlines() if "pip install" in line
    ]
    assert sum("--only-binary :all:" in line for line in vllm_installs) == 1
    assert sum(" -e " in line for line in vllm_installs) == 1
    commit = re.search(r'^VLLM_OMNI_PR_HEAD="([0-9a-f]{40})"$', vllm, flags=re.MULTILINE)
    assert commit and commit.group(1) == "d9bb1c9158a6e5769f7c742e305d1796e07b9272"
    assert 'VLLM_OMNI_PR="7759"' in vllm and "rev-parse HEAD" in vllm
    assert 'checkout --detach "${VLLM_OMNI_PR_HEAD}"' in vllm


# --------------------------------------------------------------------------------------
# Step lists, profiles and manifests (no bash needed)
# --------------------------------------------------------------------------------------


def _bootstrap_steps() -> list[str]:
    match = re.search(r"^STEPS=\(([^)]*)\)$", _text("bootstrap.sh"), flags=re.MULTILINE)
    assert match
    return match.group(1).split()


@pytest.mark.parametrize("profile", HOST_PROFILES, ids=lambda path: path.stem)
def test_profile_bootstrap_steps_match_the_script_and_every_command_target_exists(
    profile: Path,
) -> None:
    steps = _profile_json(profile)["steps"]
    assert isinstance(steps, list)
    bootstrap_ids = [step["id"] for step in steps if step["phase"] == "bootstrap"]
    assert bootstrap_ids == _bootstrap_steps()
    for step in steps:
        command = step["command"]
        if command[0] == "bash":
            assert (ROOT / command[1]).is_file(), command
            if step["phase"] == "bootstrap":
                assert command[2:6] == ["--host-profile", "{host_profile}", "--only", step["id"]]
        else:
            assert command[0] == "{python}"


@pytest.mark.parametrize("profile", HOST_PROFILES, ids=lambda path: path.stem)
def test_profile_residency_and_input_paths_resolve_inside_the_project(profile: Path) -> None:
    raw = _profile_json(profile)
    for service in raw["residency"]["services"]:  # type: ignore[index]
        for manifest in service["manifests"]:
            assert (ROOT / manifest).is_file(), manifest
    for relative in raw["inputs"].values():  # type: ignore[union-attr]
        assert relative.startswith("runs/vast-inputs/")


@pytest.mark.parametrize("relative", EXTERNAL_MANIFESTS)
def test_external_runtime_manifests_load_and_describe_a_complete_diffusers_snapshot(
    relative: str,
) -> None:
    manifest = load_artifact_manifest(ProjectPaths(ROOT), relative)
    assert re.fullmatch(r"[0-9a-f]{40}", manifest.revision)
    assert manifest.destination.startswith("models/external/")
    names = [item.filename for item in manifest.files]
    assert len(names) == len(set(names))
    for required in (
        "model_index.json",
        "transformer/config.json",
        "vae/config.json",
        "text_encoder/config.json",
        "scheduler/scheduler_config.json",
    ):
        assert required in names, required
    assert any(name.startswith("transformer/") and name.endswith(".safetensors") for name in names)
    assert all(re.fullmatch(r"[0-9a-f]{64}", item.sha256) for item in manifest.files)
    assert all(item.size_bytes > 0 for item in manifest.files)
    # Every sharded weight set is complete: shard N of M exists for each M.
    shards: dict[str, set[int]] = {}
    totals: dict[str, int] = {}
    for name in names:
        match = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.safetensors", name)
        if match:
            shards.setdefault(match.group(1), set()).add(int(match.group(2)))
            totals[match.group(1)] = int(match.group(3))
    for stem, found in shards.items():
        assert found == set(range(1, totals[stem] + 1)), stem
        assert f"{stem}.safetensors.index.json" in names or stem.endswith("model")


def test_manifests_are_pinned_to_the_repositories_named_by_the_note() -> None:
    qwen = load_artifact_manifest(ProjectPaths(ROOT), EXTERNAL_MANIFESTS[0])
    flux = load_artifact_manifest(ProjectPaths(ROOT), EXTERNAL_MANIFESTS[1])
    assert (qwen.repository, flux.repository) == (
        "Qwen/Qwen-Image-2.1",
        "black-forest-labs/FLUX.2-klein-4B",
    )
    assert qwen.destination != flux.destination


def test_the_l40s_profile_is_the_only_one_that_names_the_ada_architecture() -> None:
    l40s, b5090 = (cast(dict[str, Any], _profile_json(path)["gpu"]) for path in HOST_PROFILES)
    assert (l40s["cuda_architecture"], b5090["cuda_architecture"]) == ("89", "120")
    assert l40s["physical_vram_mib"] > b5090["physical_vram_mib"]


# --------------------------------------------------------------------------------------
# Syntax and dry runs (bash required)
# --------------------------------------------------------------------------------------


@needs_bash
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_every_script_passes_bash_syntax_check(script: Path) -> None:
    assert BASH is not None
    done = subprocess.run(
        [BASH, "-n"],
        input=script.read_bytes(),
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")


def _dry_env(shim_dir: Path) -> dict[str, str]:
    # A python3 on PATH that runs the test interpreter, as the pre-venv scripts expect.
    shim = shim_dir / "python3"
    shim.write_bytes(b'#!/bin/sh\nexec "' + Path(sys.executable).as_posix().encode() + b'" "$@"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env["PATH"] = str(shim_dir) + os.pathsep + env.get("PATH", "")
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["HOST_PROFILE"] = "configs/vast/l40s-host.json"
    env.pop("PYTHONPATH", None)
    return env


def _run_script(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    fixture_inputs = (
        [
            "--fetch-jobs",
            "0",
            "--base-config",
            "configs/dev.yaml",
            "--embedding-base-config",
            "configs/services/embedding.example.yaml",
            "--flux-route-id",
            "flux2-klein",
            "--qwen-bootstrap-profile",
            "configs/qwen21-package.bootstrap.example.json",
        ]
        if args[0] == "bootstrap.sh"
        else []
    )
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir(exist_ok=True)
    return subprocess.run(
        [BASH, str(SCRIPT_DIR / args[0]), *fixture_inputs, *args[1:]],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        env=_dry_env(shim_dir),
        stdin=subprocess.DEVNULL,
    )


@needs_bash
def test_bootstrap_dry_run_prints_every_step_and_changes_nothing(tmp_path: Path) -> None:
    runs_before = (ROOT / "runs/vast").exists()
    done = _run_script(tmp_path, "bootstrap.sh", "--dry-run")
    assert done.returncode == 0, done.stderr
    for step in _bootstrap_steps():
        assert f"=== step {step}" in done.stdout, step
    assert "dry-run: 1" in done.stdout
    assert "torch==2.14.0" in done.stdout and "cu130" in done.stdout
    assert "-DCMAKE_CUDA_ARCHITECTURES" in done.stdout or "build-jobs" in done.stdout
    assert (ROOT / "runs/vast").exists() == runs_before
    assert not (ROOT / ".tmp/vast/state/preflight.done").exists()


@needs_bash
def test_bootstrap_only_selects_one_step_and_unknown_steps_are_refused(tmp_path: Path) -> None:
    done = _run_script(tmp_path, "bootstrap.sh", "--dry-run", "--only", "torch")
    assert done.returncode == 0, done.stderr
    assert "=== step torch" in done.stdout and "=== step deps" not in done.stdout
    refused = _run_script(tmp_path, "bootstrap.sh", "--dry-run", "--only", "no-such-step")
    assert refused.returncode != 0 and "unknown step" in refused.stderr
    listed = _run_script(tmp_path, "bootstrap.sh", "--list")
    assert listed.stdout.split() == _bootstrap_steps()


@needs_bash
def test_bootstrap_dry_run_for_the_secondary_profile_derives_its_own_profile_name(
    tmp_path: Path,
) -> None:
    done = _run_script(
        tmp_path,
        "bootstrap.sh",
        "--dry-run",
        "--only",
        "profile",
        "--host-profile",
        "configs/vast/rtx5090-host.json",
    )
    assert done.returncode == 0, done.stderr
    assert "configs/evaluation/vast-rtx5090.local.yaml" in done.stdout


@needs_bash
def test_run_plan_dry_run_lists_every_plan_command(tmp_path: Path) -> None:
    done = _run_script(tmp_path, "run_plan.sh", "--dry-run")
    assert done.returncode == 0, done.stderr
    steps = _profile_json(HOST_PROFILES[0])["steps"]
    for step in steps:  # type: ignore[union-attr]
        if step["phase"] == "plan":
            assert step["id"] in done.stdout, step["id"]
    assert "dependency_" not in done.stdout
    listed = _run_script(tmp_path, "run_plan.sh", "--list")
    assert listed.returncode == 0 and "total estimate: 456 min" in listed.stdout
    # Decision 505: the deadline is all-in and its last minutes are kept for transfer/teardown.
    assert "(deadline 480 min, 20 min kept for transfer and teardown)" in listed.stdout


@needs_bash
@pytest.mark.parametrize("script", ["serve_sglang.sh", "serve_vllm.sh"])
def test_serve_scripts_dry_run_install_and_run(tmp_path: Path, script: str) -> None:
    runs_before = (ROOT / "runs/vast").exists()
    install = _run_script(tmp_path, script, "install", "--dry-run")
    assert install.returncode == 0, install.stderr
    assert " venv --python" in install.stdout and "pip check" in install.stdout
    assert "--torch-backend cu130" in install.stdout
    model = ["--model", "flux"] if script == "serve_vllm.sh" else []
    run = _run_script(tmp_path, script, "run", *model, "--probe", "--dry-run")
    assert run.returncode == 0, run.stderr
    out = run.stdout
    assert "flock -n" in out and "127.0.0.1" in out and "0.0.0.0" not in out
    assert "vast_host watch" in out or "image_correction.vast_host watch" in out
    assert "runtime-record" in out and "probe-images" in out
    assert "check-auth" in out and "verify-bind" in out and "--pgid" in out
    assert "--edit-image" in out and "wait-http" in out and "--pid" in out
    assert out.index("gpu-free") < out.index("setsid") < out.rindex("gpu-free")
    assert "released=true" in out
    assert (ROOT / "runs/vast").exists() == runs_before


@needs_bash
@pytest.mark.parametrize(
    ("runtime", "mode", "kind", "server"),
    [
        ("sglang", "fp8", "vlm", ".venv-sglang"),
        ("vllm", "fp8", "vlm", ".venv-vllm"),
        ("sglang", "gguf", "vlm-image", ".venv-sglang"),
    ],
)
def test_vlm_runtime_script_dry_run_probes_by_call_and_parse(
    tmp_path: Path, runtime: str, mode: str, kind: str, server: str
) -> None:
    """Decision 408: the FP8 check and the A+ check use the chat probe, never the image probes."""

    done = _run_script(
        tmp_path, "serve_vlm_runtime.sh", "run", "--runtime", runtime, "--mode", mode, "--dry-run"
    )
    assert done.returncode == 0, done.stderr
    out = done.stdout
    assert "probe-vlm" in out and "probe-images" not in out
    assert ("--image" in out) == (kind == "vlm-image")
    assert "check-auth" in out and "verify-bind" in out and "--pgid" in out
    assert "127.0.0.1" in out and "0.0.0.0" not in out
    assert out.index("gpu-free") < out.index("setsid") < out.rindex("gpu-free")
    assert "released=true" in out
    assert "--load-format gguf" in out or mode == "fp8"


@needs_bash
def test_vlm_runtime_script_refuses_what_it_cannot_serve(tmp_path: Path) -> None:
    for arguments, message in (
        (("run", "--runtime", "vllm", "--mode", "gguf", "--dry-run"), "SGLang only"),
        (("run", "--runtime", "tgi", "--mode", "fp8", "--dry-run"), "--runtime must be"),
        (("run", "--runtime", "sglang", "--mode", "int4", "--dry-run"), "--mode must be"),
        (("run", "--runtime", "sglang", "--dry-run"), "--mode must be"),
    ):
        done = _run_script(tmp_path, "serve_vlm_runtime.sh", *arguments)
        assert done.returncode != 0 and message in done.stderr, arguments


@needs_bash
def test_transfer_scripts_dry_run(tmp_path: Path) -> None:
    bundle = _run_script(tmp_path, "make_bundle.sh", "some-branch", "--dry-run")
    assert bundle.returncode == 0, bundle.stderr
    assert "git -C" in bundle.stdout and "bundle verify" in bundle.stdout
    assert "image-correction-some-branch.bundle" in bundle.stdout
    assert "Bundle head commit:" in bundle.stdout and "status --porcelain" in bundle.stdout
    assert "vast_remote_session stage --confirm-live --host" in bundle.stdout
    assert "--expect-commit" in bundle.stdout
    assert "--remote-profile REMOTE_PROFILE" in bundle.stdout
    assert "--rental-start-epoch RENTAL_START_EPOCH" in bundle.stdout
    assert "scp " not in bundle.stdout and " < " not in bundle.stdout
    outside = _run_script(tmp_path, "make_bundle.sh", "b", "/tmp/elsewhere", "--dry-run")
    assert outside.returncode != 0 and "inside the project root" in outside.stderr
    missing = _run_script(tmp_path, "make_bundle.sh", "--dry-run")
    assert missing.returncode != 0
    head = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    unpack = _run_script(tmp_path, "unpack_bundle.sh", "--dry-run", "--expect-commit", head)
    assert unpack.returncode == 0, unpack.stderr
    assert "SAM 3 (gated) steps will be not_run" in unpack.stdout
    # PM decision: the commit check is mandatory, never a warning.
    absent = _run_script(tmp_path, "unpack_bundle.sh", "--dry-run")
    assert absent.returncode != 0 and "--expect-commit is required" in absent.stderr
    assert "Next:" in unpack.stdout
    bad = _run_script(tmp_path, "unpack_bundle.sh", "--dry-run", "--hf-token", "/no/such/token")
    assert bad.returncode != 0
    wrong = _run_script(
        tmp_path, "unpack_bundle.sh", "--dry-run", "--expect-commit", "0123456789abcdef0123"
    )
    assert wrong.returncode != 0 and "not the expected commit" in wrong.stderr
    short = _run_script(tmp_path, "unpack_bundle.sh", "--dry-run", "--expect-commit", "abc")
    assert short.returncode != 0


# --------------------------------------------------------------------------------------
# Hold-mode credential preflight: the real serve_common.sh against a staged host tree
# --------------------------------------------------------------------------------------

PLACEHOLDER_TEXT = "tracked placeholder, not a secret\n"
HOLD_KEYS = (".secrets/qwen-service.api-key", ".secrets/sglang-diffusion-images.api-key")


_PYCACHE = shutil.ignore_patterns("__pycache__")


def _package_modules_imported_by(path: Path) -> list[str]:
    """Top-level names under ``image_correction`` that ``path`` imports, at any nesting depth.

    The host helper reaches some of them lazily (the credential scan imports the shared secret
    shapes inside a function), so the staged tree is derived from the import statements and not
    from a hand list that the next lazy import would silently outgrow. A name that is neither a
    module file nor a subpackage of the source package fails the test instead of being skipped.
    """

    source_package = ROOT / "src/image_correction"
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "image_correction" and len(parts) > 1:
                    names.add(parts[1])
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".") if node.module else []
            if node.level == 0 and parts[:1] == ["image_correction"]:
                if len(parts) > 1:
                    names.add(parts[1])
                else:
                    names.update(alias.name for alias in node.names)
            elif node.level == 1:
                if parts:
                    names.add(parts[0])
                else:
                    names.update(alias.name for alias in node.names)
    names.discard("*")
    missing = sorted(
        name
        for name in names
        if not (source_package / f"{name}.py").is_file() and not (source_package / name).is_dir()
    )
    assert not missing, f"{path.name} imports names that are not in the package: {missing}"
    return sorted(names)


def _contained_source(source_package: Path, name: str) -> Path:
    """The module file or subpackage ``name`` of the source package, proven to stay inside it.

    ``copyfile`` and ``copytree`` follow links, so a link (symlink or junction) in the package
    would stage files from outside it. Each entry, and every entry below a subpackage, must
    resolve to the lexical path under the resolved package; any difference means a link, which
    is refused instead of followed. A name with a drive, a root or an absolute form is refused
    before any path is built, because joining it would discard the source package; the entry is
    checked before a subpackage is walked.
    """

    named = Path(name)
    if named.is_absolute() or named.anchor or named.drive:
        raise AssertionError(f"{name!r} is not a name inside the source package")
    root = source_package.resolve(strict=True)
    entry = source_package / named

    def check(candidate: Path) -> None:
        resolved = candidate.resolve(strict=True)
        lexical = root.joinpath(*candidate.relative_to(source_package).parts)
        if not resolved.is_relative_to(root) or resolved != lexical:
            raise AssertionError(f"{candidate} resolves to {resolved}, outside the source package")

    check(entry)
    if entry.is_dir():
        for candidate in entry.rglob("*"):
            check(candidate)
    return entry


def _staged_host(tmp_path: Path) -> Path:
    """A host tree as `stage` leaves it: kit scripts, profiles, the stdlib helper, the tracked
    placeholder with its manifest entry, the HF token and both pushed session keys."""

    import hashlib

    host = tmp_path / "host"
    (host / "scripts/vast").mkdir(parents=True)
    for script in SCRIPT_DIR.glob("*.sh"):
        shutil.copyfile(script, host / "scripts/vast" / script.name)
    (host / "configs/vast").mkdir(parents=True)
    for profile in (ROOT / "configs/vast").glob("*.json"):
        shutil.copyfile(profile, host / "configs/vast" / profile.name)
    package = host / "src/image_correction"
    package.mkdir(parents=True)
    source_package = ROOT / "src/image_correction"
    for name in ("__init__.py", "vast_host.py"):
        shutil.copyfile(_contained_source(source_package, name), package / name)
    for name in _package_modules_imported_by(source_package / "vast_host.py"):
        if (source_package / name).is_dir():
            shutil.copytree(
                _contained_source(source_package, name), package / name, ignore=_PYCACHE
            )
        else:
            shutil.copyfile(_contained_source(source_package, f"{name}.py"), package / f"{name}.py")
    secrets = host / ".secrets"
    secrets.mkdir()
    (secrets / "README.md").write_bytes(PLACEHOLDER_TEXT.encode())
    entry = {
        "path": ".secrets/README.md",
        "bytes": len(PLACEHOLDER_TEXT),
        "sha256": hashlib.sha256(PLACEHOLDER_TEXT.encode()).hexdigest(),
    }
    (host / "MANIFEST.json").write_text(json.dumps({"files": [entry]}), encoding="utf-8")
    (secrets / "huggingface.token").write_text("hf-dummy\n", encoding="utf-8")
    for key in HOLD_KEYS:
        (host / key).write_text("session-key-dummy\n", encoding="utf-8")
    return host


_HOLD_HARNESS = """set -euo pipefail
source "$1/scripts/vast/serve_common.sh"
take_runtime_lock() { echo REACHED_RUNTIME_LOCK; exit 0; }
SV_HOLD=1 SV_HOLD_SECONDS=60 SV_DEADLINE_MINUTES=5 SV_KEY_PROVIDED=1 SV_RUNTIME=probe
SV_KEY_REL="$(remote_get services.sglang.key_file)"
cd "$1"
serve_lifecycle
"""


def _hold_preflight(tmp_path: Path, host: Path) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir(exist_ok=True)
    env = _dry_env(shim_dir)
    for name in list(env):
        if name.upper().startswith(vast_host.FOREIGN_ENV_PREFIXES) or (
            name.upper() in vast_host.HF_ENV_NAMES
        ):
            del env[name]
    env["REMOTE_PROFILE"] = "configs/vast/l40s-remote.json"
    return subprocess.run(
        [BASH, "-c", _HOLD_HARNESS, "hold-harness", str(host.as_posix())],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        env=env,
        stdin=subprocess.DEVNULL,
    )


@pytest.mark.parametrize("name", ["../../README.md", "../image_correction/vast_host.py"])
def test_the_staged_source_must_stay_under_the_resolved_source_package(name: str) -> None:
    # Any entry whose resolved path differs from its lexical path under the resolved package is
    # refused. A link or junction is exactly that case (it resolves to its target), and `..`
    # reaches the same refusal without building a link: one outside the package, one that
    # returns into it through another spelling.
    source_package = ROOT / "src/image_correction"
    with pytest.raises(AssertionError, match="outside the source package"):
        _contained_source(source_package, name)


def test_an_absolute_staged_name_is_refused_by_name_inside_or_outside_the_package() -> None:
    # Joining an absolute name would drop the source package: an outside file raised a bare
    # ValueError and an inside one was accepted. Both are refused up front with the named error.
    source_package = ROOT / "src/image_correction"
    for absolute in (ROOT / "README.md", source_package / "vast_host.py"):
        with pytest.raises(AssertionError, match="not a name inside the source package"):
            _contained_source(source_package, str(absolute))
    with pytest.raises(AssertionError, match="not a name inside the source package"):
        _contained_source(source_package, "/vast_host.py")


def test_the_staged_source_accepts_a_module_and_a_subpackage_of_the_package() -> None:
    source_package = ROOT / "src/image_correction"
    assert _contained_source(source_package, "vast_host.py").is_file()
    assert _contained_source(source_package, "test_ui").is_dir()


@needs_bash
def test_hold_preflight_accepts_the_staged_host_with_both_pushed_keys(tmp_path: Path) -> None:
    # F1 and F2: the cloned README placeholder and the other service's pushed key are expected.
    done = _hold_preflight(tmp_path, _staged_host(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "REACHED_RUNTIME_LOCK" in done.stdout


@needs_bash
@pytest.mark.parametrize(
    "tamper",
    ["third_key", "edited_placeholder", "unlisted_note", "missing_manifest"],
)
def test_hold_preflight_refuses_anything_beyond_the_expected_set(
    tmp_path: Path, tamper: str
) -> None:
    host = _staged_host(tmp_path)
    secrets = host / ".secrets"
    if tamper == "third_key":
        (secrets / "extra-service.api-key").write_text("x\n", encoding="utf-8")
    elif tamper == "edited_placeholder":
        (secrets / "README.md").write_text("edited after the release\n", encoding="utf-8")
    elif tamper == "unlisted_note":
        (secrets / "NOTES.md").write_text("not in the manifest\n", encoding="utf-8")
    else:
        (host / "MANIFEST.json").unlink()
    done = _hold_preflight(tmp_path, host)
    assert done.returncode == 3, done.stdout + done.stderr
    assert "REACHED_RUNTIME_LOCK" not in done.stdout
    report = json.loads(done.stdout.splitlines()[-1])
    assert report["status"] == "failed"
    assert [item["name"] for item in report["findings"]] != []


def test_make_bundle_prints_a_stage_command_the_real_parser_accepts_as_live() -> None:
    # The printed one-liner must carry --confirm-live (stage refuses to contact a host without it).
    from image_correction import vast_remote_session

    line = next(
        row for row in _text("make_bundle.sh").splitlines() if "vast_remote_session stage" in row
    )
    words = line.split("vast_remote_session stage", 1)[1].strip().rstrip('\\" ').split()
    words = [
        {"HOST": "198.51.100.7", "PORT": "2222", "SHA256:...": "SHA256:" + "A" * 43}.get(word, word)
        for word in words
    ]
    words = [word.replace("${BUNDLE_REL}", "b.bundle").replace("${BRANCH}", "br") for word in words]
    words = [word.replace("${HEAD_SHA}", "0" * 40) for word in words]
    args = vast_remote_session.build_parser().parse_args(["stage", *words])
    assert args.confirm_live is True
    assert args.expect_commit == "0" * 40
