"""Configured single-process ASGI runners for managed SAM and editor services."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, cast

from image_correction.wait_limits import bounded_int32, bounded_wait

from .editor_service import (
    EditorManagedService,
    create_editor_app,
    editor_service_from_settings,
)
from .editor_smoke import EditorLiveSmokeError, load_sdxl_editor_capabilities
from .gpu_lease import GpuLeaseManager, slot_gpu_leases_from_settings
from .host_service_set import GpuServiceKind, lease_participant_label
from .image_generation import json_digest
from .owned_service_events import LISTENER_SERVER_WORKERS, emit_failure, run_listener
from .paths import ProjectPathError, managed_environment_paths, scoped_runtime_environment
from .private_flux_evaluation import (
    FluxRouteError,
    flux_service_from_settings,
    load_flux_route_binding,
)
from .r1_cli_manifests import R1ManifestError
from .sam3_service import (
    SAM3_LEASE_LABEL,
    Sam3ManagedService,
    create_sam3_app,
    sam3_service_from_settings,
)
from .service_boundary import (
    InboundSecurity,
    ServiceBoundaryError,
    load_inbound_security,
    wrap_inbound_app,
)
from .service_drain import DrainController, draining_runner
from .service_signal_front import SignalContext


class ManagedServiceServerError(RuntimeError):
    """Fixed server-composition failure that does not expose artifact paths."""


MAX_CAPABILITY_EVIDENCE_BYTES = 4 * 1024 * 1024


class ManagedServiceRunner(Protocol):
    def __call__(
        self,
        app: Any,
        *,
        host: str,
        port: int,
        workers: int,
        backlog: int,
        timeout_keep_alive: int,
        timeout_graceful_shutdown: int,
        access_log: bool,
        proxy_headers: bool,
        server_header: bool,
        reload: bool,
        factory: bool,
        ws: str,
        ssl_certfile: str | None,
        ssl_keyfile: str | None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class ManagedServiceComposition:
    """One lazy ASGI application and its owned stop-on-idle service."""

    app: Any
    service: Sam3ManagedService | EditorManagedService
    service_id: str
    api_settings: object
    # QA P3-8: required; there is no fail-open plaintext default.
    security: InboundSecurity
    # The listener's drain (S2): the same controller the app's signal front was built with.
    drain: DrainController | None = None


def serve_sam3_service(
    resolved: object,
    *,
    run_server: ManagedServiceRunner | None = None,
) -> None:
    """Serve the configured managed SAM 3 endpoint and always release workers."""

    segmentation = _required_attr(_required_attr(resolved, "settings"), "segmentation")
    if _required_attr(segmentation, "deployment_mode") != "managed_local":
        raise ManagedServiceServerError("external SAM deployment cannot start a managed service")
    api = _required_attr(segmentation, "service")
    security = _inbound_security(resolved, api)
    _validate_host_set(resolved, "sam3", None)
    with managed_runtime_environment(resolved, _required_attr(api, "service_id")):
        service = sam3_service_from_settings(resolved)
        declared: GpuLeaseManager | None = None
        try:
            declared = _attach_gpu_leases(resolved, segmentation, service, label=SAM3_LEASE_LABEL)
            signals = _signal_context(resolved)
            composition = ManagedServiceComposition(
                app=wrap_inbound_app(
                    create_sam3_app(
                        service,
                        authorization_value=security.raw_authorization(),
                        signals=signals,
                    ),
                    security,
                    bearer=False,
                ),
                service=service,
                service_id=_required_attr(api, "service_id"),
                api_settings=api,
                security=security,
                drain=signals.drain,
            )
        except BaseException:
            try:
                service.close(timeout_seconds=service.config.shutdown_timeout_seconds)
            finally:
                _retract_declaration(declared)
            raise
        try:
            _run_composition(composition, run_server)
        finally:
            _retract_declaration(declared)


def _signal_context(resolved: object) -> SignalContext:
    """The profile's ``signals`` block and replication, for the service-signals front."""

    return SignalContext.from_runtime(_required_attr(resolved, "settings"))


