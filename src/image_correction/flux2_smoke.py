"""Bounded live qualification for FLUX.2 native-mask inference.

This module deliberately has no capability-minting function.  Its evidence is
useful for an internal WeeLLM evaluation only; production service admission
requires an independently reviewed service-concurrency gate.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, Self, cast

from PIL import Image, ImageChops, ImageStat
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait

from .concurrency import failure_cause
from .editor_model_packages import EditorModelPackageError
from .editor_package_identity import (
    EditorPackageIdentity,
    PackageIdentityError,
    configured_package_identity,
    require_package_identity,
    require_served_labels,
)
from .editor_process import (
    EditorProcessConfig,
    _process_tree_rss_bytes,
    project_editor_environment,
    project_editor_python,
)
from .editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
    SafetensorsPackageProof,
    preflight_safetensors_package,
)
from .flux2_artifacts import Flux2ArtifactBundle, verify_flux2_artifact_bundle
from .flux2_editor import (
    FLUX2_BACKEND_ID,
    FLUX2_PROVIDER_ID,
    FLUX2_RUNTIME_REVISION,
    Flux2BackendConfig,
    Flux2KleinNativeMaskBackend,
    Flux2RawInferenceItem,
)
from .local_editor import LocalEditorError
from .paths import ProjectPathError, resolve_project_path
from .process_origin import child_origin_refusal
from .qualification_settings import QualificationCriteria, qualification_from_runtime
from .qwen_smoke import (
    MissedSamples,
    _gpu_memory_snapshot,
    _process_rss_bytes,
    required_sample,
    sample_or_miss,
)
from .resource_envelope import (
    DeviceMemory,
    HostMemory,
    ResourceEnvelope,
    ResourceEnvelopeEvidence,
    ResourceInventory,
    ResourceInventoryProbe,
    evaluate_resource_envelope,
)
from .runtime_pins import RuntimePinError, verify_pinned_diffusers
from .sam3_process_ownership import (
    WindowsJob,
    WindowsOwnedProcess,
    establish_linux_parent_death,
    linux_process_group_ids,
)

_REPORT = "flux2-qualification.json"
_FAILURE = "flux2-qualification-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_CASE_NAMES = frozenset({"empty", "full", "partial", "batch_a", "batch_b"})
_CASE_GROUPS = (("full",), ("partial",), ("empty",), ("batch_a", "batch_b"))


class Flux2QualificationError(RuntimeError):
    """Redacted failure from a FLUX live qualification."""


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class Flux2RuntimeIdentity(_Model):
    """The child's runtime: streamed WeeLLM GGUF, or materialized Diffusers safetensors."""

    provider_id: Literal["weellm_diffusers", "diffusers_local"]
    runtime_revision: str = Field(min_length=1, max_length=128)
    weellm_version: Literal["0.1.0"] | None
    diffusers_version: Literal["0.41.0.dev0"]
    torch_version: str = Field(min_length=1, max_length=128)
    torch_cuda_version: str = Field(min_length=1, max_length=64)
    gpu_id: StrictInt = Field(ge=0)
    gpu_name: str = Field(min_length=1, max_length=256)
    gpu_memory_total_mib: StrictInt = Field(ge=1)
    driver_version: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def require_one_runtime(self) -> Self:
        if (self.provider_id, self.runtime_revision, self.weellm_version is not None) not in {
            (FLUX2_PROVIDER_ID, FLUX2_RUNTIME_REVISION, True),
            (SAFETENSORS_PROVIDER_ID, SAFETENSORS_RUNTIME_REVISION, False),
        }:
            raise ValueError("FLUX child runtime identity is inconsistent")
        return self


