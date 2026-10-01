"""Served Images Edit qualification report: hash scopes and the composition re-check.

R2 WP12-B2d (Codex review of WP12-B2c, high). A correction route to a managed
``editor-serve`` binds ``openai_images_edit_probe_v4`` capability evidence by its SHA-256,
and that evidence names the served qualification report by its SHA-256. Composition used to
stop there, so a report whose driver, endpoint or listener code had changed since the run
still composed. ``validate_served_report`` now re-reads the sibling report and requires:

* its bytes hash to the evidence's ``report_sha256`` (bounded, unique-key JSON);
* a known report kind (schema, test and listener mode) that passed live, whose listener
  mode is the listener's configured ``concurrency_mode`` (WP12-B2d QA P3-2);
* every implementation file digest, and the combined digest, equal to the current bytes
  of exactly that kind's file list;
* its interpreter, operating system, machine and distribution versions equal to the
  current environment's (``served_runtime_identity``, WP12-B2d QA P3-1);
* the route, the binding (apart from its own evidence path and digest, which are written
  after the report) and the managed listener it names equal to the current settings;
* the listener URL it served, and the served Images Edit advertisement, capacity and GPU
  lease configuration, equal to what the current listener settings produce (P3-1);
* the served capability identity and listener budget equal to the evidence's.

The report's ``profile`` digests are not compared (WP12-B2e decision): the operator binds
the evidence path and digest into that same profile after the report is written, which
changes both digests, and the profile also holds services that cannot change this route.
The fields that can change the served outcome are compared one by one instead.

Any difference fails closed with a precise reason. The hash-scope lists of both served
drivers live here, so this check never imports the drivers themselves.

External Images Edit runtimes (vLLM-Omni, SGLang) have no project report; their evidence
stays hash-bound only (a documented limit, since the project does not own their code).
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

from .config import (
    EditorSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    loopback_test_security_identity,
)
from .editor_contracts import EditorCapabilities
from .openai_images_editor import OpenAIImagesEditCapabilityEvidence
from .paths import ProjectPaths
from .qwen_client import validate_base_url
from .safe_artifact_io import read_bounded_project_file

REPORT_NAME: Final = "images-edit-qualification.json"
# Protocol-bound parser limit of one served report.
MAX_REPORT_BYTES: Final = 4 * 1024 * 1024
# v2 (R2 WP12-B2): references, the size and reference refusals, maskless routes and the
# listener's WeeLLM budgets. v3 (R2 WP12-B2b): original and sent references, the reference
# prompt projection, the listener mode, and per-case worker timings and GPU peaks. v4 (R2
# WP12-B2d): the capped listener's live ``reference_too_large`` and
# ``reference_geometry_mismatch`` refusals, and the import-closed file list. v5 (R2
# WP12-B2e): the live ``reference_size_not_multiple`` refusal, every reference resized to
# the size multiple, and the compared runtime identity. v6 binds Git install provenance.
MICRO_BATCH_REPORT_SCHEMA_VERSION: Final = "images_edit_served_qualification_v6"
MICRO_BATCH_REPORT_TEST: Final = "managed_images_edit_endpoint"
# v2 (R2 WP12-B2e): the compared runtime identity. v3 binds Git provenance.
CAPACITY_ONE_REPORT_SCHEMA_VERSION: Final = "images_edit_capacity_one_qualification_v3"
CAPACITY_ONE_REPORT_TEST: Final = "managed_images_edit_capacity_one_endpoint"
# Protocol-bound: the served report's evidence type and passing flag.
_REPORT_EVIDENCE_TYPE: Final = "http_gpu_live"
# The binding fields written after the report (the evidence's own path and digest); every
# other binding field must equal the one the report recorded.
_EVIDENCE_BINDING_FIELDS: Final = frozenset(
    {"capability_evidence_path", "capability_evidence_sha256"}
)
# Protocol-bound: the served capability fields the evidence copies from the report.
_SERVED_IDENTITY_FIELDS: Final = ("capability_id", "backend_id", "model_revision")
# Safety-bound (WP12-B2e P3-1): the installed distributions whose versions a served report
# records and composition compares with the current environment. They are the compute,
# tokenizer, template, wire and validation libraries that the listener, the Images Edit
# adapter and the driver load; a change to any of them stales the report.
SERVED_RUNTIME_DISTRIBUTIONS: Final = (
    "torch",
    "torchvision",
    "torchao",
    "diffusers",
    "transformers",
    "tokenizers",
    "accelerate",
    "safetensors",
    "weellm",
    "gguf",
    "huggingface-hub",
    "jinja2",
    "openai",
    "httpx",
    "fastapi",
    "starlette",
    "uvicorn",
    "python-multipart",
    "pydantic",
    "pillow",
    "numpy",
)
# Safety-bound: the served runtime identity keys composition compares (the full platform
# string is provenance only: its OS build changes with every patch).
_RUNTIME_IDENTITY_KEYS: Final = ("python", "os", "machine")
# Artifact-bound: these two distributions are installed from immutable Git revisions in
# the selected project requirement profiles. Read the pins, never infer from versions.
_GIT_PIN_FILES: Final = {
    "weellm": "requirements-flux-private-eval.txt",
    "diffusers": "requirements-editor.txt",
}
_REQUIREMENTS_ROOT: Final = Path(__file__).resolve().parents[2]
# Protocol-bound: the configuration keys of a served ``gpu_lease`` snapshot; the other keys
# are counters of the run (acquired, waiting, held, timeouts, conflicts).
_GPU_LEASE_CONFIG_KEYS: Final = ("mode", "lease_timeout_seconds", "slot_gpu_ids")

# The micro-batch driver's hash scope: the driver, the served endpoint and its listener,
# the adapter and prompt projections it applies, and every project module they import or
# start, closed over imports and ``-m`` entry points with no exclusions (this includes
# other CLI commands, services and routes); ``tests/unit/test_evidence_hash_scopes.py``
# checks that the list equals that closure.
MICRO_BATCH_IMPLEMENTATION_FILES: Final = (
    "images_edit_qualification.py",
    "images_edit_served_evidence.py",
    "images_edit_endpoint.py",
    "editor_service.py",
    "managed_service_server.py",
    "service_boundary.py",
    "openai_images_editor.py",
    "masking.py",
    "image_headers.py",
    "editor_contracts.py",
    "editor_process.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "editor_worker_protocol.py",
    "concurrency.py",
    "local_editor.py",
    # R2 WP12-B2b: the reference downscale and the prompt projections this driver applies.
    "reference_downscale.py",
    "deterministic_composite.py",
    "flux_reference_prompt.py",
    "flux_correction_prompt.py",
    "flux_prompt_preflight.py",
    "flux_prompt_contract.py",
    "edit_compiler.py",
    # R2 WP12-B2c: the capped FLUX reference listener (decision 59) this driver serves, and
    # the prompt token guard the Images Edit adapter imports (decision 64).
    "private_flux_evaluation.py",
    "flux_prompt_tokens.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    # R2 WP12-B2d: the rest of the import closure (the package init and every project
    # module these files import).
    "__init__.py",
    "__main__.py",
    "candidate_coordinator.py",
    "cli.py",
    "composite_transport.py",
    "config.py",
    "contracts.py",
    "correction_composition.py",
    "correction_pipeline.py",
    "correction_production.py",
    "editor_artifacts.py",
    "editor_client.py",
    "editor_concurrency_smoke.py",
    "editor_model_packages.py",
    "editor_safetensors.py",
    "editor_smoke.py",
    "external_openai_services.py",
    "flux2_artifacts.py",
    "flux2_editor.py",
    "flux2_private_http.py",
    "flux2_service_concurrency_smoke.py",
    "flux2_smoke.py",
    "gpu_lease.py",
    "host_service_set.py",
    "model_artifacts.py",
    "openai_images_correction_route.py",
    "openai_transport_safety.py",
    "outbound_tls.py",
    "paths.py",
    "qwen21_artifacts.py",
    "qwen21_capacity_one.py",
    "qwen21_component_mapping.py",
    "qwen21_editor.py",
    "qwen21_qualification.py",
    "qwen_client.py",
    "qwen_smoke.py",
    "r1_cli_manifests.py",
    "references.py",
    "resource_envelope.py",
    "resources.py",
    "runtime_pins.py",
    "safe_artifact_io.py",
    "sam3_contracts.py",
    "sam3_process_ownership.py",
    "secrets.py",
    "vlm_identity.py",
    # R2 WP12-B2e (Opus QA P2-1, option A): the correction service's intake, planning,
    # reference binding, verification, gate and VLM request modules, which WP12-B2d had
    # excluded. Only other CLI commands, services and route types stay unhashed.
    "audit_plan.py",
    "audit_service.py",
    "commit_identity.py",
    "correction_api.py",
    "correction_gate.py",
    "correction_jobs.py",
    "correction_jobs_api.py",
    "correction_runtime.py",
    "evaluation_replay.py",
    "gemini_call_ledger.py",
    "gemini_flash_lite_planner.py",
    "gemini_requirement_provider.py",
    "immutables.py",
    "observation_audit.py",
    "observation_verify.py",
    "orchestration.py",
    "planner_schema_diagnostics.py",
    "planner_wire_schema.py",
    "production_prompt_formats.py",
    "prompt_segments.py",
    "prompts.py",
    "qwen_requirement_provider.py",
    "qwen_service.py",
    "reference_bundles.py",
    "reference_pipeline.py",
    "reference_retrieval.py",
    "requirement_ledger.py",
    "requirement_planner.py",
    "requirement_reconciliation.py",
    "requirement_runtime.py",
    "result_gate.py",
    "reviewed_authorizations.py",
    "sam3_client.py",
    "support_assembly.py",
    "technical_verifier.py",
    "verification_contracts.py",
    "visual_composition.py",
    "visual_verifier.py",
    "vlm_evidence.py",
    "vlm_prompts.py",
    "vlm_runtime.py",
    # B2f: withdrawn definitions-only exclusions and their import closure.
    "correction_review_operator.py",
    "embedding_live_smoke.py",
    "embedding_server.py",
    "gemini_correction_route.py",
    "gemini_editor.py",
    "gemini_reference_smoke.py",
    "gemini_smoke.py",
    "knowledge_api.py",
    "knowledge_contracts.py",
    "knowledge_import.py",
    "knowledge_index.py",
    "knowledge_production.py",
    "knowledge_runtime.py",
    "knowledge_server.py",
    "knowledge_store.py",
    "llama_build.py",
    "managed_embeddings.py",
    "openai_embeddings.py",
    "qwen21_acquisition.py",
    "qwen_embedding_artifacts.py",
    "qwen_embedding_backend.py",
    "sam3_adapter.py",
    "sam3_artifacts.py",
    "sam3_process.py",
    "sam3_service.py",
    "sam3_smoke.py",
    "sam3_worker.py",
    "sam3_worker_protocol.py",
    "service_contracts.py",
    "vlm_gateway.py",
)
# The capacity-one driver of decision 56 binds its own file and the shared runner's
# (whose import closure already names qwen21_capacity_one.py).
CAPACITY_ONE_IMPLEMENTATION_FILES: Final = (
    "images_edit_capacity_one_qualification.py",
    *MICRO_BATCH_IMPLEMENTATION_FILES,
)


@dataclass(frozen=True, slots=True)
class ServedReportKind:
    """One served qualification kind: its report identity and hashed files."""

    listener_mode: str
    schema_version: str
    test: str
    implementation_files: tuple[str, ...]


MICRO_BATCH_REPORT_KIND: Final = ServedReportKind(
    listener_mode="micro_batch",
    schema_version=MICRO_BATCH_REPORT_SCHEMA_VERSION,
    test=MICRO_BATCH_REPORT_TEST,
    implementation_files=MICRO_BATCH_IMPLEMENTATION_FILES,
)
CAPACITY_ONE_REPORT_KIND: Final = ServedReportKind(
    listener_mode="capacity_one",
    schema_version=CAPACITY_ONE_REPORT_SCHEMA_VERSION,
    test=CAPACITY_ONE_REPORT_TEST,
    implementation_files=CAPACITY_ONE_IMPLEMENTATION_FILES,
)
SERVED_REPORT_KINDS: Final = (MICRO_BATCH_REPORT_KIND, CAPACITY_ONE_REPORT_KIND)


class ServedReportError(ValueError):
    """A served qualification report does not describe the current code or settings."""


def implementation_files_sha256(files: Sequence[str]) -> dict[str, str]:
    """Return each hash-scope file's SHA-256 (the report binds the exact code)."""

    here = Path(__file__).parent
    return {name: hashlib.sha256((here / name).read_bytes()).hexdigest() for name in files}