def _retract_declaration(manager: GpuLeaseManager | None) -> None:
    """Withdraw the declaration of a service that has stopped."""

    if manager is not None:
        manager.retract_protocol()


def _attach_gpu_leases(
    resolved: object,
    section: object,
    service: Sam3ManagedService | EditorManagedService,
    *,
    label: GpuServiceKind,
    member_id: str | None = None,
) -> GpuLeaseManager | None:
    """Bind worker slot ``i`` to ``gpu_ids[i]`` under the host GPU lease of ``section``.

    The service also publishes its participant declaration so a warm peer may stay beside it;
    the returned manager retracts that declaration when the service stops.
    """

    sharing = getattr(section, "gpu_sharing", None)
    if sharing is None:
        return None
    project_paths = _required_attr(resolved, "project_paths")
    leases = slot_gpu_leases_from_settings(
        project_paths,
        sharing,
        gpu_ids=getattr(section, "gpu_ids", None),
        worker_count=service.config.worker_count,
        label=label,
        participant=lease_participant_label(
            project_paths.root,
            getattr(resolved, "config_path", None)
            if getattr(sharing, "host_service_set", None)
            else None,
            label,
            member_id,
        ),
    )
    if leases is None:
        return None
    if isinstance(service, EditorManagedService):
        service.attach_gpu_leases(
            leases,
            resource_probe_timeout_seconds=_required_attr(
                section, "resource_probe_timeout_seconds"
            ),
        )
    else:
        service.attach_gpu_leases(leases)
    leases.manager.publish_protocol()
    return leases.manager


def _inbound_security(resolved: object, api: object) -> InboundSecurity:
    from .config import ResolvedRuntimeSettings

    if (
        not isinstance(resolved, ResolvedRuntimeSettings)
        and getattr(getattr(resolved, "settings", None), "loopback_test_security", None) is not None
    ):
        raise ManagedServiceServerError("service credential context is invalid")
    try:
        return load_inbound_security(
            _required_attr(resolved, "project_paths"),
            inbound_api_key_file=getattr(api, "inbound_api_key_file", None),
            tls=_required_attr(api, "tls"),
            credential_context=resolved if isinstance(resolved, ResolvedRuntimeSettings) else None,
        )
    except ServiceBoundaryError as error:
        raise ManagedServiceServerError(str(error)) from None


def _validate_host_set(resolved: object, kind: Any, service_id: str | None) -> None:
    from .config import ResolvedRuntimeSettings
    from .host_service_set import HostServiceSetError, validate_host_service_set

    if not isinstance(resolved, ResolvedRuntimeSettings):
        return
    try:
        validate_host_service_set(resolved, kind, service_id=service_id)
    except HostServiceSetError as error:
        raise ManagedServiceServerError(str(error)) from error


