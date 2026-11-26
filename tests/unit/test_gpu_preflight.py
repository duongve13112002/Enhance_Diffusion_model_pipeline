"""Checks of the shared CPU live-run preflight (R3-GPU-PREFLIGHT, decision 337(2); R-254, R-255).

Every check has a failing test with its named reason. The GPU and artifact probes are labelled
test doubles (never reported as a live preflight); the lease, the runtime loader, the precision
scan, the output check and the artifact verifier of the mutation-proof test run for real.
"""

from __future__ import annotations

import hashlib
import inspect
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import gpu_preflight, model_artifacts
from image_correction.gpu_lease import (
    DEFAULT_LEASE_LABEL,
    GpuLeaseConflictError,
    GpuLeaseError,
    GpuLeaseManager,
    GpuLeasePolicy,
)
from image_correction.gpu_preflight import (
    CheckResult,
    GpuState,
    NotCheckedError,
    PreflightReport,
    Probes,
    ResidentProcess,
    RunBinding,
    SmiSnapshot,
    SmiUnavailableError,
    run_preflight,
    verification_mode,
)
from image_correction.gpu_preflight_profile import load_preflight_profile
from image_correction.model_artifacts import (
    ArtifactBootstrapper,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
)
from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]
SAM_PROFILE = "configs/services/sam3.example.yaml"
TF32_PROFILE = "configs/services/sam3-tf32.example.yaml"
PREFLIGHT = "configs/preflight/p.yaml"
OUT = "runs/preflight/out.jsonl"
CREDENTIAL = "huggingface"


# --- labelled test doubles and fixtures -------------------------------------------------------


def make_root(project_tmp: Path) -> Path:
    """A throwaway project root holding copies of the tracked SAM runtime profile."""

    root = project_tmp / "root"
    for relative in (SAM_PROFILE,):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / relative, target)
    tf32 = root / TF32_PROFILE
    tf32.write_text(
        (ROOT / SAM_PROFILE)
        .read_text(encoding="utf-8")
        .replace("allow_tf32: false", "allow_tf32: true"),
        encoding="utf-8",
    )
    (root / "configs" / "preflight").mkdir(parents=True, exist_ok=True)
    return root


def profile_document(**overrides: Any) -> dict[str, Any]:
    gpu = {
        "gpu_ids": [0],
        "lease_directory": ".tmp/gpu-leases",
        "nvidia_smi": "required",
        "nvidia_smi_timeout_seconds": 5.0,
        "max_used_memory_mib": 512,
        "allowed_resident_processes": [],
    }
    gpu.update(overrides.pop("gpu", {}))
    document: dict[str, Any] = {
        "schema": "gpu-preflight-profile/1",
        "enabled": True,
        "run_kind": "sam_count_dump",
        "runtime_profiles": [SAM_PROFILE],
        "artifact_groups": ["sam3"],
        "artifact_check": "full",
        "outputs": [OUT],
        "required_credentials": [],
        "gpu": gpu,
    }
    document.update(overrides)
    return document


def write_profile(
    root: Path, *, drop: tuple[str, ...] = (), gpu_drop: tuple[str, ...] = (), **overrides: Any
) -> str:
    document = profile_document(**overrides)
    for name in drop:
        del document[name]
    for name in gpu_drop:
        del document["gpu"][name]
    (root / PREFLIGHT).write_text(yaml.safe_dump(document), encoding="utf-8")
    return PREFLIGHT


def binding(**overrides: Any) -> RunBinding:
    values: dict[str, Any] = {
        "run_kind": "sam_count_dump",
        "runtime_profiles": (SAM_PROFILE,),
        "outputs": (OUT,),
        "groups": ("sam3",),
        "gpu_ids": (0,),
    }
    values.update(overrides)
    return RunBinding(**values)


def idle_gpu(**changes: Any) -> SmiSnapshot:
    values: dict[str, Any] = {"index": 0, "uuid": "GPU-0", "memory_used_mib": 100}
    values.update(changes)
    return SmiSnapshot((GpuState(**values),), ())


class Doubles:
    """Labelled double of the machine probes; records what the preflight asked."""

    def __init__(
        self,
        *,
        snapshot: SmiSnapshot | Exception | None = None,
        verify: Callable[[Any, bool], str] | None = None,
        lease: Exception | None = None,
    ) -> None:
        self.snapshot = idle_gpu() if snapshot is None else snapshot
        self.verify = verify
        self.lease = lease
        self.hashed: list[bool] = []
        self.smi_timeouts: list[float] = []
        self.leased: list[tuple[Path, tuple[int, ...]]] = []

    def _smi(self, timeout: float) -> SmiSnapshot:
        self.smi_timeouts.append(timeout)
        if isinstance(self.snapshot, Exception):
            raise self.snapshot
        return self.snapshot

    def _verify(self, resolved: Any, hashed: bool) -> str:
        self.hashed.append(hashed)
        if self.verify is not None:
            return self.verify(resolved, hashed)
        return (
            "double snapshot (hash verified)" if hashed else "double snapshot (hash not verified)"
        )

    def _lease(self, directory: Path, gpu_ids: tuple[int, ...]) -> None:
        self.leased.append((directory, gpu_ids))
        if self.lease is not None:
            raise self.lease

    def probes(self) -> Probes:
        return Probes(
            smi=self._smi,
            group_verifiers={
                "sam3": self._verify,
                "editor_local": self._verify,
                "vlm_qwen_gguf": self._verify,
                "ocr_reader": self._verify,
            },
            lease_probe=self._lease,
        )


def run(
    root: Path, profile: str | None, run_binding: RunBinding, doubles: Doubles | None = None
) -> PreflightReport:
    return run_preflight(root, profile, run_binding, probes=(doubles or Doubles()).probes())


def rows(report: PreflightReport) -> dict[str, CheckResult]:
    return {item.name: item for item in report.checks}


def assert_refused(report: PreflightReport, row: str, reason: str) -> None:
    item = rows(report)[row]
    assert item.status == "fail", report.render()
    assert reason in item.detail, report.render()
    assert not report.passed and report.exit_code == gpu_preflight.EXIT_REFUSED
    assert "PREFLIGHT FAIL" in report.render()


# --- the passing run and the report ----------------------------------------------------------


def test_a_valid_profile_with_doubles_passes_every_check(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    doubles = Doubles()
    report = run(root, write_profile(root), binding(), doubles)
    assert report.passed and report.exit_code == 0, report.render()
    assert [item.status for item in report.checks].count("fail") == 0
    expected = {
        "profile",
        "binding",
        f"runtime_profile:{SAM_PROFILE}",
        "paths",
        "artifacts:sam3",
        "precision",
        "outputs",
        "credentials",
        "gpu_lease",
        "gpu_processes",
    }
    assert set(rows(report)) == expected
    assert "PREFLIGHT PASS" in report.render() and "artifact_check=full" in report.render()
    assert doubles.hashed == [True]
    # Zero-wait lease on the configured GPUs, a read-only smi query with the profile's timeout.
    assert doubles.leased == [(root / ".tmp" / "gpu-leases", (0,))]
    assert doubles.smi_timeouts == [5.0]


def test_the_precision_owner_is_the_run_script_module_not_a_fixture(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root), binding())
    assert "owned by sam_count_dump" in rows(report)["precision"].detail