def implementation_sha256(files: Sequence[str]) -> str:
    """Bind the served endpoint, its scheduler and the driver, not mutable Git state."""

    digest = hashlib.sha256()
    here = Path(__file__).parent
    for name in files:
        digest.update(name.encode("ascii") + b"\0")
        digest.update((here / name).read_bytes() + b"\0")
    return digest.hexdigest()


def served_runtime_identity() -> dict[str, Any]:
    """Return the runtime identity a served report records and composition compares.

    The listener runs in the project environment (``editor_process.project_editor_python``)
    and ``correction-serve`` requires it too, so the current process sees the same
    installation. A distribution that is not installed is recorded as ``None``.
    """

    versions: dict[str, str | None] = {}
    for name in SERVED_RUNTIME_DISTRIBUTIONS:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    git_installs: dict[str, dict[str, str | bool]] = {}
    for name, filename in _GIT_PIN_FILES.items():
        try:
            requirement = (_REQUIREMENTS_ROOT / filename).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise ServedReportError(f"{name} pinned Git requirement is unavailable") from error
        matches = re.findall(
            rf"(?m)^{re.escape(name)}\s*@\s*git\+(https://\S+)@([0-9a-f]{{40}})\s*$",
            requirement,
        )
        if len(matches) != 1:
            raise ServedReportError(f"{name} has no unique pinned Git requirement")
        url, pinned_commit = matches[0]
        try:
            direct_url = importlib.metadata.distribution(name).read_text("direct_url.json")
            installed = json.loads(direct_url) if direct_url is not None else None
        except (importlib.metadata.PackageNotFoundError, ValueError) as error:
            raise ServedReportError(f"{name} has no valid installed Git provenance") from error
        if not isinstance(installed, dict):
            raise ServedReportError(f"{name} has no installed Git provenance")
        vcs = installed.get("vcs_info")
        directory = installed.get("dir_info")
        if "vcs_info" in installed and "dir_info" in installed:
            raise ServedReportError(f"{name} Git installation mixes VCS and directory provenance")
        if "dir_info" in installed:
            if isinstance(directory, dict) and directory.get("editable") is True:
                raise ServedReportError(f"{name} editable Git installation is unsupported")
            raise ServedReportError(f"{name} Git installation lacks VCS provenance")
        commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
        if (
            installed.get("url") != url
            or not isinstance(vcs, dict)
            or vcs.get("vcs") != "git"
            or not isinstance(commit, str)
            or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or commit != pinned_commit
        ):
            raise ServedReportError(f"{name} Git installation differs from {filename}")
        git_installs[name] = {"commit": commit, "editable": False}
    return {
        "python": platform.python_version(),
        "os": platform.system(),
        "machine": platform.machine(),
        "distributions": versions,
        "git_installs": git_installs,
    }