def serve_editor_service(
    resolved: object,
    *,
    service_id: str,
    run_server: ManagedServiceRunner | None = None,
    http_qualification_child: bool = False,
) -> None:
    """Serve one selected, evidence-qualified managed editor service.

    A FLUX or Qwen-Image route is admitted from its current base and service-concurrency
    reports. When it enables references it must also hold current HTTP evidence, because
    only that report exercised the advertised reference count. The one exception is the
    owned child spawned by the HTTP qualification itself (``http_qualification_child``).
    """

    from image_correction.config import ResolvedRuntimeSettings, resolve_runtime_settings

    settings = _required_attr(resolved, "settings")
    editor = _required_attr(settings, "editor")
    local_services = getattr(editor, "local_services", {})
    named = tuple(
        (route_id, local)
        for route_id, local in local_services.items()
        if local.service is not None and local.service.service_id == service_id
    )
    if len(named) > 1:
        raise ManagedServiceServerError("managed editor service ID is ambiguous")
    selected_route_id: str | None = None
    if named:
        selected_route_id, local = named[0]
        route_settings = settings.model_copy(
            update={"editor": editor.model_copy(update={"local": local})}
        )
        resolved = replace(
            resolve_runtime_settings(
                route_settings, _required_attr(resolved, "project_paths").root
            ),
            config_path=getattr(resolved, "config_path", None),
        )
    elif local_services:
        raise ManagedServiceServerError("requested editor service has no named binding")
    else:
        local = _required_attr(editor, "local")
    if _required_attr(local, "deployment_mode") != "managed_local":
        raise ManagedServiceServerError("external editor deployment cannot start a managed service")
    # R2 P4a (D3): a safetensors layout is admitted like GGUF, through its own route
    # evidence, whose loaders refuse reports of another package identity.
    api = _required_attr(local, "service")
    configured_service_id = _required_attr(api, "service_id")
    if service_id != configured_service_id:
        raise ManagedServiceServerError("requested editor service is not configured")
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((_required_attr(local, "allow_tf32"),), "editor_server")
    security = _inbound_security(resolved, api)
    _validate_host_set(resolved, "editor", selected_route_id)
    with managed_runtime_environment(resolved, configured_service_id):
        if type(http_qualification_child) is not bool:
            raise ManagedServiceServerError("HTTP qualification child flag is invalid")
        if local.backend == "flux2_klein_native_mask":
            if selected_route_id is None:
                raise ManagedServiceServerError("FLUX requires a named editor route")
            if not isinstance(resolved, ResolvedRuntimeSettings):
                raise ManagedServiceServerError("FLUX requires resolved project settings")
            try:
                if local.reference_evaluation_enabled and not http_qualification_child:
                    from .flux2_private_http import FluxHttpError, validate_flux_http_report

                    try:
                        validate_flux_http_report(
                            resolved, load_flux_route_binding(resolved, selected_route_id)
                        )
                    except FluxHttpError as error:
                        raise FluxRouteError(
                            "FLUX references require current HTTP evidence"
                        ) from error
                service = flux_service_from_settings(resolved, selected_route_id)
            except FluxRouteError as error:
                emit_failure("configuration")
                raise ManagedServiceServerError("FLUX route evidence is invalid") from error
        elif local.backend == "qwen_image_2_1":
            if selected_route_id is None:
                raise ManagedServiceServerError("Qwen-Image requires a named editor route")
            if not isinstance(resolved, ResolvedRuntimeSettings):
                raise ManagedServiceServerError("Qwen-Image requires resolved project settings")
            from .qwen21_capacity_one import (
                Qwen21CapacityOneError,
                qwen21_capacity_one_service_from_settings,
            )
            from .qwen21_qualification import (
                Qwen21QualificationError,
                load_qwen21_route_binding,
                qwen21_service_from_settings,
                validate_qwen21_http_report,
            )

            try:
                if local.concurrency_mode == "capacity_one":
                    # Decision 56: admitted from its base report alone; it has no
                    # references, so no HTTP report applies.
                    service = qwen21_capacity_one_service_from_settings(resolved, selected_route_id)
                else:
                    if local.reference_evaluation_enabled and not http_qualification_child:
                        # Only the HTTP report exercised the advertised reference count.
                        validate_qwen21_http_report(
                            resolved, load_qwen21_route_binding(resolved, selected_route_id)
                        )
                    service = qwen21_service_from_settings(resolved, selected_route_id)
            except (Qwen21QualificationError, Qwen21CapacityOneError) as error:
                raise ManagedServiceServerError("Qwen-Image route evidence is invalid") from error
        else:
            capabilities = _load_editor_capabilities(resolved, local, api)
            service = editor_service_from_settings(
                resolved, capabilities=capabilities, defer_time_shared_vram=True
            )
        declared: GpuLeaseManager | None = None
        try:
            declared = _attach_gpu_leases(
                resolved, local, service, label="editor", member_id=selected_route_id
            )
            generation_options: dict[str, Any] = {}
            generation_settings = getattr(local, "images_generations", None)
            if (
                generation_settings is not None
                or getattr(local, "flux_global_edit", None) is not None
            ):
                generation_options = {
                    "images_generations": generation_settings,
                    "flux_global_edit": getattr(local, "flux_global_edit", None),
                    "global_configuration": global_edit_listener_projection(local),
                    "generation_root": cast(Any, resolved).project_paths.root,
                    "generation_deployment": {
                        "base_url": local.base_url,
                        "gpu_ids": list(local.gpu_ids or ()),
                        "dtype": local.dtype,
                        "listener_sha256": generation_listener_digest(local),
                    },
                }
            # R3 GEN-WIRE: ``canvas=none`` reference generation; absent on profiles without
            # the block, which keep the previous call shape.
            reference_options: dict[str, Any] = {}
            reference_settings = getattr(local, "reference_generation", None)
            if reference_settings is not None:
                reference_options = {"reference_generation": reference_settings}
            signals = _signal_context(resolved)
            composition = ManagedServiceComposition(
                app=wrap_inbound_app(
                    create_editor_app(
                        service,
                        authorization_value=security.raw_authorization(),
                        # R2 WP12-A2: absent on pre-A2 profiles, which serve no endpoint.
                        images_edit=getattr(local, "images_edit", None),
                        signals=signals,
                        **generation_options,
                        **reference_options,
                    ),
                    security,
                    bearer=False,
                ),
                service=service,
                service_id=configured_service_id,
                api_settings=api,
                security=security,
                drain=signals.drain,
            )
        except BaseException:
            try:
                service.close(timeout_seconds=service.config.shutdown_timeout_seconds)
            finally:
                _retract_declaration(declared)
            raise
        try:
            _run_composition(composition, run_server)
        finally:
            _retract_declaration(declared)