class Flux2CaseEvidence(_Model):
    name: Literal["empty", "full", "partial", "batch_a", "batch_b"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mask_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_file: str = Field(pattern=r"^candidate-[a-z_]+\.png$")
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    elapsed_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    mean_absolute_error: StrictFloat = Field(ge=0, le=255)
    inside_mask_mae: StrictFloat | None = Field(default=None, ge=0, le=255)
    outside_mask_mae: StrictFloat | None = Field(default=None, ge=0, le=255)
    raw_candidate_retained: Literal[True]
    client_postprocessing: Literal["none"]


class Flux2CallEvidence(_Model):
    # Protocol-bound: the live smoke sends at most two cases in one native-list call, and the
    # batch size is the number of cases it names.
    case_names: tuple[str, ...] = Field(min_length=1, max_length=2)
    batch_size: StrictInt = Field(ge=1, le=2)
    native_list_inputs: Literal[True]
    single_pipeline_call: Literal[True]
    started_monotonic: StrictFloat = Field(ge=0)
    ended_monotonic: StrictFloat = Field(ge=0)

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        if len(self.case_names) != self.batch_size or self.ended_monotonic < self.started_monotonic:
            raise ValueError("FLUX call evidence is inconsistent")
        return self


class Flux2GenerationEvidence(_Model):
    """Evidence from one production-shaped, single-call transient child."""

    runtime: Flux2RuntimeIdentity
    precision_owner: dict[str, object]
    cases: tuple[Flux2CaseEvidence, ...]
    call: Flux2CallEvidence
    inference_complete: Literal[True]
    core_unloaded: Literal[True]

    @model_validator(mode="after")
    def validate_generation(self) -> Self:
        from .resources import validate_precision_owner

        validate_precision_owner(
            self.precision_owner, cast(bool, self.precision_owner.get("policy"))
        )
        names = tuple(item.name for item in self.cases)
        if names != self.call.case_names or names not in _CASE_GROUPS:
            raise ValueError("FLUX transient generation evidence is inconsistent")
        return self


class Flux2ChildEvidence(_Model):
    runtime: Flux2RuntimeIdentity
    precision_owners: tuple[dict[str, object], ...]
    cases: tuple[Flux2CaseEvidence, ...]
    calls: tuple[Flux2CallEvidence, ...]
    inference_complete: Literal[True]
    core_unloaded: Literal[True]

    @model_validator(mode="after")
    def validate_completion(self) -> Self:
        _validate_precision_owners(self.precision_owners, self.calls)
        if {item.name for item in self.cases} != _CASE_NAMES:
            raise ValueError("FLUX evaluation has incomplete cases")
        batches = [item for item in self.calls if item.batch_size == 2]
        if len(batches) != 1 or set(batches[0].case_names) != {"batch_a", "batch_b"}:
            raise ValueError("FLUX evaluation lacks a true two-item microbatch")
        return self


def _validate_precision_owners(
    owners: tuple[dict[str, object], ...], calls: tuple[Flux2CallEvidence, ...]
) -> None:
    from .resources import validate_precision_owner

    if (
        len(owners) != len(calls)
        or len(calls) != len(_CASE_GROUPS)
        or {call.case_names for call in calls} != set(_CASE_GROUPS)
    ):
        raise ValueError("FLUX ownership must bind each transient call in order")
    for owner in owners:
        validate_precision_owner(owner, cast(bool, owners[0].get("policy")))
    if len({owner["owner_id"] for owner in owners}) != len(owners):
        raise ValueError("FLUX transient calls require distinct process ownership")


class GpuSample(_Model):
    index: StrictInt = Field(ge=0)
    name: str = Field(min_length=1, max_length=256)
    memory_total_mib: StrictInt = Field(ge=1)
    memory_used_mib: StrictInt = Field(ge=0)
    driver_version: str = Field(min_length=1, max_length=64)


class Flux2QualificationReport(_Model):
    qualification: QualificationCriteria
    precision_owners: tuple[dict[str, object], ...]
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live"]
    test: Literal["flux2_native_mask_qualification"]
    passed: Literal[True]
    production_capability_minted: Literal[False]
    backend_id: Literal["flux2_klein_native_mask"]
    # R2 P4a (D3): the labels are exactly those of the recorded package identity, which
    # pins the approved GGUF bundle or a reviewed safetensors package.
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    artifact_manifest_sha256s: tuple[str, ...] = Field(min_length=1, max_length=4)
    package_identity: EditorPackageIdentity
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    resource_envelope: ResourceEnvelopeEvidence
    source_file: Literal["source.png"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_width: StrictInt = Field(ge=16)
    source_height: StrictInt = Field(ge=16)
    mask_convention: Literal["white pixels identify editable source pixels"]
    pixel_exact_supported: Literal[False]
    references_supported: Literal[False]
    raw_candidate_only: Literal[True]
    cases: tuple[Flux2CaseEvidence, ...]
    calls: tuple[Flux2CallEvidence, ...]
    compatible_two_item_microbatch_observed: Literal[True]
    service_concurrency_proven: Literal[False]
    baseline_gpu: GpuSample
    peak_gpu_used_mib: StrictInt = Field(ge=0)
    after_gpu: GpuSample
    child_peak_rss_bytes: StrictInt = Field(ge=1)
    # Board samples that did not answer; None in a record written before they were counted.
    missed_gpu_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    process_reaped: Literal[True]
    resource_returned: Literal[True]
    process_teardown_complete: Literal[True]
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def require_truthful_evidence(self) -> Self:
        _validate_precision_owners(self.precision_owners, self.calls)
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        if self.artifact_manifest_sha256s != self.package_identity.manifest_sha256s:
            raise ValueError("FLUX report manifests differ from its package identity")
        cases = {item.name: item for item in self.cases}
        if set(cases) != _CASE_NAMES:
            raise ValueError("FLUX report has incomplete cases")
        if cases["empty"].mean_absolute_error > self.qualification.empty_mask_max_mae:
            raise ValueError("empty-mask behavior did not preserve the source closely enough")
        if cases["full"].mean_absolute_error < self.qualification.edit_region_min_mae:
            raise ValueError("full-mask behavior did not demonstrate an edit")
        for name in ("partial", "batch_a", "batch_b"):
            case = cases[name]
            if (
                case.inside_mask_mae is None
                or case.outside_mask_mae is None
                or case.inside_mask_mae < self.qualification.edit_region_min_mae
                or case.outside_mask_mae > self.qualification.outside_mask_max_mae
            ):
                raise ValueError("partial-mask preservation evidence is insufficient")
        if any(
            case.width != self.source_width
            or case.height != self.source_height
            or case.source_sha256 != self.source_sha256
            for case in self.cases
        ):
            raise ValueError("FLUX output geometry or source identity changed")
        if not any(call.batch_size == 2 for call in self.calls):
            raise ValueError("FLUX report lacks microbatch evidence")
        if (
            self.after_gpu.memory_used_mib
            > self.baseline_gpu.memory_used_mib + self.qualification.vram_return_tolerance_mib
        ):
            raise ValueError("FLUX VRAM did not return near baseline")
        return self


@dataclass(frozen=True, slots=True)
class Flux2QualificationPlan:
    qualification: QualificationCriteria
    project_root: Path
    output_directory: Path
    source_path: Path
    source_sha256: str
    masks: Mapping[str, Path]
    prompt: str
    backend: Flux2BackendConfig
    timeout_seconds: float


@dataclass(frozen=True, slots=True)
class Flux2QualificationProcessEvidence:
    child: Flux2ChildEvidence
    baseline_gpu: GpuSample
    peak_gpu_used_mib: int
    after_gpu: GpuSample
    child_peak_rss_bytes: int
    process_reaped: bool
    resource_returned: bool
    missed_gpu_samples: int


class QualificationRunner(Protocol):
    @property
    def teardown_complete(self) -> bool: ...

    def run(self) -> Flux2QualificationProcessEvidence: ...

    def close(self) -> None: ...


class SubprocessFlux2QualificationRunner:
    """Run each mask group in a fresh one-call child and reap every child."""

    def __init__(self, plan: Flux2QualificationPlan, process: EditorProcessConfig) -> None:
        self.plan = plan
        self.process = process
        self._misses = MissedSamples(plan.qualification.max_consecutive_missed_samples)
        self._child: subprocess.Popen[bytes] | WindowsOwnedProcess | None = None
        self._job: WindowsJob | None = None
        self._log: Any | None = None
        self._closed = False

    @property
    def teardown_complete(self) -> bool:
        return self._closed and self._child is None and self._job is None and self._log is None

    def run(self) -> Flux2QualificationProcessEvidence:
        if self._closed or self._child is not None:
            raise Flux2QualificationError("FLUX qualification runner cannot be reused")
        baseline = self._required_gpu_sample()
        samples = [baseline]
        rss: list[int] = []
        generations: list[Flux2GenerationEvidence] = []
        all_reaped = True
        all_returned = True
        try:
            for case_names in _CASE_GROUPS:
                generation, generation_rss, generation_samples, reaped, returned = (
                    self._run_generation(case_names, baseline)
                )
                generations.append(generation)
                rss.extend(generation_rss)
                samples.extend(generation_samples)
                all_reaped = all_reaped and reaped
                all_returned = all_returned and returned
        finally:
            self.close()
        after = self._required_gpu_sample()
        samples.append(after)
        deadline = time.monotonic() + self.process.shutdown_seconds + self.process.kill_seconds
        while (
            not _resources_returned(
                baseline,
                after,
                qualification=self.plan.qualification,
            )
            and time.monotonic() < deadline
        ):
            time.sleep(0.2)
            newer = self._gpu_sample_or_miss()
            if newer is not None:
                after = newer
                samples.append(after)
        runtimes = {generation.runtime for generation in generations}
        if len(runtimes) != 1:
            raise Flux2QualificationError("FLUX transient children used different runtimes")
        child = Flux2ChildEvidence(
            precision_owners=tuple(generation.precision_owner for generation in generations),
            runtime=generations[0].runtime,
            cases=tuple(case for generation in generations for case in generation.cases),
            calls=tuple(generation.call for generation in generations),
            inference_complete=True,
            core_unloaded=True,
        )
        return Flux2QualificationProcessEvidence(
            child=child,
            baseline_gpu=baseline,
            peak_gpu_used_mib=max(sample.memory_used_mib for sample in samples),
            after_gpu=after,
            child_peak_rss_bytes=max(rss, default=1),
            process_reaped=self.teardown_complete and all_reaped,
            resource_returned=(
                all_returned
                and _resources_returned(
                    baseline,
                    after,
                    qualification=self.plan.qualification,
                )
                and all_reaped
            ),
            missed_gpu_samples=self._misses.total,
        )

    def _gpu_sample_or_miss(self) -> GpuSample | None:
        return sample_or_miss(
            lambda: _gpu_sample(self.plan.backend), self._misses, Flux2QualificationError
        )

    def _required_gpu_sample(self) -> GpuSample:
        return required_sample(
            lambda: _gpu_sample(self.plan.backend),
            self._misses,
            Flux2QualificationError,
            poll_seconds=0.2,
        )

    def _run_generation(
        self, case_names: tuple[str, ...], baseline: GpuSample
    ) -> tuple[Flux2GenerationEvidence, list[int], list[GpuSample], bool, bool]:
        suffix = "-".join(case_names)
        launch = self.plan.output_directory / f"flux2-launch-{suffix}.json"
        _write_new_json(launch, _launch_payload(self.plan, case_names))
        self._log = (self.plan.output_directory / f"flux2-child-{suffix}.log").open("xb")
        samples: list[GpuSample] = []
        missed_before = self._misses.total
        rss: list[int] = []
        pid: int | None = None
        try:
            if sys.platform == "win32":
                self._job = WindowsJob()
            elif sys.platform != "linux":
                raise Flux2QualificationError("FLUX qualification supports Windows and Linux")
            argv = [
                str(project_editor_python(self.plan.project_root)),
                "-m",
                "image_correction.flux2_smoke",
                "--qualification-child",
                "--parent-pid",
                str(os.getpid()),
                "--launch",
                str(launch),
            ]
            if self._job is not None:
                self._child = self._job.spawn_project_python(
                    project_root=self.plan.project_root,
                    argv=argv,
                    cwd=self.plan.project_root,
                    env=project_editor_environment(self.process),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=self._log,
                    creationflags=_creation_flags(),
                    cleanup_timeout_seconds=(
                        self.process.shutdown_seconds + self.process.kill_seconds
                    ),
                )
            else:
                self._child = subprocess.Popen(
                    argv,
                    cwd=self.plan.project_root,
                    env=project_editor_environment(self.process),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=self._log,
                    shell=False,
                    close_fds=True,
                    creationflags=_creation_flags(),
                    start_new_session=True,
                )
            pid = self._child.pid
            observed_process_ids: set[int] = {pid}
            deadline = time.monotonic() + self.plan.timeout_seconds
            while self._child.poll() is None:
                if time.monotonic() >= deadline:
                    raise TimeoutError("FLUX qualification child exceeded its deadline")
                owned_process_ids = (
                    self._job.process_ids()
                    if self._job is not None
                    else linux_process_group_ids(self._child.pid)
                )
                observed_process_ids.update(owned_process_ids)
                current_rss = _process_tree_rss_bytes(owned_process_ids)
                if current_rss is not None:
                    rss.append(current_rss)
                    if current_rss > self.plan.backend.ram_budget_bytes:
                        _write_new_json(
                            self.plan.output_directory / f"flux2-resource-limit-{suffix}.json",
                            {
                                "schema_version": "0.1",
                                "limit": "process_tree_rss",
                                "observed_bytes": current_rss,
                                "budget_bytes": self.plan.backend.ram_budget_bytes,
                                "process_terminated": True,
                            },
                        )
                        raise Flux2QualificationError("FLUX qualification exceeded its RAM budget")
                current_gpu = self._gpu_sample_or_miss()
                if current_gpu is not None:
                    samples.append(current_gpu)
                time.sleep(0.2)
            if self._child.wait(timeout=bounded_wait(self.process.kill_seconds)) != 0:
                raise Flux2QualificationError(f"FLUX qualification child failed at {suffix}")
            generation = _read_json(
                self.plan.output_directory / _generation_report_name(case_names),
                Flux2GenerationEvidence,
            )
            from .resources import precision_owner_in_tree, validate_precision_owner

            validate_precision_owner(generation.precision_owner, self.plan.backend.allow_tf32)
            if not precision_owner_in_tree(generation.precision_owner, observed_process_ids):
                raise Flux2QualificationError(
                    "FLUX ownership belongs to a process outside the child tree"
                )
        finally:
            self._reap_active_child()
        # The child is the only phase visible here: it loads, runs its one inference call and
        # reports once at the end. One answer from before the model loads therefore passes.
        if not samples and self._misses.total > missed_before:
            raise Flux2QualificationError("no GPU sample answered while the FLUX child ran")
        after = self._required_gpu_sample()
        samples.append(after)
        deadline = time.monotonic() + self.process.shutdown_seconds + self.process.kill_seconds
        while (
            not _resources_returned(
                baseline,
                after,
                qualification=self.plan.qualification,
            )
            and time.monotonic() < deadline
        ):
            time.sleep(0.2)
            newer = self._gpu_sample_or_miss()
            if newer is not None:
                after = newer
                samples.append(after)
        reaped = pid is not None and _process_rss_bytes(pid) is None
        return (
            generation,
            rss,
            samples,
            reaped,
            _resources_returned(
                baseline,
                after,
                qualification=self.plan.qualification,
            )
            and reaped,
        )

    def close(self) -> None:
        if self._closed and self._child is None and self._job is None and self._log is None:
            return
        self._closed = True
        self._reap_active_child()

    def _reap_active_child(self) -> None:
        child = self._child
        failure: BaseException | None = None
        owned_closed = not isinstance(child, WindowsOwnedProcess)
        try:
            if child is not None and child.poll() is None:
                if self._job is not None:
                    self._job.terminate()
                elif sys.platform == "linux":
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGTERM)
                else:
                    child.terminate()
                try:
                    child.wait(timeout=bounded_wait(self.process.shutdown_seconds))
                except subprocess.TimeoutExpired:
                    if sys.platform == "linux":
                        with suppress(ProcessLookupError):
                            os.killpg(child.pid, signal.SIGKILL)
                    else:
                        child.kill()
                    child.wait(timeout=bounded_wait(self.process.kill_seconds))
            if child is not None:
                child.wait(timeout=bounded_wait(self.process.kill_seconds))
        except BaseException as error:
            failure = error
        finally:
            if isinstance(child, WindowsOwnedProcess):
                try:
                    child.close()
                    owned_closed = True
                except BaseException as error:
                    failure = failure or error
            if self._job is not None:
                try:
                    self._job.close()
                    self._job = None
                except BaseException as error:
                    failure = failure or error
            if self._log is not None:
                try:
                    self._log.close()
                    self._log = None
                except BaseException as error:
                    failure = failure or error
            if child is None:
                self._child = None
            elif owned_closed:
                try:
                    if child.poll() is not None:
                        self._child = None
                except BaseException as error:
                    failure = failure or error
        if failure is not None:
            raise failure


RunnerFactory = Callable[[Flux2QualificationPlan, EditorProcessConfig], QualificationRunner]


def run_flux2_live_qualification(
    resolved: object,
    source_image: str | Path,
    output_directory: str | Path,
    *,
    prompt: str | None = None,
    runner_factory: RunnerFactory = SubprocessFlux2QualificationRunner,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Flux2QualificationReport:
    """Run a bounded GPU qualification; it never mints service capability by itself."""

    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if paths is None or local is None or local.deployment_mode != "managed_local":
        raise Flux2QualificationError("FLUX qualification requires a managed local profile")
    if local.backend != "flux2_klein_native_mask" or local.device != "cuda":
        raise Flux2QualificationError(
            "FLUX qualification requires the configured CUDA FLUX backend"
        )
    prompt_limit = getattr(local, "max_prompt_characters", None)
    if (
        not isinstance(prompt, str)
        or not prompt.strip()
        or not isinstance(prompt_limit, int)
        or isinstance(prompt_limit, bool)
        or len(prompt) > prompt_limit
    ):
        raise Flux2QualificationError(
            "FLUX qualification requires a prompt within the configured bound"
        )
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((local.allow_tf32,), "flux2_qualification")
    from .editor_service import editor_resource_envelope_from_settings

    resource_envelope = editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
    )
    try:
        source_path = resolve_project_path(
            paths.root, source_image, approved_directories={"runs"}, require_exists=True
        )
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise Flux2QualificationError(
            "FLUX qualification paths must be project-local runs"
        ) from error
    if source_path.is_symlink() or not source_path.is_file():
        raise Flux2QualificationError("FLUX qualification source is not a regular file")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise Flux2QualificationError("FLUX qualification output directory must be empty")
    bundle = _verified_package(paths, local)
    identity = _configured_identity(paths, local)
    backend = _backend_config(paths.root, bundle, local)
    process = _process_config(paths.root, backend, local)
    source_bytes, width, height = _normalize_source(source_path.read_bytes(), backend)
    _write_new_bytes(output / "source.png", source_bytes)
    masks = _write_masks(output, width, height)
    plan = Flux2QualificationPlan(
        project_root=paths.root,
        output_directory=output,
        source_path=output / "source.png",
        source_sha256=_sha256(source_bytes),
        masks=masks,
        prompt=prompt.strip(),
        backend=backend,
        # The one-call child imports, loads and edits: bound it by startup plus inference.
        timeout_seconds=float(local.end_to_end_deadline_seconds),
        qualification=qualification_from_runtime(resolved),
    )
    runner = runner_factory(plan, process)
    evidence: Flux2QualificationProcessEvidence | None = None
    failure: BaseException | None = None
    try:
        evidence = runner.run()
    except BaseException as error:
        failure = error
    finally:
        runner.close()
    if failure is not None:
        _write_failure(
            output, type(failure).__name__, runner.teardown_complete, failure_cause(failure)
        )
        if isinstance(failure, Exception):
            raise Flux2QualificationError("FLUX qualification failed") from failure
        raise failure
    assert evidence is not None
    if not evidence.process_reaped or not evidence.resource_returned:
        # The step's own error is raised below: there is no other error to name.
        _write_failure(output, "ResourceReturnError", runner.teardown_complete, ())
        raise Flux2QualificationError("FLUX qualification resources did not return")
    try:
        from .resources import validate_precision_owner

        for owner in evidence.child.precision_owners:
            validate_precision_owner(owner, backend.allow_tf32)
        if (evidence.child.runtime.provider_id, evidence.child.runtime.runtime_revision) != (
            identity.provider_id,
            identity.runtime_revision,
        ):
            raise Flux2QualificationError("FLUX child ran another runtime than its package")
        report = Flux2QualificationReport(
            precision_owners=evidence.child.precision_owners,
            schema_version="0.1",
            evidence_type="gpu_live",
            test="flux2_native_mask_qualification",
            passed=True,
            production_capability_minted=False,
            backend_id=cast(Literal["flux2_klein_native_mask"], FLUX2_BACKEND_ID),
            provider_id=identity.provider_id,
            model_id=identity.model_id,
            model_revision=identity.model_revision,
            runtime_revision=identity.runtime_revision,
            artifact_manifest_sha256s=identity.manifest_sha256s,
            package_identity=identity,
            implementation_sha256=_implementation_sha256(),
            config_sha256=_config_sha256(backend),
            resource_envelope=ResourceEnvelopeEvidence.from_envelope(resource_envelope),
            source_file="source.png",
            source_sha256=plan.source_sha256,
            source_width=width,
            source_height=height,
            mask_convention="white pixels identify editable source pixels",
            pixel_exact_supported=False,
            references_supported=False,
            raw_candidate_only=True,
            cases=evidence.child.cases,
            calls=evidence.child.calls,
            compatible_two_item_microbatch_observed=True,
            service_concurrency_proven=False,
            baseline_gpu=evidence.baseline_gpu,
            peak_gpu_used_mib=evidence.peak_gpu_used_mib,
            after_gpu=evidence.after_gpu,
            child_peak_rss_bytes=evidence.child_peak_rss_bytes,
            missed_gpu_samples=evidence.missed_gpu_samples,
            process_reaped=True,
            resource_returned=True,
            process_teardown_complete=True,
            cloud_called=False,
            credential_loaded=False,
            qualification=qualification_from_runtime(resolved),
        )
        _write_new_json(output / _REPORT, report.model_dump(mode="json"))
        validate_flux2_qualification_report(resolved, output / _REPORT)
        return report
    except Exception as error:
        _write_failure(output, type(error).__name__, runner.teardown_complete, failure_cause(error))
        raise


def validate_flux2_qualification_report(
    resolved: object, report_path: str | Path
) -> Flux2QualificationReport:
    """Check report freshness without turning it into service capability evidence."""

    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if paths is None or local is None or local.backend != "flux2_klein_native_mask":
        raise Flux2QualificationError("FLUX report does not match configured backend")
    try:
        path = resolve_project_path(
            paths.root, report_path, approved_directories={"runs"}, require_exists=True
        )
    except ProjectPathError as error:
        raise Flux2QualificationError("FLUX report must be in runs") from error
    if path.is_symlink() or not path.is_file():
        raise Flux2QualificationError("FLUX report is not a regular file")
    bundle = _verified_package(paths, local)
    report = _read_json(path, Flux2QualificationReport)
    if report.qualification != qualification_from_runtime(resolved):
        raise Flux2QualificationError("qualification criteria differ from the configured profile")
    try:
        require_package_identity(report.package_identity, _configured_identity(paths, local))
    except PackageIdentityError as error:
        raise Flux2QualificationError(str(error)) from error
    _recompute_reported_resource_envelope(local, report.resource_envelope)
    backend = _backend_config(paths.root, bundle, local)
    if (
        report.implementation_sha256 != _implementation_sha256()
        or report.config_sha256 != _config_sha256(backend)
    ):
        raise Flux2QualificationError("FLUX report is stale")
    from .resources import validate_precision_owner

    try:
        for owner in report.precision_owners:
            validate_precision_owner(owner, backend.allow_tf32)
    except ValueError as error:
        raise Flux2QualificationError("FLUX ownership differs from configured precision") from error
    if (
        local.source_max_side > max(report.source_width, report.source_height)
        or local.source_max_pixels > report.source_width * report.source_height
    ):
        # A profile may admit only geometry that its base qualification exercised.
        raise Flux2QualificationError(
            "FLUX profile source geometry exceeds the qualified base evidence"
        )
    source = resolve_project_path(
        paths.root,
        path.parent / report.source_file,
        approved_directories={"runs"},
        require_exists=True,
    )
    if source.is_symlink() or _sha256(source.read_bytes()) != report.source_sha256:
        raise Flux2QualificationError("FLUX source evidence changed")
    for case in report.cases:
        candidate = resolve_project_path(
            paths.root,
            path.parent / case.output_file,
            approved_directories={"runs"},
            require_exists=True,
        )
        mask = resolve_project_path(
            paths.root,
            path.parent / f"mask-{case.name}.png",
            approved_directories={"runs"},
            require_exists=True,
        )
        if (
            candidate.is_symlink()
            or mask.is_symlink()
            or _sha256(candidate.read_bytes()) != case.output_sha256
        ):
            raise Flux2QualificationError("FLUX raw candidate evidence changed")
        if _sha256(mask.read_bytes()) != case.mask_sha256:
            raise Flux2QualificationError("FLUX mask evidence changed")
    return cast(Flux2QualificationReport, report)


def _verified_package(paths: Any, local: Any) -> Flux2ArtifactBundle | SafetensorsPackageProof:
    """Verify the configured package offline: the GGUF bundle or a reviewed safetensors one."""

    selection = getattr(local, "safetensors_package", None)
    if selection is None:
        return verify_flux2_artifact_bundle(
            paths,
            component_snapshot_path=local.model_snapshot_path,
            transformer_gguf_path=local.transformer_gguf_path,
            text_encoder_gguf_path=local.text_encoder_gguf_path,
        )
    try:
        return preflight_safetensors_package(
            paths.root, selection, "flux2_klein_native_mask", local.dtype
        )
    except EditorModelPackageError as error:
        raise Flux2QualificationError("FLUX safetensors package is unavailable") from error


def _configured_identity(paths: Any, local: Any) -> EditorPackageIdentity:
    try:
        return configured_package_identity(paths, local)
    except PackageIdentityError as error:
        raise Flux2QualificationError(str(error)) from error


def _backend_config(
    root: Path,
    bundle: Flux2ArtifactBundle | SafetensorsPackageProof,
    settings: object,
) -> Flux2BackendConfig:
    names = (
        "device",
        "dtype",
        "gpu_ids",
        "source_min_side",
        "source_max_side",
        "source_max_pixels",
        "source_size_multiple",
        "inference_steps",
        "guidance_scale",
        "strength",
        "max_output_bytes",
        "max_prompt_characters",
        "enable_vae_tiling",
        "enable_vae_slicing",
        "weellm_prefetch",
        "weellm_cache_to_ram",
        "resources",
        "vram_budget_bytes",
    )
    values = {name: getattr(settings, name, None) for name in names}
    if any(value is None for value in values.values()) or not values["gpu_ids"]:
        raise Flux2QualificationError("managed FLUX settings are incomplete")
    resources = cast(Any, values["resources"])
    prompt_contract = getattr(settings, "prompt_contract", None)
    if prompt_contract is None:
        raise Flux2QualificationError("FLUX prompt contract is unavailable")
    selection = getattr(settings, "safetensors_package", None)
    if isinstance(bundle, SafetensorsPackageProof) != (selection is not None):
        raise Flux2QualificationError("FLUX package proof differs from the configured layout")
    if isinstance(bundle, SafetensorsPackageProof):
        # The materialized loader reads the reviewed package from its proof paths.
        snapshot = bundle.snapshot
        transformer = bundle.transformer or bundle.snapshot / "transformer"
        text_encoder = bundle.snapshot / "text_encoder"
    else:
        snapshot = bundle.component_snapshot
        transformer = bundle.transformer_gguf
        text_encoder = bundle.text_encoder_gguf
    return Flux2BackendConfig(
        prompt_max_tokens=prompt_contract.max_prompt_tokens,
        project_root=root,
        component_snapshot_path=snapshot,
        transformer_gguf_path=transformer,
        text_encoder_gguf_path=text_encoder,
        device=cast(str, values["device"]),
        dtype=cast(str, values["dtype"]),
        allow_tf32=cast(Any, settings).allow_tf32,
        gpu_id=cast(tuple[int, ...], values["gpu_ids"])[0],
        source_min_side=cast(int, values["source_min_side"]),
        source_max_side=cast(int, values["source_max_side"]),
        source_max_pixels=cast(int, values["source_max_pixels"]),
        source_size_multiple=cast(int, values["source_size_multiple"]),
        inference_steps=cast(int, values["inference_steps"]),
        guidance_scale=cast(float, values["guidance_scale"]),
        strength=cast(float, values["strength"]),
        max_output_bytes=cast(int, values["max_output_bytes"]),
        max_prompt_characters=cast(int, values["max_prompt_characters"]),
        enable_vae_tiling=cast(bool, values["enable_vae_tiling"]),
        enable_vae_slicing=cast(bool, values["enable_vae_slicing"]),
        prefetch=cast(bool, values["weellm_prefetch"]),
        cache_to_ram=cast(bool, values["weellm_cache_to_ram"]),
        vram_budget_bytes=cast(int, values["vram_budget_bytes"]),
        vram_reserve_bytes=cast(int, resources.gpu_reserve_bytes),
        ram_budget_bytes=cast(int, resources.ram_budget_bytes),
        # Protocol-bound: this single-image qualification smoke never evaluates references.
        reference_evaluation_enabled=False,
        reference_hard_limit=0,
        reference_soft_limit=0,
        reference_overflow_mode="strict",
        max_total_reference_pixels=1,
        reference_size_policy=None,
        safetensors_package_json=None if selection is None else selection.model_dump_json(),
    )


def _recompute_reported_resource_envelope(
    settings: object,
    evidence: ResourceEnvelopeEvidence,
) -> ResourceEnvelope:
    raw = cast(Any, settings)
    inventory = ResourceInventory(
        host=HostMemory(
            total_bytes=evidence.host.total_bytes,
            available_bytes=evidence.host.available_bytes,
        ),
        devices=tuple(
            DeviceMemory(
                device_id=item.device_id,
                total_bytes=item.total_bytes,
                available_bytes=item.available_bytes,
            )
            for item in evidence.devices
        ),
    )
    envelope = evaluate_resource_envelope(
        inventory,
        selected_device_ids=cast(tuple[int, ...], raw.gpu_ids),
        worker_ram_budget_bytes=cast(int, raw.resources.ram_budget_bytes),
        device_vram_budget_bytes=cast(int, raw.vram_budget_bytes),
        device_vram_reserve_bytes=cast(int, raw.resources.gpu_reserve_bytes),
        host_worker_count=cast(int, raw.resources.worker_count),
    )
    if ResourceEnvelopeEvidence.from_envelope(envelope) != evidence:
        raise Flux2QualificationError("FLUX resource admission evidence is inconsistent")
    return envelope


def _process_config(
    root: Path, backend: Flux2BackendConfig, settings: object
) -> EditorProcessConfig:
    raw = cast(Any, settings)
    return EditorProcessConfig(
        project_root=root,
        backend=backend,
        max_image_bytes=cast(int, raw.max_image_bytes),
        max_request_body_bytes=cast(int, raw.max_request_body_bytes),
        max_frame_bytes=cast(int, raw.worker_max_frame_bytes),
        max_output_bytes=cast(int, raw.max_output_bytes),
        max_batch_size=2,
        startup_timeout_seconds=cast(float, raw.worker_startup_timeout_seconds),
        request_timeout_seconds=cast(float, raw.request_deadline_seconds),
        memory_poll_seconds=cast(float, raw.worker_memory_poll_seconds),
        shutdown_seconds=cast(float, raw.worker_shutdown_seconds),
        kill_seconds=cast(float, raw.worker_kill_seconds),
        cpu_threads=cast(int, raw.worker_cpu_threads),
        max_process_rss_bytes=backend.ram_budget_bytes,
    )


def _normalize_source(data: bytes, config: Flux2BackendConfig) -> tuple[bytes, int, int]:
    try:
        with Image.open(io.BytesIO(data)) as loaded:
            loaded.load()
            image = loaded.convert("RGB")
    except (OSError, ValueError) as error:
        raise Flux2QualificationError("FLUX qualification source cannot be decoded") from error
    width, height = image.size
    if (
        min(width, height) < config.source_min_side
        or max(width, height) > config.source_max_side
        or width * height > config.source_max_pixels
        or width % config.source_size_multiple
        or height % config.source_size_multiple
    ):
        raise Flux2QualificationError(
            "FLUX qualification requires a 16-aligned source within the profile geometry"
        )
    # Evidence-bound ceiling (N032): the base report must exercise the largest geometry
    # the profile admits, so a smaller source is rejected before any GPU work.
    if max(width, height) < config.source_max_side or width * height < config.source_max_pixels:
        raise Flux2QualificationError(
            "FLUX qualification source must reach the profile source_max_side and source_max_pixels"
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue(), width, height


def _write_masks(output: Path, width: int, height: int) -> dict[str, Path]:
    masks: dict[str, Image.Image] = {
        "empty": Image.new("L", (width, height), 0),
        "full": Image.new("L", (width, height), 255),
    }
    partial = Image.new("L", (width, height), 0)
    partial.paste(255, (width // 4, height // 4, width - width // 4, height - height // 4))
    masks.update(partial=partial, batch_a=partial.copy(), batch_b=partial.copy())
    result: dict[str, Path] = {}
    for name, mask in masks.items():
        path = output / f"mask-{name}.png"
        _write_image(path, mask)
        result[name] = path
    return result


def _launch_payload(plan: Flux2QualificationPlan, case_names: tuple[str, ...]) -> dict[str, object]:
    if case_names not in _CASE_GROUPS:
        raise ValueError("invalid FLUX generation group")
    backend = asdict(plan.backend)
    for name, value in tuple(backend.items()):
        if isinstance(value, Path):
            backend[name] = str(value)
    return {
        "schema_version": "0.1",
        "project_root": str(plan.project_root),
        "output_directory": str(plan.output_directory),
        "source_path": str(plan.source_path),
        "source_sha256": plan.source_sha256,
        "case_names": list(case_names),
        "masks": {name: str(plan.masks[name]) for name in case_names},
        "prompt": plan.prompt,
        "backend": backend,
        "max_consecutive_missed_samples": plan.qualification.max_consecutive_missed_samples,
    }


def _generation_report_name(case_names: tuple[str, ...]) -> str:
    return f"flux2-qualification-child-{'-'.join(case_names)}.json"


def _generation_failure_name(case_names: tuple[str, ...] | None) -> str:
    suffix = "-".join(case_names) if case_names in _CASE_GROUPS else "unknown"
    return f"flux2-qualification-child-{suffix}-failure.json"


def _run_child(launch_path: Path, parent_pid: int) -> int:
    if sys.platform == "linux":
        establish_linux_parent_death(parent_pid)
    elif sys.platform != "win32":
        return 2
    backend: Flux2KleinNativeMaskBackend | None = None
    output: Path | None = None
    case_names: tuple[str, ...] | None = None
    try:
        launch = loads_bounded(
            _read_bounded(launch_path),
            object_pairs_hook=_unique_object,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        if (
            set(launch)
            != {
                "schema_version",
                "project_root",
                "output_directory",
                "source_path",
                "source_sha256",
                "case_names",
                "masks",
                "prompt",
                "backend",
                "max_consecutive_missed_samples",
            }
            or launch["schema_version"] != "0.1"
        ):
            raise ValueError("invalid FLUX launch")
        root = Path(launch["project_root"]).resolve(strict=True)
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise ValueError("FLUX child is outside project .venv")
        resolved_launch = resolve_project_path(
            root, launch_path, approved_directories={"runs"}, require_exists=True
        )
        if resolved_launch != launch_path.resolve(strict=True) or launch_path.is_symlink():
            raise ValueError("FLUX launch escaped project storage")
        output = resolve_project_path(
            root, launch["output_directory"], approved_directories={"runs"}, require_exists=True
        )
        source_path = resolve_project_path(
            root, launch["source_path"], approved_directories={"runs"}, require_exists=True
        )
        raw_backend = cast(dict[str, Any], launch["backend"])
        raw_backend["project_root"] = root
        for name in ("component_snapshot_path", "transformer_gguf_path", "text_encoder_gguf_path"):
            raw_backend[name] = Path(raw_backend[name])
        config = Flux2BackendConfig(**raw_backend)
        from .resources import initialize_owned_torch_precision

        precision_owner = initialize_owned_torch_precision((config.allow_tf32,), "flux2_smoke")
        if precision_owner is None:
            raise RuntimeError("Qualification startup did not produce precision ownership")
        source_bytes = source_path.read_bytes()
        if _sha256(source_bytes) != launch["source_sha256"]:
            raise ValueError("FLUX source changed")
        source = _open_image(source_path, "RGB")
        case_names = tuple(cast(list[str], launch["case_names"]))
        if case_names not in _CASE_GROUPS:
            raise ValueError("FLUX generation group is invalid")
        masks = {
            name: _open_image(
                resolve_project_path(
                    root, value, approved_directories={"runs"}, require_exists=True
                ),
                "L",
            )
            for name, value in cast(dict[str, str], launch["masks"]).items()
        }
        if tuple(masks) != case_names or any(mask.size != source.size for mask in masks.values()):
            raise ValueError("FLUX masks are invalid")
        backend = Flux2KleinNativeMaskBackend(config)
        runtime = _runtime_identity(config, launch["max_consecutive_missed_samples"])
        cases: list[Flux2CaseEvidence] = []
        group_index = _CASE_GROUPS.index(case_names)
        started = time.monotonic()
        candidates = backend.infer_raw_batch(
            tuple(
                Flux2RawInferenceItem(
                    prompt=cast(str, launch["prompt"]),
                    source=source.copy(),
                    mask=masks[name].copy(),
                    seed=10_000 + group_index * 10 + index,
                )
                for index, name in enumerate(case_names)
            )
        )
        ended = time.monotonic()
        call = Flux2CallEvidence(
            case_names=case_names,
            batch_size=len(case_names),
            native_list_inputs=True,
            single_pipeline_call=True,
            started_monotonic=started,
            ended_monotonic=ended,
        )
        for name, candidate in zip(case_names, candidates, strict=True):
            candidate_path = output / f"candidate-{name}.png"
            _write_image(candidate_path, candidate)
            overall, inside, outside = _difference_metrics(source, candidate, masks[name])
            cases.append(
                Flux2CaseEvidence(
                    name=cast(Literal["empty", "full", "partial", "batch_a", "batch_b"], name),
                    source_sha256=cast(str, launch["source_sha256"]),
                    mask_sha256=_sha256((output / f"mask-{name}.png").read_bytes()),
                    output_sha256=_sha256(candidate_path.read_bytes()),
                    output_file=candidate_path.name,
                    width=candidate.width,
                    height=candidate.height,
                    elapsed_seconds=(ended - started) / len(case_names),
                    mean_absolute_error=overall,
                    inside_mask_mae=inside,
                    outside_mask_mae=outside,
                    raw_candidate_retained=True,
                    client_postprocessing="none",
                )
            )
        backend.unload()
        backend = None
        _write_new_json(
            output / _generation_report_name(case_names),
            Flux2GenerationEvidence(
                precision_owner=precision_owner,
                runtime=runtime,
                cases=tuple(cases),
                call=call,
                inference_complete=True,
                core_unloaded=True,
            ).model_dump(mode="json"),
        )
        return 0
    except BaseException as error:
        if output is not None:
            with suppress(Exception):
                error_code = (
                    error.code if isinstance(error, LocalEditorError) else "child_runtime_failure"
                )
                _write_new_json(
                    output / _generation_failure_name(case_names),
                    {
                        "schema_version": "0.1",
                        "passed": False,
                        "error_code": error_code,
                        "error_type": type(error).__name__[:128],
                        "exception_message_recorded": False,
                    },
                )
        return 1
    finally:
        if backend is not None:
            with suppress(Exception):
                backend.unload()


def _runtime_identity(
    config: Flux2BackendConfig, max_consecutive_missed_samples: int
) -> Flux2RuntimeIdentity:
    import importlib

    materialized = config.safetensors_package_json is not None
    # A materialized safetensors child never imports the streaming runtime.
    weellm = None if materialized else importlib.import_module("weellm")
    diffusers = importlib.import_module("diffusers")
    try:
        verify_pinned_diffusers(diffusers)
    except RuntimePinError as error:
        raise Flux2QualificationError("Diffusers runtime is not the pinned identity") from error
    torch = importlib.import_module("torch")
    cuda = getattr(torch, "cuda", None)
    if cuda is None or not cuda.is_available():
        raise Flux2QualificationError("configured CUDA device is unavailable")
    sample = required_sample(
        lambda: _gpu_sample(config),
        MissedSamples(max_consecutive_missed_samples),
        Flux2QualificationError,
        poll_seconds=0.2,
    )
    return Flux2RuntimeIdentity(
        provider_id=cast(
            Literal["weellm_diffusers", "diffusers_local"],
            SAFETENSORS_PROVIDER_ID if materialized else FLUX2_PROVIDER_ID,
        ),
        runtime_revision=SAFETENSORS_RUNTIME_REVISION if materialized else FLUX2_RUNTIME_REVISION,
        weellm_version=None
        if weellm is None
        else cast(Literal["0.1.0"], str(getattr(weellm, "__version__", ""))),
        diffusers_version=cast(Literal["0.41.0.dev0"], str(getattr(diffusers, "__version__", ""))),
        torch_version=str(getattr(torch, "__version__", "")),
        torch_cuda_version=str(getattr(getattr(torch, "version", None), "cuda", "")),
        gpu_id=sample.index,
        gpu_name=sample.name,
        gpu_memory_total_mib=sample.memory_total_mib,
        driver_version=sample.driver_version,
    )


def _gpu_sample(config: Flux2BackendConfig) -> GpuSample:
    assert config.gpu_id is not None
    samples = _gpu_memory_snapshot((config.gpu_id,))
    if len(samples) != 1:
        raise Flux2QualificationError("configured FLUX GPU is unavailable")
    return GpuSample.model_validate(samples[0])


def _resources_returned(
    before: GpuSample,
    after: GpuSample,
    *,
    qualification: QualificationCriteria,
) -> bool:
    return (
        before.index == after.index
        and before.name == after.name
        and before.driver_version == after.driver_version
        and before.memory_total_mib == after.memory_total_mib
        and after.memory_used_mib
        <= before.memory_used_mib + qualification.vram_return_tolerance_mib
    )


def _difference_metrics(
    source: Image.Image, candidate: Image.Image, mask: Image.Image
) -> tuple[float, float | None, float | None]:
    if source.size != candidate.size or source.size != mask.size:
        raise ValueError("FLUX candidate geometry changed")
    difference = ImageChops.difference(source.convert("RGB"), candidate.convert("RGB"))
    overall = sum(ImageStat.Stat(difference).mean) / 3
    extrema = mask.getextrema()
    if extrema == (0, 0):
        return round(overall, 6), None, round(overall, 6)
    if extrema == (255, 255):
        return round(overall, 6), round(overall, 6), None
    inside = sum(ImageStat.Stat(difference, mask=mask).mean) / 3
    outside = sum(ImageStat.Stat(difference, mask=ImageChops.invert(mask)).mean) / 3
    return round(overall, 6), round(inside, 6), round(outside, 6)


def _implementation_sha256() -> str:
    material = b"flux2_smoke.py\0" + Path(__file__).read_bytes()
    material += b"\0flux2_editor.py\0" + Path(__file__).with_name("flux2_editor.py").read_bytes()
    material += (
        b"\0editor_safetensors.py\0"
        + Path(__file__).with_name("editor_safetensors.py").read_bytes()
    )
    material += (
        b"\0editor_package_identity.py\0"
        + Path(__file__).with_name("editor_package_identity.py").read_bytes()
    )
    for name in ("resources.py", "editor_contracts.py"):
        material += b"\0" + name.encode() + b"\0" + Path(__file__).with_name(name).read_bytes()
    return _sha256(material)


def _config_sha256(config: Flux2BackendConfig) -> str:
    payload = asdict(config)
    # Independent operation qualifications cannot invalidate native-mask policy bytes.
    payload.pop("generation_settings_json", None)
    payload.pop("global_edit_settings_json", None)
    payload["project_root"] = "."
    for name in ("component_snapshot_path", "transformer_gguf_path", "text_encoder_gguf_path"):
        payload[name] = getattr(config, name).relative_to(config.project_root).as_posix()
    return _sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())


def _open_image(path: Path, mode: str) -> Image.Image:
    with Image.open(path) as loaded:
        loaded.load()
        return loaded.convert(mode)


def _write_image(path: Path, image: Image.Image) -> None:
    data = io.BytesIO()
    image.save(data, format="PNG", optimize=False)
    _write_new_bytes(path, data.getvalue())


def _write_failure(output: Path, error_type: str, teardown: bool, cause: tuple[str, ...]) -> None:
    with suppress(Exception):
        _write_new_json(
            output / _FAILURE,
            {
                "schema_version": "0.1",
                "evidence_type": "gpu_live",
                "passed": False,
                "error_type": error_type,
                "failure_cause": cause,
                "process_teardown_complete": teardown,
                "production_capability_minted": False,
                "credential_loaded": False,
            },
        )


def _write_new_json(path: Path, payload: Mapping[str, object]) -> None:
    _write_new_bytes(path, json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n")


def _write_new_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _read_bounded(path: Path) -> bytes:
    if path.stat().st_size > _MAX_REPORT_BYTES:
        raise Flux2QualificationError("FLUX evidence exceeds its byte bound")
    return path.read_bytes()


def _read_json(path: Path, model: type[_Model]) -> Any:
    try:
        return model.model_validate(
            loads_bounded(
                _read_bounded(path),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
        )
    except Exception as error:
        raise Flux2QualificationError("FLUX evidence is invalid") from error


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _creation_flags() -> int:
    if sys.platform != "win32":
        return 0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", None)
    if type(flags) is not int:
        raise Flux2QualificationError("Windows hidden child launch is unavailable")
    return flags


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qualification-child", action="store_true")
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--launch", type=Path)
    args = parser.parse_args()
    if not args.qualification_child or args.parent_pid is None or args.launch is None:
        return 2
    if (refused := child_origin_refusal()) is not None:
        return refused
    return _run_child(args.launch, args.parent_pid)


if __name__ == "__main__":
    raise SystemExit(main())