def validate_served_report(
    *,
    project_paths: ProjectPaths,
    evidence_path: Path,
    evidence: OpenAIImagesEditCapabilityEvidence,
    editor: EditorSettings,
    service_id: str | None,
    binding: OpenAIImagesEditorSettings,
    listener: LocalEditorSettings,
    credential_context: ResolvedRuntimeSettings | None = None,
) -> dict[str, Any]:
    """Require the evidence's sibling report to describe the current code and settings.

    ``service_id`` and ``binding`` are the composed route and its binding (``None`` for
    the shared ``editor.openai_images`` binding); ``listener`` is the managed listener
    behind the binding's URL. Returns the parsed report.
    """

    report = _load_report(project_paths.root, evidence_path.with_name(REPORT_NAME), evidence)
    test_identity = (
        None if credential_context is None else loopback_test_security_identity(credential_context)
    )
    if test_identity is None:
        if "loopback_test_security" in report:
            raise ServedReportError("its test security identity is not configured")
    elif report.get("loopback_test_security") != test_identity:
        raise ServedReportError("its test security identity differs from the profile")
    kind = _report_kind(report)
    if kind.listener_mode != listener.concurrency_mode:
        # The hash scope follows the listener this profile runs, not the report's claim.
        raise ServedReportError("its listener mode is not the listener's concurrency mode")
    _require_current_files(report, kind)
    _require_current_runtime(report)
    _require_route_identity(report, editor, service_id, binding)
    if report.get("listener") != listener.model_dump(mode="json"):
        raise ServedReportError("it was recorded with other listener settings")
    if listener.service is None or report.get("service_id") != listener.service.service_id:
        raise ServedReportError("it names another managed listener")
    if listener.base_url is None or report.get("service_base_url") != validate_base_url(
        listener.base_url, allow_remote_endpoint=True
    ):
        raise ServedReportError("it served another listener URL")
    budget = evidence.managed_listener_budget
    if report.get("managed_listener_budget") != (
        None if budget is None else budget.model_dump(mode="json")
    ):
        raise ServedReportError("its listener budget differs from the evidence")
    served = report.get("served")
    if not isinstance(served, Mapping):
        raise ServedReportError("its served capability differs from the evidence")
    capabilities = _served_capabilities(served, evidence)
    _require_served_configuration(served, project_paths, listener, capabilities)
    return report