def _load_editor_capabilities(resolved: object, local: object, api: object) -> Any:
    if _required_attr(local, "backend") != "sdxl_inpainting":
        raise ManagedServiceServerError(
            "configured editor backend has no production service capability evidence"
        )
    base_path, base_bytes = _verified_evidence(resolved, api, "capability_evidence")
    concurrency_path, concurrency_bytes = _verified_evidence(resolved, api, "concurrency_evidence")
    try:
        return load_sdxl_editor_capabilities(
            resolved,
            base_path,
            concurrency_path,
            report_bytes=base_bytes,
            service_concurrency_report_bytes=concurrency_bytes,
        )
    except (EditorLiveSmokeError, OSError, R1ManifestError, ValueError) as error:
        raise ManagedServiceServerError("editor capability evidence is invalid") from error


def _verified_evidence(
    resolved: object,
    api: object,
    prefix: str,
    *,
    component_key: str | None = None,
) -> tuple[Path, bytes]:
    configured = _required_attr(api, f"{prefix}_path")
    expected_sha256 = _required_attr(api, f"{prefix}_sha256")
    if not isinstance(configured, str) or not isinstance(expected_sha256, str):
        raise ManagedServiceServerError("managed editor evidence is not configured")
    paths = _required_attr(resolved, "project_paths")
    root = _required_attr(paths, "root")
    component_paths = _required_attr(resolved, "component_paths")
    if not isinstance(component_paths, Mapping):
        raise ManagedServiceServerError("resolved editor evidence path is invalid")
    configured_component = component_paths.get(component_key or f"editor_{prefix}")
    if not isinstance(configured_component, Path):
        raise ManagedServiceServerError("resolved editor evidence path is invalid")
    try:
        path = paths.resolve(configured, approved_directories={"runs"}, require_exists=True)
        if not isinstance(path, Path) or path != configured_component:
            raise ValueError("evidence path is invalid")
        unresolved = Path(root, configured)
        parent_identity = _directory_identity(path.parent)
        expected = path.lstat()
        if (
            _is_link_like(unresolved)
            or _is_link_like(path)
            or not stat.S_ISREG(expected.st_mode)
            or expected.st_size < 1
        ):
            raise ValueError("evidence file is invalid")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(descriptor)
            if (
                not stat.S_ISREG(opened.st_mode)
                or not os.path.samestat(expected, opened)
                or _directory_identity(path.parent) != parent_identity
                or _is_link_like(path)
                or not os.path.samestat(opened, path.lstat())
            ):
                raise ValueError("evidence file changed while opening")
            evidence = handle.read(MAX_CAPABILITY_EVIDENCE_BYTES + 1)
        if len(evidence) != opened.st_size or len(evidence) > MAX_CAPABILITY_EVIDENCE_BYTES:
            raise ValueError("evidence file is invalid")
        digest = hashlib.sha256(evidence).hexdigest()
    except (OSError, ValueError) as error:
        raise ManagedServiceServerError("managed editor evidence is invalid") from error
    if digest != expected_sha256:
        raise ManagedServiceServerError("managed editor evidence hash does not match configuration")
    return path, evidence