@pytest.mark.parametrize(
    "statuses",
    [("pass",), ("pass", "not_checked"), ("pass", "fail"), ("fail", "fail", "pass"), ()],
)
def test_the_exit_code_follows_the_failed_rows(statuses: tuple[str, ...]) -> None:
    checks = tuple(
        CheckResult(f"c{i}", s, "x")  # type: ignore[arg-type]
        for i, s in enumerate(statuses)
    )
    report = PreflightReport("k", None, None, checks)
    assert report.passed is (bool(statuses) and "fail" not in statuses)
    assert report.exit_code == (0 if report.passed else gpu_preflight.EXIT_REFUSED)


@settings(max_examples=60)
@given(st.lists(st.sampled_from(["pass", "fail", "not_checked"]), min_size=0, max_size=12))
def test_property_any_failed_row_fails_the_run_and_the_table_lists_every_row(
    statuses: list[str],
) -> None:
    checks = tuple(
        CheckResult(f"check_{i}", s, "detail")  # type: ignore[arg-type]
        for i, s in enumerate(statuses)
    )
    report = PreflightReport("kind", "abc", "full", checks)
    text = report.render()
    assert (report.exit_code == 0) == (bool(statuses) and "fail" not in statuses)
    assert all(item.name in text for item in checks)
    assert text.endswith("PREFLIGHT PASS" if report.exit_code == 0 else "PREFLIGHT FAIL")


def test_property_one_injected_failure_in_any_probe_makes_the_run_fail(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root)
    failures: dict[str, Callable[[], Doubles]] = {
        "none": Doubles,
        "verifier": lambda: Doubles(verify=_raise(ArtifactVerificationError("size mismatch"))),
        "lease": lambda: Doubles(lease=GpuLeaseConflictError("held")),
        "smi": lambda: Doubles(snapshot=SmiUnavailableError("gone")),
        "memory": lambda: Doubles(snapshot=idle_gpu(memory_used_mib=4096)),
    }

    @settings(max_examples=25)
    @given(st.sampled_from(sorted(failures)))
    def check(name: str) -> None:
        report = run(root, profile, binding(), failures[name]())
        assert (report.exit_code == 0) == (name == "none"), report.render()

    check()


def _raise(error: Exception) -> Callable[[Any, bool], str]:
    def verify(_resolved: Any, _hashed: bool) -> str:
        raise error

    return verify


# --- profile: switch, override and refusal ---------------------------------------------------


def test_a_missing_preflight_profile_is_refused_by_name_never_skipped(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, None, binding())
    assert_refused(report, "profile", "preflight_profile_required")
    assert len(report.checks) == 1


def test_a_disabled_preflight_profile_is_refused_by_name(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, enabled=False), binding())
    assert_refused(report, "profile", "preflight_profile_refused")
    assert "preflight_disabled" in rows(report)["profile"].detail


def test_an_unregistered_run_kind_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root), binding(run_kind="not_a_kind"))
    assert_refused(report, "profile", "run_kind_unknown")


@pytest.mark.parametrize(
    "field",
    [
        *("schema", "enabled", "run_kind", "runtime_profiles", "artifact_groups"),
        *("artifact_check", "outputs", "required_credentials", "gpu"),
    ],
)
def test_a_missing_top_level_field_is_refused_not_defaulted(project_tmp: Path, field: str) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, drop=(field,)), binding())
    assert_refused(report, "profile", "preflight_profile_invalid")


@pytest.mark.parametrize(
    "field",
    [
        *("gpu_ids", "lease_directory", "nvidia_smi", "nvidia_smi_timeout_seconds"),
        *("max_used_memory_mib", "allowed_resident_processes"),
    ],
)
def test_a_missing_gpu_field_is_refused_not_defaulted(project_tmp: Path, field: str) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, gpu_drop=(field,)), binding())
    assert_refused(report, "profile", "preflight_profile_invalid")
    assert (
        f"gpu.{field}" in rows(report)["profile"].detail
        or "error(s)" in rows(report)["profile"].detail
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"stray": 1},
        {"schema": "gpu-preflight-profile/2"},
        {"artifact_check": "hash_only"},
        {"artifact_groups": ["flux"]},
        {"enabled": "yes"},
        {"runtime_profiles": []},
        {"runtime_profiles": [SAM_PROFILE, SAM_PROFILE]},
        {"runtime_profiles": ["../escape.yaml"]},
        {"outputs": ["/abs/out"]},
        {"required_credentials": ["Bad Name"]},
        {"gpu": {"gpu_ids": [0, 0]}},
        {"gpu": {"gpu_ids": [-1]}},
        {"gpu": {"lease_directory": "runs/leases"}},
        {"gpu": {"lease_directory": ".tmp/../x"}},
        {"gpu": {"nvidia_smi": "maybe"}},
        {"gpu": {"nvidia_smi_timeout_seconds": 0.0}},
        {"gpu": {"nvidia_smi_timeout_seconds": float("nan")}},
        {"gpu": {"max_used_memory_mib": -1}},
        {"gpu": {"allowed_resident_processes": ["bad;name"]}},
    ],
    ids=lambda value: ",".join(f"{key}={val}" for key, val in value.items()),
)
def test_an_invalid_profile_value_is_refused(project_tmp: Path, overrides: dict[str, Any]) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, **overrides), binding())
    assert_refused(report, "profile", "preflight_profile_invalid")


def test_large_deployment_values_are_the_profiles_choice_not_a_source_ceiling(
    project_tmp: Path,
) -> None:
    root = make_root(project_tmp)
    gpu = {"nvidia_smi_timeout_seconds": 600.0, "max_used_memory_mib": 4_000_000}
    assert run(root, write_profile(root, gpu=gpu), binding()).passed


def test_a_profile_outside_configs_is_refused_with_the_fix(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    write_profile(root)
    (root / ".tmp").mkdir(exist_ok=True)
    shutil.copy(root / PREFLIGHT, root / ".tmp" / "p.yaml")
    report = run(root, ".tmp/p.yaml", binding())
    assert_refused(report, "profile", "preflight_profile_unreadable")
    assert "under configs/" in rows(report)["profile"].detail
    report = run(root, "configs/preflight/absent.yaml", binding())
    assert_refused(report, "profile", "preflight_profile_unreadable")


def test_a_duplicate_key_or_oversize_profile_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    (root / PREFLIGHT).write_text("enabled: true\nenabled: false\n", encoding="utf-8")
    assert_refused(run(root, PREFLIGHT, binding()), "profile", "preflight_profile_unreadable")
    (root / PREFLIGHT).write_text("# " + "x" * 70_000, encoding="utf-8")
    assert_refused(run(root, PREFLIGHT, binding()), "profile", "preflight_profile_refused")


# --- binding: the profile names what the entry point really runs -----------------------------


def test_a_profile_for_another_run_kind_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, run_kind="wp13_qwen_live"), binding())
    assert_refused(report, "binding", "run_kind_mismatch")