def _load_report(
    project_root: Path, path: Path, evidence: OpenAIImagesEditCapabilityEvidence
) -> dict[str, Any]:
    try:
        encoded = read_bounded_project_file(
            path,
            max_bytes=MAX_REPORT_BYTES,
            project_root=project_root,
            expected_sha256=evidence.report_sha256,
        )
    except (OSError, ValueError) as error:
        raise ServedReportError(
            "it is missing, too large or not the report the evidence binds"
        ) from error
    try:
        payload = json.loads(
            encoded.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ServedReportError("it is not valid JSON") from error
    if not isinstance(payload, dict):
        raise ServedReportError("its root is not an object")
    if payload.get("passed") is not True or payload.get("evidence_type") != _REPORT_EVIDENCE_TYPE:
        raise ServedReportError("it is not a passing live report")
    return payload


def _report_kind(report: Mapping[str, Any]) -> ServedReportKind:
    identity = (report.get("schema_version"), report.get("test"), report.get("listener_mode"))
    for kind in SERVED_REPORT_KINDS:
        if identity == (kind.schema_version, kind.test, kind.listener_mode):
            return kind
    raise ServedReportError("its report kind or schema is not the current one")


def _require_current_files(report: Mapping[str, Any], kind: ServedReportKind) -> None:
    recorded = report.get("implementation_files")
    if not isinstance(recorded, Mapping) or set(recorded) != set(kind.implementation_files):
        raise ServedReportError("its implementation file list is not the current hash scope")
    current = implementation_files_sha256(kind.implementation_files)
    changed = sorted(name for name, digest in current.items() if recorded[name] != digest)
    if changed:
        raise ServedReportError("implementation files changed since it ran: " + ", ".join(changed))
    if report.get("implementation_sha256") != implementation_sha256(kind.implementation_files):
        raise ServedReportError("its implementation digest does not recompute")


def _require_current_runtime(report: Mapping[str, Any]) -> None:
    """Require the recorded runtime identity to equal the current environment's."""

    recorded = report.get("runtime")
    distributions = recorded.get("distributions") if isinstance(recorded, Mapping) else None
    current = served_runtime_identity()
    if not isinstance(recorded, Mapping) or not isinstance(distributions, Mapping):
        raise ServedReportError("it records no runtime identity")
    if set(distributions) != set(SERVED_RUNTIME_DISTRIBUTIONS):
        raise ServedReportError("its runtime distribution list is not the current one")
    git_installs = recorded.get("git_installs")
    if not isinstance(git_installs, Mapping) or set(git_installs) != set(_GIT_PIN_FILES):
        raise ServedReportError("it records no complete Git install provenance")
    changed = [key for key in _RUNTIME_IDENTITY_KEYS if recorded.get(key) != current[key]]
    changed += sorted(
        name for name, version in current["distributions"].items() if distributions[name] != version
    )
    changed += sorted(
        name for name, identity in current["git_installs"].items() if git_installs[name] != identity
    )
    if changed:
        raise ServedReportError("its runtime differs from the current one: " + ", ".join(changed))


def _require_route_identity(
    report: Mapping[str, Any],
    editor: EditorSettings,
    service_id: str | None,
    binding: OpenAIImagesEditorSettings,
) -> None:
    route_id = report.get("route_id")
    if type(route_id) is not str:
        raise ServedReportError("it names no route")
    own_binding = service_id is not None and service_id in editor.openai_images_routes
    if own_binding and route_id != service_id:
        raise ServedReportError("it qualified another route")
    if not own_binding and route_id in editor.openai_images_routes:
        # A shared binding is qualified through a route that has no binding of its own.
        raise ServedReportError("it qualified another route")
    resolved = editor.openai_images_for_route(route_id)
    if resolved is None:
        raise ServedReportError("its route is not an Images Edit route in this profile")
    current = _without_evidence_binding(binding.model_dump(mode="json"))
    recorded = report.get("binding")
    if (
        not isinstance(recorded, Mapping)
        or _without_evidence_binding(recorded) != current
        or _without_evidence_binding(resolved.model_dump(mode="json")) != current
    ):
        raise ServedReportError("it was recorded with other binding settings")


def _served_capabilities(
    served: Mapping[str, Any], evidence: OpenAIImagesEditCapabilityEvidence
) -> EditorCapabilities:
    """Parse the served capability strictly and require the evidence's identity."""

    recorded = served.get("capabilities")
    if not isinstance(recorded, Mapping):
        raise ServedReportError("its served capability differs from the evidence")
    try:
        capabilities = EditorCapabilities.model_validate_json(json.dumps(recorded))
    except ValueError as error:
        raise ServedReportError("its served capability is not a valid capability") from error
    if any(
        getattr(capabilities, name) != getattr(evidence, name) for name in _SERVED_IDENTITY_FIELDS
    ):
        raise ServedReportError("its served capability differs from the evidence")
    return capabilities


def _require_served_configuration(
    served: Mapping[str, Any],
    project_paths: ProjectPaths,
    listener: LocalEditorSettings,
    capabilities: EditorCapabilities,
) -> None:
    """Require the served endpoint, capacity and GPU lease the listener settings produce.

    Each expected value comes from the function the managed listener itself calls
    (``managed_service_server.serve_editor_service``), applied to the current listener
    settings and the served capability, so no derivation is duplicated here.
    """

    # Imported on use: the editor service module loads every local adapter module, and
    # composition needs it only when it re-checks a managed listener.
    from .editor_service import editor_service_config_from_settings
    from .gpu_lease import slot_gpu_leases_from_settings
    from .images_edit_endpoint import ImagesEditEndpointConfig

    advertised = (
        None
        if listener.images_edit is None
        else ImagesEditEndpointConfig.from_settings(listener.images_edit).advertisement(
            capabilities
        )
    )
    if served.get("images_edit") != advertised:
        raise ServedReportError("its served Images Edit endpoint differs from the listener's")
    # editor_service_config_from_settings reads only ``resolved.settings.editor.local``.
    view = SimpleNamespace(settings=SimpleNamespace(editor=SimpleNamespace(local=listener)))
    try:
        capacity = editor_service_config_from_settings(view, capabilities=capabilities)
        leases = slot_gpu_leases_from_settings(
            project_paths,
            listener.gpu_sharing,
            gpu_ids=listener.gpu_ids,
            worker_count=capacity.worker_count,
        )
    except (OSError, ValueError) as error:
        raise ServedReportError("the listener settings form no served configuration") from error
    if served.get("capacity") != asdict(capacity):
        raise ServedReportError("its served capacity differs from the listener's")
    recorded_lease = served.get("gpu_lease")
    expected_lease = None if leases is None else _lease_configuration(leases.snapshot())
    if recorded_lease is not None and not isinstance(recorded_lease, Mapping):
        raise ServedReportError("its served GPU lease differs from the listener's")
    if (None if recorded_lease is None else _lease_configuration(recorded_lease)) != expected_lease:
        raise ServedReportError("its served GPU lease differs from the listener's")


def _lease_configuration(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    return {key: snapshot.get(key) for key in _GPU_LEASE_CONFIG_KEYS}


def _without_evidence_binding(dump: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in dump.items() if key not in _EVIDENCE_BINDING_FIELDS}


def _unique_object(pairs: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_json_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


__all__ = [
    "CAPACITY_ONE_IMPLEMENTATION_FILES",
    "CAPACITY_ONE_REPORT_KIND",
    "CAPACITY_ONE_REPORT_SCHEMA_VERSION",
    "CAPACITY_ONE_REPORT_TEST",
    "MAX_REPORT_BYTES",
    "MICRO_BATCH_IMPLEMENTATION_FILES",
    "MICRO_BATCH_REPORT_KIND",
    "MICRO_BATCH_REPORT_SCHEMA_VERSION",
    "MICRO_BATCH_REPORT_TEST",
    "REPORT_NAME",
    "SERVED_REPORT_KINDS",
    "SERVED_RUNTIME_DISTRIBUTIONS",
    "ServedReportError",
    "ServedReportKind",
    "implementation_files_sha256",
    "implementation_sha256",
    "served_runtime_identity",
    "validate_served_report",
]