def _directory_identity(path: Path) -> tuple[int, int]:
    if _is_link_like(path):
        raise ValueError("evidence directory is link-like")
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("evidence directory is invalid")
    return metadata.st_dev, metadata.st_ino


def _is_link_like(path: Path) -> bool:
    if not path.exists() and not path.is_symlink():
        return False
    metadata = path.lstat()
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or bool(reparse and attributes & reparse)


def _run_composition(
    composition: ManagedServiceComposition, run_server: ManagedServiceRunner | None
) -> None:
    api = composition.api_settings
    security = composition.security
    if not isinstance(security, InboundSecurity):
        composition.service.close(
            timeout_seconds=composition.service.config.shutdown_timeout_seconds
        )
        raise ManagedServiceServerError("managed service listener security is not loaded")
    try:
        run_listener(
            # ``run_server`` is a test seam; the default is the draining listener (S2).
            draining_runner(composition.drain) if run_server is None else run_server,
            composition.app,
            host=_required_attr(api, "bind_host"),
            port=_required_attr(api, "port"),
            workers=LISTENER_SERVER_WORKERS,
            backlog=bounded_int32(_required_attr(api, "server_backlog")),
            # No ``limit_concurrency`` (S1, N037): uvicorn counts every open connection, so a
            # service at its cap would answer ``/ready`` with a plain-text 503. The endpoint
            # admission of each service refuses the request beyond its cap (429 ``overloaded``)
            # and the signal routes stay outside it; a capacity-one editor still admits one.
            timeout_keep_alive=int(bounded_wait(_required_attr(api, "keep_alive_timeout_seconds"))),
            timeout_graceful_shutdown=int(
                bounded_wait(_required_attr(api, "graceful_shutdown_seconds"))
            ),
            access_log=_required_attr(api, "access_log_enabled"),
            server_header=_required_attr(api, "server_header_enabled"),
            reload=False,
            factory=False,
            ws="none",
            # proxy_headers is always False; proxy mode wraps the app with the
            # explicit trusted-proxy list instead (service_boundary).
            **security.uvicorn_kwargs(),
        )
    finally:
        composition.service.close(
            timeout_seconds=composition.service.config.shutdown_timeout_seconds
        )


@contextmanager
def managed_runtime_environment(resolved: object, service_id: str) -> Iterator[None]:
    """Scope service caches and temporary files to validated managed paths."""

    managed_paths = _required_attr(resolved, "managed_paths")
    if not isinstance(managed_paths, Mapping):
        raise ManagedServiceServerError("managed runtime paths are invalid")
    cache_root = managed_paths.get("cache_root")
    temp_root = managed_paths.get("temp_root")
    if not isinstance(cache_root, Path) or not isinstance(temp_root, Path):
        raise ManagedServiceServerError("managed cache or temporary path is invalid")
    project_root = _required_attr(_required_attr(resolved, "project_paths"), "root")
    if not isinstance(project_root, Path):
        raise ManagedServiceServerError("managed project root is invalid")
    try:
        values = managed_environment_paths(project_root, cache_root, temp_root, service_id)
    except (OSError, ProjectPathError) as error:
        raise ManagedServiceServerError("managed cache or temporary path is unavailable") from error
    with scoped_runtime_environment(values):
        yield


def _required_attr(value: object, name: str) -> Any:
    result = getattr(value, name, None)
    if result is None:
        raise ManagedServiceServerError("managed service configuration is incomplete")
    return result