@pytest.mark.parametrize(
    ("override", "run_override", "fragment"),
    [
        ({"runtime_profiles": [TF32_PROFILE]}, {}, "runtime_profiles differ"),
        ({"outputs": ["runs/other.jsonl"]}, {}, "outputs differ"),
        ({}, {"outputs": ("runs/other.jsonl",)}, "outputs differ"),
        ({"artifact_groups": ["editor_local"]}, {}, "do not apply to this run kind"),
        ({"artifact_groups": []}, {}, "lack ['sam3']"),
        ({"gpu": {"gpu_ids": [1]}}, {}, "gpu_ids differ"),
        ({}, {"gpu_ids": (0, 1)}, "gpu_ids differ"),
        # A local-GPU run binds its real GPUs: none declared, or an empty list, never passes.
        ({}, {"gpu_ids": None}, "did not declare the GPUs"),
        ({"gpu": {"gpu_ids": []}}, {"gpu_ids": ()}, "gpu_ids are empty for a run that loads"),
        ({"gpu": {"gpu_ids": []}}, {}, "gpu_ids are empty for a run that loads"),
        ({}, {"gpu_ids": ()}, "gpu_ids are empty for a run that loads"),
    ],
)
def test_a_profile_that_differs_from_the_entry_point_run_is_refused(
    project_tmp: Path, override: dict[str, Any], run_override: dict[str, Any], fragment: str
) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, **override), binding(**run_override))
    assert_refused(report, "binding", "binding_mismatch")
    assert fragment in rows(report)["binding"].detail


def test_a_run_without_a_local_model_must_declare_no_gpu(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    base: dict[str, Any] = {"run_kind": "generation_batch_measure", "artifact_groups": []}
    run_binding = binding(run_kind="generation_batch_measure", groups=(), gpu_ids=None)
    report = run(root, write_profile(root, **base), run_binding)
    assert_refused(report, "binding", "gpu.gpu_ids must be empty")
    ok = run(root, write_profile(root, **base, gpu={"gpu_ids": []}), run_binding)
    assert ok.passed, ok.render()
    assert rows(ok)["gpu_lease"].status == "not_checked"
    assert rows(ok)["gpu_processes"].status == "not_checked"
    assert rows(ok)["precision"].status == "pass"


# --- runtime profile and paths ---------------------------------------------------------------


def test_a_runtime_profile_copy_under_tmp_is_refused_with_the_fix(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    (root / ".tmp").mkdir(exist_ok=True)
    shutil.copy(root / SAM_PROFILE, root / ".tmp" / "runtime.yaml")
    profile = write_profile(root, runtime_profiles=[".tmp/runtime.yaml"])
    report = run(root, profile, binding(runtime_profiles=(".tmp/runtime.yaml",)))
    assert_refused(report, "runtime_profile:.tmp/runtime.yaml", "runtime_profile_unresolvable")
    assert (
        "existing file under configs/" in rows(report)["runtime_profile:.tmp/runtime.yaml"].detail
    )


def test_a_missing_runtime_profile_is_unresolvable(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    name = "configs/services/absent.yaml"
    report = run(
        root, write_profile(root, runtime_profiles=[name]), binding(runtime_profiles=(name,))
    )
    assert_refused(report, f"runtime_profile:{name}", "runtime_profile_unresolvable")
    # A failed profile leaves the artifact rows not_checked, never passed.
    assert rows(report)["artifacts:sam3"].status == "not_checked"


def test_an_invalid_runtime_profile_is_refused_with_the_loader_message(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    bad = root / "configs" / "services" / "bad.yaml"
    bad.write_text("schema_version: 1\nbogus_field: 1\n", encoding="utf-8")
    name = "configs/services/bad.yaml"
    report = run(
        root, write_profile(root, runtime_profiles=[name]), binding(runtime_profiles=(name,))
    )
    item = rows(report)[f"runtime_profile:{name}"]
    assert item.status == "fail" and item.detail.startswith("runtime_profile_refused:")
    assert "ConfigurationError" in item.detail or "Error" in item.detail


def test_a_configured_path_outside_the_project_root_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    loaded = load_preflight_profile(ProjectPaths(root), write_profile(root))
    outside = project_tmp / "elsewhere" / "model"
    outside.parent.mkdir()
    stub = SimpleNamespace(managed_paths={"snapshot": outside}, component_paths={})
    paths = ProjectPaths(root)
    result = gpu_preflight._check_paths(paths, [stub], loaded)  # type: ignore[list-item]
    assert result.status == "fail" and result.detail.startswith("path_outside_root:")
    assert "snapshot" in result.detail
    inside = SimpleNamespace(managed_paths={"snapshot": root / "models" / "m"}, component_paths={})
    inside_result = gpu_preflight._check_paths(paths, [inside], loaded)  # type: ignore[list-item]
    assert inside_result.status == "pass"


# --- artifacts -------------------------------------------------------------------------------


def test_artifact_check_size_and_manifest_is_labelled_hash_not_verified(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    doubles = Doubles()
    report = run(root, write_profile(root, artifact_check="size_and_manifest"), binding(), doubles)
    assert report.passed, report.render()
    assert doubles.hashed == [False]
    assert "hash not verified" in rows(report)["artifacts:sam3"].detail
    assert "artifact_check=size_and_manifest" in report.render()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (FileNotFoundError("gone"), "artifact_missing"),
        (NotADirectoryError("gone"), "artifact_missing"),
        (ArtifactVerificationError("artifact sha256 mismatch: x"), "artifact_verification_failed"),
        (ValueError("anything else"), "artifact_verification_failed"),
    ],
)
def test_a_failing_artifact_verifier_fails_closed_with_a_named_reason(
    project_tmp: Path, error: Exception, reason: str
) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root), binding(), Doubles(verify=_raise(error)))
    assert_refused(report, "artifacts:sam3", reason)


def test_an_external_service_artifact_is_not_checked_never_passed(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    verify = _raise(NotCheckedError("segmentation is an external service"))
    report = run(root, write_profile(root), binding(), Doubles(verify=verify))
    item = rows(report)["artifacts:sam3"]
    assert item.status == "not_checked" and "external service" in item.detail
    assert report.passed  # not_checked blocks nothing, but it is never printed as PASS


def test_a_group_with_no_verifier_or_no_configuration_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root)
    probes = Probes(smi=lambda _t: idle_gpu(), group_verifiers={}, lease_probe=lambda _d, _g: None)
    report = run_preflight(root, profile, binding(), probes=probes)
    assert_refused(report, "artifacts:sam3", "artifact_group_unknown")
    # count_verifier_qualification lists the VLM group, which the SAM profile does not configure.
    two = write_profile(
        root,
        run_kind="count_verifier_qualification",
        artifact_groups=["sam3", "vlm_qwen_gguf"],
        gpu={"gpu_ids": []},
    )
    qualification = binding(
        run_kind="count_verifier_qualification",
        groups=("sam3", "vlm_qwen_gguf"),
        gpu_ids=None,
    )
    report = run(root, two, qualification)
    assert_refused(report, "artifacts:vlm_qwen_gguf", "artifact_group_not_configured")


def test_the_group_verifiers_are_the_shared_ones_not_copies() -> None:
    from image_correction.sam3_artifacts import verify_sam3_snapshot

    assert set(gpu_preflight.DEFAULT_GROUP_VERIFIERS) == {
        "sam3",
        "editor_local",
        "vlm_qwen_gguf",
        "ocr_reader",
    }
    source = Path(gpu_preflight.__file__).read_text(encoding="utf-8")
    assert "verify_sam3_snapshot(resolved)" in source and callable(verify_sam3_snapshot)
    assert "verify_reader_weights(weights, reader_identity(ocr.reader))" in source
    assert "hashlib" not in source  # the preflight never re-implements a digest


def _tiny_manifest(root: Path, payloads: dict[str, bytes]) -> ArtifactManifest:
    destination = root / "models" / "tiny"
    destination.mkdir(parents=True)
    manifest = ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="owner/tiny",
        revision="a" * 40,
        destination="models/tiny",
        files=tuple(
            ArtifactFile(ArtifactRole.MODEL, name, hashlib.sha256(data).hexdigest(), len(data))
            for name, data in sorted(payloads.items())
        ),
    )
    for name, data in payloads.items():
        (destination / name).write_bytes(data)
    model_artifacts._write_manifest_marker(destination, manifest)
    return manifest


class _NoDownload:
    def download(self, request: Any) -> Path:  # pragma: no cover - verify never downloads
        raise AssertionError("the preflight verifies; it never downloads")


def _verifier_of(root: Path, manifest: ArtifactManifest) -> Callable[[Any, bool], str]:
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        _NoDownload(),
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )

    def verify(_resolved: Any, hashed: bool) -> str:
        bootstrapper.verify(manifest)
        return f"tiny manifest ({'hash verified' if hashed else 'hash not verified'})"

    return verify


def test_the_artifact_hash_check_catches_same_size_tampering(project_tmp: Path) -> None:
    """Mutation anchor: a size-only ``full`` mode lets this tampered file pass."""

    root = make_root(project_tmp)
    payloads = {"model.bin": b"0123456789abcdef", "config.json": b'{"a": 1}'}
    manifest = _tiny_manifest(root, payloads)
    verify = _verifier_of(root, manifest)
    full = write_profile(root, artifact_check="full")
    assert run(root, full, binding(), Doubles(verify=verify)).passed
    # Same length, different bytes: only the SHA-256 can see it.
    (root / "models" / "tiny" / "model.bin").write_bytes(b"0123456789abcdeX")
    report = run(root, full, binding(), Doubles(verify=verify))
    assert_refused(report, "artifacts:sam3", "artifact_verification_failed")
    assert "sha256 mismatch" in rows(report)["artifacts:sam3"].detail
    fast = write_profile(root, artifact_check="size_and_manifest")
    skipped = run(root, fast, binding(), Doubles(verify=verify))
    assert skipped.passed and "hash not verified" in rows(skipped)["artifacts:sam3"].detail
    # The size, closure and marker checks still run in the fast mode.
    (root / "models" / "tiny" / "model.bin").write_bytes(b"short")
    assert_refused(
        run(root, fast, binding(), Doubles(verify=verify)),
        "artifacts:sam3",
        "size mismatch",
    )
    (root / "models" / "tiny" / "model.bin").write_bytes(b"0123456789abcdef")
    (root / "models" / "tiny" / "extra.bin").write_bytes(b"x")
    assert_refused(
        run(root, fast, binding(), Doubles(verify=verify)), "artifacts:sam3", "unexpected file"
    )


def test_size_only_mode_restores_the_shared_verifier_even_after_a_failure() -> None:
    original = model_artifacts._verify_file
    with pytest.raises(RuntimeError), verification_mode("size_and_manifest"):
        assert model_artifacts._verify_file is not original
        raise RuntimeError("boom")
    assert model_artifacts._verify_file is original
    with verification_mode("full"):
        assert model_artifacts._verify_file is original
    with pytest.raises(ValueError, match="unknown artifact_check"), verification_mode("hash"):
        pass


def test_size_only_stand_in_keeps_the_real_verifier_signature() -> None:
    """Drift guard: a new parameter of the real verifier must be accepted by the stand-in."""

    real = inspect.signature(model_artifacts._verify_file)
    with verification_mode("size_and_manifest"):
        stand_in = inspect.signature(model_artifacts._verify_file)
    assert {n: p.kind for n, p in stand_in.parameters.items()} == {
        n: p.kind for n, p in real.parameters.items()
    }


def test_size_only_stand_in_accepts_reuse_verified_without_hashing(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    target = root / "model.bin"
    target.write_bytes(b"0123456789abcdef")
    artifact = SimpleNamespace(filename="model.bin", size_bytes=16, sha256="0" * 64)
    os.utime(target, ns=(1_000_000_000, 1_000_000_000))  # settled: the real verifier would memoize
    memo_before = set(model_artifacts._verified_files)
    with verification_mode("size_and_manifest"):
        # A wrong digest passes because only size and containment are checked.
        model_artifacts._verify_file(target, artifact, root, reuse_verified=True)
        model_artifacts._verify_file(target, artifact, root)
        artifact.size_bytes = 3
        with pytest.raises(model_artifacts.ArtifactVerificationError, match="size mismatch"):
            model_artifacts._verify_file(target, artifact, root, reuse_verified=True)
    assert model_artifacts._verified_files == memo_before


# --- precision ownership ---------------------------------------------------------------------


def _module_directory(project_tmp: Path, sources: dict[str, str]) -> Path:
    directory = project_tmp / "modules"
    directory.mkdir()
    for name, text in sources.items():
        (directory / f"{name}.py").write_text(text, encoding="utf-8")
    return directory


def test_a_run_script_that_does_not_own_the_precision_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root)
    unowned = _module_directory(project_tmp, {"sam_count_dump": "def run():\n    return 1\n"})
    report = run_preflight(
        root, profile, binding(), probes=Doubles().probes(), module_directory=unowned
    )
    assert_refused(report, "precision", "precision_not_owned")
    assert "a test fixture never does" in rows(report)["precision"].detail
    missing = project_tmp / "none"
    missing.mkdir()
    report = run_preflight(
        root, profile, binding(), probes=Doubles().probes(), module_directory=missing
    )
    assert_refused(report, "precision", "unreadable")