def generation_listener_digest(local: Any) -> str:
    """Bind shared listener, model and residency fields; never Edit policy or evidence."""
    # Protocol-bound field inventory, not a deployment default. Generation inference
    # choices are bound by its own policy; the shared hardware/loader remains bound here.
    fields = {
        "backend",
        "model_package_id",
        "model_family",
        "model_variant",
        "model_task",
        "model_package_layout",
        "model_primary_format",
        "model_quantization_profile",
        "model_source_key_convention",
        "model_package_support_status",
        "deployment_mode",
        "base_url",
        "allow_remote_endpoint",
        "service_api_key_file",
        "tls_ca_bundle_file",
        "artifact_repository",
        "artifact_revision",
        "artifact_manifest_path",
        "model_snapshot_path",
        "transformer_artifact_repository",
        "transformer_artifact_revision",
        "transformer_artifact_manifest_path",
        "transformer_gguf_path",
        "weellm_revision",
        # B3: device, GPUs, workers, threads, byte budgets, share, cap and lifecycle.
        "resources",
        "gpu_lease",
        "dtype",
        # Selected precision and loader leaves: a changed TF32 policy, weight variant,
        # artifact manifest digest or offload choice invalidates generation evidence.
        "allow_tf32",
        "weights_variant",
        "artifact_manifest_sha256",
        "enable_model_cpu_offload",
        "source_min_side",
        "source_max_side",
        "source_max_pixels",
        "source_size_multiple",
        "enable_vae_tiling",
        "enable_vae_slicing",
        "weellm_prefetch",
        "weellm_cache_to_ram",
        "resource_probe_timeout_seconds",
        "max_request_body_bytes",
        "max_output_bytes",
        "max_queue_depth",
        "max_batch_size",
        "max_concurrent_requests",
        "batch_window_milliseconds",
        "request_deadline_seconds",
        "worker_startup_timeout_seconds",
        "worker_shutdown_seconds",
        "worker_kill_seconds",
        "worker_max_frame_bytes",
        "warm_pool",
        "concurrency_mode",
    }
    from .config import OFFLINE_ARTIFACT_LOADING

    values = local.model_dump(mode="json")
    material = {name: values[name] for name in fields}
    # The former offline-load and worker keys are safety-bound constants now; the digest still
    # binds them under their old names. The listener digest bytes changed with B3 (all four
    # listeners), so recorded evidence from before B3 does not keep its bytes.
    material.update(OFFLINE_ARTIFACT_LOADING)
    material["qwen_image"] = (
        local.qwen_image.model_dump(
            mode="json", exclude={"condition_resolution", "condition_size_policy"}
        )
        if local.qwen_image is not None
        else None
    )
    # One generic contract block for every tokenizer-bound listener (decision 994).
    if local.prompt_contract is not None:
        material["prompt_contract"] = values["prompt_contract"]
    if local.backend == "flux2_klein_native_mask":
        if local.safetensors_package is not None:
            material["safetensors_package"] = values["safetensors_package"]
        for name in (
            "text_encoder_artifact_repository",
            "text_encoder_artifact_revision",
            "text_encoder_artifact_manifest_path",
            "text_encoder_gguf_path",
        ):
            material[name] = values[name]
    material["service"] = local.service.model_dump(
        mode="json",
        exclude={
            "capability_evidence_path",
            "capability_evidence_sha256",
            "concurrency_evidence_path",
            "concurrency_evidence_sha256",
        },
    ) | {"server_workers": LISTENER_SERVER_WORKERS}
    return json_digest(material)


def global_edit_listener_projection(local: Any) -> dict[str, Any]:
    """Bind the complete shared/global policy without self-referential evidence hashes."""
    values = local.edit_evidence_projection()
    values.pop("flux_global_edit", None)
    # Native inference choices do not govern the regular global pipeline.
    values.pop("guidance_scale", None)
    values.pop("inference_steps", None)
    policy = getattr(local, "flux_global_edit", None)
    if policy is not None:
        values["global_edit_reference_policy"] = policy.model_dump(
            mode="json", exclude={"mode", "evidence_path", "evidence_sha256"}
        )
    service = values.get("service")
    if isinstance(service, dict):
        for key in (
            "capability_evidence_path",
            "capability_evidence_sha256",
            "concurrency_evidence_path",
            "concurrency_evidence_sha256",
        ):
            service.pop(key, None)
    return cast(dict[str, Any], values)