@pytest.mark.parametrize(
    "source",
    [
        (
            "from x import initialize_owned_torch_precision\n"
            "initialize_owned_torch_precision(1, 'a')\n"
        ),
        "import resources\nresources.initialize_owned_torch_precision(1, 'a')\n",
    ],
)
def test_a_run_script_that_calls_the_precision_owner_passes(project_tmp: Path, source: str) -> None:
    root = make_root(project_tmp)
    owned = _module_directory(project_tmp, {"sam_count_dump": source})
    report = run_preflight(
        root, write_profile(root), binding(), probes=Doubles().probes(), module_directory=owned
    )
    assert rows(report)["precision"].status == "pass", report.render()


@pytest.mark.parametrize(
    "source",
    [
        "initialize_owned_torch_precision = None\n",
        "# initialize_owned_torch_precision(1, 'a')\n",
        "def f(:\n",
        "name = 'initialize_owned_torch_precision'\n",
    ],
)
def test_a_mention_or_unparsable_module_is_not_ownership(project_tmp: Path, source: str) -> None:
    root = make_root(project_tmp)
    unowned = _module_directory(project_tmp, {"sam_count_dump": source})
    report = run_preflight(
        root, write_profile(root), binding(), probes=Doubles().probes(), module_directory=unowned
    )
    assert_refused(report, "precision", "precision_not_owned")


def test_in_process_models_with_different_tf32_policies_are_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    names = [SAM_PROFILE, TF32_PROFILE]
    profile = write_profile(root, runtime_profiles=names)
    report = run(root, profile, binding(runtime_profiles=tuple(names)))
    assert_refused(report, "precision", "precision_policy_mixed")
    same = write_profile(root, runtime_profiles=[TF32_PROFILE])
    assert rows(run(root, same, binding(runtime_profiles=(TF32_PROFILE,))))["precision"].status == (
        "pass"
    )


# --- outputs ---------------------------------------------------------------------------------


def test_an_absent_or_empty_output_is_fresh(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root, outputs=["runs/preflight/dir"])
    run_binding = binding(outputs=("runs/preflight/dir",))
    assert run(root, profile, run_binding).passed
    (root / "runs" / "preflight" / "dir").mkdir(parents=True)
    report = run(root, profile, run_binding)
    assert rows(report)["outputs"].status == "pass" and "fresh" in rows(report)["outputs"].detail


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_an_existing_output_is_refused_unless_the_entry_point_resumes(
    project_tmp: Path, kind: str
) -> None:
    root = make_root(project_tmp)
    target = root / OUT
    target.parent.mkdir(parents=True)
    if kind == "file":
        target.write_text("old", encoding="utf-8")
    else:
        target.mkdir()
        (target / "old.txt").write_text("old", encoding="utf-8")
    report = run(root, write_profile(root), binding())
    assert_refused(report, "outputs", "output_not_fresh")
    # A resume flag alone is not enough: the entry point must define "the same run".
    report = run(root, write_profile(root), binding(resume=True))
    assert_refused(report, "outputs", "resume_identity_unavailable")


def test_a_resumed_output_must_belong_to_the_same_run_identity(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    target = root / OUT
    target.parent.mkdir(parents=True)
    target.write_text("old", encoding="utf-8")
    profile = write_profile(root)
    seen: list[Path] = []

    def same(path: Path) -> str | None:
        seen.append(path)
        return None

    ok = run(root, profile, binding(resume=True, resume_identity=same))
    assert ok.passed and seen == [target] and "resume allowed" in rows(ok)["outputs"].detail
    other = run(
        root,
        profile,
        binding(resume=True, resume_identity=lambda _p: "manifest names another set"),
    )
    assert_refused(other, "outputs", "output_resume_identity_mismatch")
    assert "manifest names another set" in rows(other)["outputs"].detail


@pytest.mark.parametrize("output", [".tmp/out", "models/out", "../out", "configs/out"])
def test_an_output_outside_runs_is_refused(project_tmp: Path, output: str) -> None:
    root = make_root(project_tmp)
    outputs = [output]
    names: dict[str, Any] = {"outputs": outputs}
    if output.startswith(".."):
        report = run(root, write_profile(root, **names), binding(outputs=(output,)))
        assert_refused(report, "profile", "preflight_profile_invalid")
        return
    report = run(root, write_profile(root, **names), binding(outputs=(output,)))
    assert_refused(report, "outputs", "output_path_refused")


# --- credentials: existence only -------------------------------------------------------------


def test_a_required_key_file_must_exist_and_its_content_is_never_read(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root, required_credentials=[CREDENTIAL])
    report = run(root, profile, binding())
    assert_refused(report, "credentials", f"credential_missing: {CREDENTIAL}")
    key = root / ".secrets" / "huggingface.token"
    key.parent.mkdir()
    key.write_text("DUMMY-KEY-SENTINEL", encoding="utf-8")  # owned dummy, never a real key

    def guarded(original: Callable[..., Any]) -> Callable[..., Any]:
        def read(path: Path, *args: Any, **kwargs: Any) -> Any:
            if ".secrets" in path.parts:
                raise AssertionError("a key file's content was read")
            return original(path, *args, **kwargs)

        return read

    monkeypatch.setattr(Path, "read_text", guarded(Path.read_text))
    monkeypatch.setattr(Path, "read_bytes", guarded(Path.read_bytes))
    monkeypatch.setattr(Path, "open", guarded(Path.open))
    report = run(root, profile, binding())
    assert rows(report)["credentials"].status == "pass"
    assert "DUMMY-KEY-SENTINEL" not in report.render()


def test_a_credential_the_runtime_profile_does_not_configure_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, required_credentials=["gemini"]), binding())
    assert_refused(report, "credentials", "credential_not_configured: gemini")


@pytest.mark.parametrize(
    "name", ["editor_route:flux-1.a", "openai_images_route:Route_2", "generation_gemini_x-y"]
)
def test_every_credential_key_the_loader_can_produce_can_be_required(
    project_tmp: Path, name: str
) -> None:
    root = make_root(project_tmp)
    loaded = load_preflight_profile(
        ProjectPaths(root), write_profile(root, required_credentials=[name])
    )
    key = root / ".secrets" / "route.key"
    key.parent.mkdir()
    key.write_text("DUMMY", encoding="utf-8")  # owned dummy, never a real key
    configured = SimpleNamespace(credential_paths={name: key})
    checked = gpu_preflight._check_credentials(loaded, [configured])  # type: ignore[list-item]
    assert checked.status == "pass"
    key.unlink()
    missing = gpu_preflight._check_credentials(loaded, [configured])  # type: ignore[list-item]
    assert missing.status == "fail" and f"credential_missing: {name}" in missing.detail
    other = SimpleNamespace(credential_paths={"gemini": key})
    unconfigured = gpu_preflight._check_credentials(loaded, [other])  # type: ignore[list-item]
    assert f"credential_not_configured: {name}" in unconfigured.detail


@pytest.mark.parametrize("name", ["", ":route", "has space", "a/b", "x" * 193, "route:" + chr(233)])
def test_a_malformed_credential_name_is_refused_at_profile_load(
    project_tmp: Path, name: str
) -> None:
    root = make_root(project_tmp)
    report = run(root, write_profile(root, required_credentials=[name]), binding())
    assert_refused(report, "profile", "preflight_profile_refused")


# --- GPU lease and resident processes --------------------------------------------------------


def test_the_lease_probe_releases_the_lease_it_took(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    class Held:
        def __enter__(self) -> Held:
            events.append("held")
            return self

        def __exit__(self, *_: object) -> None:
            events.append("released")

    class Manager:
        def __init__(self, policy: object) -> None:
            events.append("policy")

        def acquire(self, gpu_ids: object) -> Held:
            events.append(f"acquire {list(gpu_ids)}")  # type: ignore[call-overload]
            return Held()

    monkeypatch.setattr(gpu_preflight, "GpuLeaseManager", Manager)
    gpu_preflight._probe_lease(project_tmp / "leases", (2, 3))
    assert events == ["policy", "acquire [2, 3]", "held", "released"]


def test_a_held_gpu_lease_is_reported_busy_without_waiting_or_stealing(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root)
    directory = root / ".tmp" / "gpu-leases"
    directory.mkdir(parents=True)
    holder = GpuLeaseManager(
        GpuLeasePolicy("dedicated", directory, None, label=DEFAULT_LEASE_LABEL)
    )
    lease = holder.acquire([0])
    try:
        # The real zero-wait probe, with only the nvidia-smi double.
        report = run_preflight(
            root,
            profile,
            binding(),
            probes=Probes(
                smi=lambda _t: idle_gpu(), group_verifiers=Doubles().probes().group_verifiers
            ),
        )
        assert_refused(report, "gpu_lease", "gpu_lease_busy")
        assert not lease.released  # the holder keeps its lease; nothing was stolen
    finally:
        lease.release()
    free = run_preflight(
        root,
        profile,
        binding(),
        probes=Probes(
            smi=lambda _t: idle_gpu(), group_verifiers=Doubles().probes().group_verifiers
        ),
    )
    assert rows(free)["gpu_lease"].status == "pass", free.render()


def test_a_lease_probe_failure_is_a_named_failure(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    for error in (GpuLeaseError("bad directory"), OSError("denied")):
        report = run(root, write_profile(root), binding(), Doubles(lease=error))
        assert_refused(report, "gpu_lease", "gpu_lease_unavailable")


def test_the_lease_directory_override_is_used(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    doubles = Doubles()
    profile = write_profile(root, gpu={"lease_directory": ".tmp/other-leases", "gpu_ids": [0, 1]})
    snapshot = SmiSnapshot((GpuState(0, "GPU-0", 0), GpuState(1, "GPU-1", 0)), ())
    doubles.snapshot = snapshot
    report = run(root, profile, binding(gpu_ids=(0, 1)), doubles)
    assert report.passed, report.render()
    assert doubles.leased == [(root / ".tmp" / "other-leases", (0, 1))]


def test_nvidia_smi_required_fails_and_optional_is_not_checked(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    gone = Doubles(snapshot=SmiUnavailableError("nvidia-smi was not found on PATH"))
    report = run(root, write_profile(root), binding(), gone)
    assert_refused(report, "gpu_processes", "nvidia_smi_unavailable")
    optional = write_profile(root, gpu={"nvidia_smi": "optional"})
    report = run(root, optional, binding(), Doubles(snapshot=SmiUnavailableError("absent")))
    item = rows(report)["gpu_processes"]
    assert item.status == "not_checked" and "absent" in item.detail and report.passed


def test_a_selected_gpu_that_is_not_visible_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root, gpu={"gpu_ids": [3]})
    report = run(root, profile, binding(gpu_ids=(3,)), Doubles())
    assert_refused(report, "gpu_processes", "gpu_not_visible: index 3")


def test_memory_in_use_above_the_profile_limit_is_refused(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    busy = Doubles(snapshot=idle_gpu(memory_used_mib=600))
    assert_refused(
        run(root, write_profile(root), binding(), busy), "gpu_processes", "gpu_memory_in_use"
    )
    # Non-default override: a higher limit accepts the same state.
    roomy = write_profile(root, gpu={"max_used_memory_mib": 600})
    assert run(root, roomy, binding(), busy).passed


def test_the_memory_limit_is_inclusive_at_its_boundary(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    profile = write_profile(root, gpu={"max_used_memory_mib": 512})
    assert run(root, profile, binding(), Doubles(snapshot=idle_gpu(memory_used_mib=512))).passed
    over = Doubles(snapshot=idle_gpu(memory_used_mib=513))
    assert_refused(run(root, profile, binding(), over), "gpu_processes", "gpu_memory_in_use")


def test_a_resident_gpu_process_is_refused_unless_the_profile_allows_it(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    resident = SmiSnapshot(
        idle_gpu().gpus,
        (
            ResidentProcess("GPU-0", "123", "C:\\Program Files\\Python\\Python.exe"),
            ResidentProcess("GPU-9", "5", "other-gpu.exe"),
        ),
    )
    report = run(root, write_profile(root), binding(), Doubles(snapshot=resident))
    assert_refused(report, "gpu_processes", "gpu_process_resident: pid 123 python.exe on GPU 0")
    assert "other-gpu.exe" not in rows(report)["gpu_processes"].detail
    allowed = write_profile(root, gpu={"allowed_resident_processes": ["Python.EXE"]})
    assert run(root, allowed, binding(), Doubles(snapshot=resident)).passed


@pytest.mark.parametrize("reported", ["[N/A]", "[Not Found]", "", "  "])
def test_a_resident_process_with_an_unreported_name_fails_closed(
    project_tmp: Path, reported: str
) -> None:
    root = make_root(project_tmp)
    snapshot = SmiSnapshot(idle_gpu().gpus, (ResidentProcess("GPU-0", "6", reported),))
    # Even a profile that allows every named process cannot allow an unnamed one.
    allowing = write_profile(root, gpu={"allowed_resident_processes": ["python.exe"]})
    report = run(root, allowing, binding(), Doubles(snapshot=snapshot))
    assert_refused(report, "gpu_processes", "gpu_process_resident: pid 6")
    assert "on GPU 0" in rows(report)["gpu_processes"].detail


# --- nvidia-smi: read-only queries, bounded, never a signal ----------------------------------


def _fake_run(
    stdout_by_query: dict[str, str], calls: list[list[str]], returncode: int = 0
) -> Callable[..., Any]:
    def fake(arguments: list[str], **kwargs: Any) -> Any:
        calls.append(arguments)
        assert kwargs["timeout"] == 3.5 and kwargs["capture_output"] is True
        assert set(kwargs["env"]) <= set(gpu_preflight.SMI_ENVIRONMENT_NAMES)
        query = next(item for item in arguments if item.startswith("--query"))
        return SimpleNamespace(returncode=returncode, stdout=stdout_by_query[query])

    return fake


def test_query_nvidia_smi_uses_only_the_two_read_only_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(shutil, "which", lambda _name: "nvidia-smi")
    answers = {
        "--query-gpu=index,uuid,memory.used": "0, GPU-a, 812\n1, GPU-b, 0\n",
        "--query-compute-apps=gpu_uuid,pid,process_name": "GPU-a, 42, C:\\x\\app.exe\n",
    }
    monkeypatch.setattr(subprocess, "run", _fake_run(answers, calls))
    snapshot = gpu_preflight.query_nvidia_smi(3.5)
    assert snapshot.gpus == (GpuState(0, "GPU-a", 812), GpuState(1, "GPU-b", 0))
    assert snapshot.processes == (ResidentProcess("GPU-a", "42", "C:\\x\\app.exe"),)
    assert [call[1] for call in calls] == [
        "--query-gpu=index,uuid,memory.used",
        "--query-compute-apps=gpu_uuid,pid,process_name",
    ]
    assert all(call[2] == "--format=csv,noheader,nounits" and len(call) == 3 for call in calls)


def test_nvidia_smi_environment_forwards_program_files_and_nothing_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Without ProgramFiles the Windows nvidia-smi cannot initialise NVML (exit 255).
    monkeypatch.setenv("ProgramFiles", "C:\\Program Files")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-forwarded")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-forwarded")
    environment = gpu_preflight._smi_environment()
    assert environment["ProgramFiles"] == "C:\\Program Files"
    assert "ANTHROPIC_API_KEY" not in environment and "GEMINI_API_KEY" not in environment
    assert set(environment) <= set(gpu_preflight.SMI_ENVIRONMENT_NAMES)


def test_query_nvidia_smi_keeps_a_process_path_with_a_comma_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: "nvidia-smi")
    answers = {
        "--query-gpu=index,uuid,memory.used": "0, GPU-a, 812\n",
        "--query-compute-apps=gpu_uuid,pid,process_name": "GPU-a, 42, D:\\Tools, Apps\\py.exe\n",
    }
    monkeypatch.setattr(subprocess, "run", _fake_run(answers, []))
    snapshot = gpu_preflight.query_nvidia_smi(3.5)
    assert snapshot.processes == (ResidentProcess("GPU-a", "42", "D:\\Tools, Apps\\py.exe"),)


@pytest.mark.parametrize("failure", ["missing", "exit", "timeout", "oserror", "garbled"])
def test_query_nvidia_smi_failures_are_named_not_crashes(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    import subprocess

    monkeypatch.setattr(shutil, "which", lambda _n: None if failure == "missing" else "nvidia-smi")

    def fake(arguments: list[str], **_kwargs: Any) -> Any:
        if failure == "timeout":
            raise subprocess.TimeoutExpired(arguments, 1.0)
        if failure == "oserror":
            raise OSError("denied")
        if failure == "exit":
            return SimpleNamespace(returncode=255, stdout="")
        return SimpleNamespace(returncode=0, stdout="not-a-number, x\n")

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(SmiUnavailableError):
        gpu_preflight.query_nvidia_smi(1.0)


# --- the GPUs a run really uses bind the lease and resident checks (fix round 1, F1) ----------

EDITOR_PROFILE = "configs/services/editor-sdxl.example.yaml"
VLM_PROFILE = "configs/services/vlm.example.yaml"
EXTERNAL_PROFILE = "configs/external-qwen.example.yaml"
OCR_PROFILE = "configs/services/ocr-surya-dev-8gb.example.yaml"

# Every local-GPU run kind: the tracked runtime profiles and groups its entry point binds.
LOCAL_GPU_RUNS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "sam_count_dump": ((SAM_PROFILE,), ("sam3",)),
    "count_verifier_qualification": ((SAM_PROFILE,), ("sam3",)),
    "qwen21_condition_size_compare": ((EDITOR_PROFILE,), ("editor_local",)),
    "wp10_vlm_live_requalification": ((VLM_PROFILE,), ("vlm_qwen_gguf",)),
    "wp13_qwen_live": ((VLM_PROFILE,), ("vlm_qwen_gguf",)),
    "wp8_editor_comparison": ((SAM_PROFILE, EDITOR_PROFILE), ("sam3", "editor_local")),
    "r3_e2e_count_sets": ((EDITOR_PROFILE,), ("editor_local",)),
    "r3_ocr_readers_live": ((OCR_PROFILE,), ("ocr_reader",)),
}


def _copy_profiles(root: Path, *profiles: str) -> None:
    for relative in profiles:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / relative, target)


def _entry_point_run(project_tmp: Path, kind: str) -> tuple[Path, RunBinding, tuple[int, ...]]:
    """A root and the binding the entry point of ``kind`` builds from its runtime profiles."""

    root = make_root(project_tmp)
    profiles, groups = LOCAL_GPU_RUNS[kind]
    _copy_profiles(root, *profiles)
    real = gpu_preflight.runtime_gpu_ids(root, profiles, groups)
    assert real, "the tracked runtime profiles select GPUs for this run kind"
    return (
        root,
        binding(run_kind=kind, runtime_profiles=profiles, groups=groups, gpu_ids=real),
        real,
    )


def _kind_profile(root: Path, run_binding: RunBinding, ids: list[int]) -> str:
    return write_profile(
        root,
        run_kind=run_binding.run_kind,
        runtime_profiles=list(run_binding.runtime_profiles),
        artifact_groups=list(run_binding.groups or ()),
        gpu={"gpu_ids": ids},
    )


def _visible(ids: tuple[int, ...]) -> SmiSnapshot:
    return SmiSnapshot(tuple(GpuState(i, f"GPU-{i}", 0) for i in ids), ())


def test_the_local_gpu_table_covers_every_local_gpu_run_kind() -> None:
    local = {name for name, spec in gpu_preflight.RUN_KINDS.items() if spec.local_gpu}
    assert set(LOCAL_GPU_RUNS) == local


@pytest.mark.parametrize("kind", sorted(LOCAL_GPU_RUNS))
def test_the_runtime_profiles_gpus_bind_the_lease_and_resident_checks(
    project_tmp: Path, kind: str
) -> None:
    root, run_binding, real = _entry_point_run(project_tmp, kind)
    doubles = Doubles(snapshot=_visible(real))
    report = run(root, _kind_profile(root, run_binding, list(real)), run_binding, doubles)
    assert rows(report)["binding"].status == "pass", report.render()
    assert rows(report)["gpu_lease"].status == "pass", report.render()
    assert doubles.leased[0][1] == real
    assert rows(report)["gpu_processes"].status == "pass", report.render()


@pytest.mark.parametrize("kind", sorted(LOCAL_GPU_RUNS))
def test_a_local_gpu_run_with_empty_wrong_or_undeclared_gpu_ids_is_refused(
    project_tmp: Path, kind: str
) -> None:
    root, run_binding, real = _entry_point_run(project_tmp, kind)
    visible = _visible(real + tuple(index + 1 for index in real))
    empty_profile = run(
        root, _kind_profile(root, run_binding, []), run_binding, Doubles(snapshot=visible)
    )
    assert_refused(empty_profile, "binding", "gpu_ids are empty for a run that loads")
    good = _kind_profile(root, run_binding, list(real))
    for undeclared in (None, ()):
        changed = binding(
            run_kind=kind,
            runtime_profiles=run_binding.runtime_profiles,
            groups=run_binding.groups,
            gpu_ids=undeclared,
        )
        doubles = Doubles(snapshot=visible)
        report = run(root, good, changed, doubles)
        assert_refused(report, "binding", "binding_mismatch")
    # The right count on another index would lease and inspect another GPU: refused.
    wrong = [index + 1 for index in real]
    report = run(
        root, _kind_profile(root, run_binding, wrong), run_binding, Doubles(snapshot=visible)
    )
    assert_refused(report, "binding", "gpu_ids differ")


@pytest.mark.parametrize("kind", sorted(LOCAL_GPU_RUNS))
def test_a_lease_held_on_the_runs_real_gpu_is_busy_for_every_local_gpu_entry_point(
    project_tmp: Path, kind: str
) -> None:
    root, run_binding, real = _entry_point_run(project_tmp, kind)
    profile = _kind_profile(root, run_binding, list(real))
    directory = root / ".tmp" / "gpu-leases"
    directory.mkdir(parents=True)
    holder = GpuLeaseManager(
        GpuLeasePolicy("dedicated", directory, None, label=DEFAULT_LEASE_LABEL)
    )
    snapshot = _visible(real)
    with holder.acquire(list(real)) as lease:
        report = run_preflight(
            root,
            profile,
            run_binding,
            probes=Probes(
                smi=lambda _t: snapshot, group_verifiers=Doubles().probes().group_verifiers
            ),
        )
        assert_refused(report, "gpu_lease", "gpu_lease_busy")
        assert not lease.released  # nothing was stolen


def test_a_run_that_loads_no_local_model_may_leave_its_gpu_ids_empty(project_tmp: Path) -> None:
    root = make_root(project_tmp)
    run_binding = binding(run_kind="generation_batch_measure", groups=(), gpu_ids=None)
    profile = write_profile(
        root, run_kind="generation_batch_measure", artifact_groups=[], gpu={"gpu_ids": []}
    )
    assert rows(run(root, profile, run_binding))["binding"].status == "pass"


def test_runtime_gpu_ids_reads_the_managed_sections_of_the_named_groups(
    project_tmp: Path,
) -> None:
    root = make_root(project_tmp)
    _copy_profiles(root, EDITOR_PROFILE, VLM_PROFILE, EXTERNAL_PROFILE)
    ids = gpu_preflight.runtime_gpu_ids
    assert ids(root, (SAM_PROFILE,), ("sam3",)) == (0,)
    assert ids(root, (VLM_PROFILE,), ("vlm_qwen_gguf",)) == (2,)
    assert ids(root, (EDITOR_PROFILE,), ("editor_local",)) == (1,)
    # Only the groups the run names count, and several profiles are united and sorted.
    assert ids(root, (VLM_PROFILE,), ("sam3", "editor_local")) == ()
    assert ids(root, (VLM_PROFILE, EDITOR_PROFILE, SAM_PROFILE), ("vlm_qwen_gguf",)) == (2,)
    assert ids(root, (EDITOR_PROFILE, SAM_PROFILE, VLM_PROFILE), ("sam3", "editor_local")) == (
        0,
        1,
    )
    # An external VLM selects no local GPU; an unloadable profile is None (its own row explains).
    assert ids(root, (EXTERNAL_PROFILE,), ("vlm_qwen_gguf",)) == ()
    assert ids(root, ("configs/absent.yaml",), ("sam3",)) is None


def test_a_group_verified_in_one_profile_and_not_checked_in_another_is_not_a_pass(
    project_tmp: Path,
) -> None:
    root = make_root(project_tmp)
    seen: list[Any] = []

    def verify(resolved: Any, _hashed: bool) -> str:
        seen.append(resolved)
        if len(seen) == 2:
            raise NotCheckedError("segmentation is an external service")
        return "snapshot verified"

    profile = write_profile(root, runtime_profiles=[SAM_PROFILE, TF32_PROFILE])
    both = binding(runtime_profiles=(SAM_PROFILE, TF32_PROFILE))
    report = run(root, profile, both, Doubles(verify=verify))
    item = rows(report)["artifacts:sam3"]
    assert item.status == "not_checked", report.render()
    assert "partly checked" in item.detail and "snapshot verified" in item.detail
    assert "external service" in item.detail


def test_an_unreadable_output_or_key_file_becomes_a_failed_row_not_a_traceback(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_root(project_tmp)
    (root / "runs" / "preflight" / "out.jsonl").mkdir(parents=True)
    original_iterdir = Path.iterdir

    def denied(self: Path) -> Any:
        if self.name == "out.jsonl":
            raise PermissionError("access denied")
        return original_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", denied)
    report = run(root, write_profile(root), binding())
    assert_refused(report, "outputs", "output_unreadable")

    key = root / ".secrets" / "hf.key"
    key.parent.mkdir(parents=True)
    key.write_text("dummy", encoding="utf-8")
    original_is_file = Path.is_file

    def hidden(self: Path) -> bool:
        if self.name == "hf.key":
            raise PermissionError("access denied")
        return original_is_file(self)

    monkeypatch.setattr(Path, "is_file", hidden)
    resolved = SimpleNamespace(credential_paths={CREDENTIAL: key})
    loaded = SimpleNamespace(profile=SimpleNamespace(required_credentials=(CREDENTIAL,)))
    item = gpu_preflight._check_credentials(loaded, [resolved])  # type: ignore[arg-type]
    assert item.status == "fail" and "credential_missing" in item.detail
