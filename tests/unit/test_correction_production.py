"""Production correction composition tests with no provider or model work."""

from __future__ import annotations

import hashlib
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_candidate_coordinator import passed_result
from test_support_assembly import _capabilities, _request

import image_correction.correction_production as production_module
import image_correction.managed_service_server as managed_server_module
from image_correction.candidate_coordinator import CandidateExecutionContext
from image_correction.correction_composition import TechnicalVerificationProfile
from image_correction.correction_production import (
    CorrectionProductionComposition,
    CorrectionProductionError,
    CorrectionTrustedGatewayIntegrationRequiredError,
    _authorization_value,
    _import_reviewed_authorization,
    _load_route_capabilities,
    _planning_invocation,
    _RouteExecutor,
    correction_production_from_settings,
    correction_retention_plan,
    serve_correction_jobs,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
)
from image_correction.paths import ProjectPaths

ROOT = Path(__file__).resolve().parents[2]


class Closeable:
    def __init__(self) -> None:
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()

    def edit(self, _request):  # type: ignore[no-untyped-def]
        raise AssertionError("test composition must not call an editor")

    def segment(self, _work):  # type: ignore[no-untyped-def]
        raise AssertionError("test composition must not call SAM")


class Registry:
    def __init__(self, authorization: object) -> None:
        self.authorization = authorization

    def for_job_route(self, _job_id: str, _service_id: str) -> object:
        return self.authorization


def test_production_composition_requires_injected_trusted_gateway_before_setup() -> None:
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=True, gateway_actor_id=None
                )
            )
        )
    )

    with pytest.raises(CorrectionTrustedGatewayIntegrationRequiredError):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]


def test_route_executor_registers_cleanup_before_support_and_rebinds_deadline(
    monkeypatch,
) -> None:
    capabilities = _capabilities()
    support = _request(capabilities=capabilities)
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        capability_id=capabilities.capability_id,
        visual_context=object(),
        support_request=support,
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            execution=SimpleNamespace(gpu_ids=(0,), max_gpu_workers=1),
            editor=SimpleNamespace(local_for_route=lambda _service_id: None),
        )
    )
    editor = Closeable()
    sam = Closeable()
    visual = Closeable()
    visual.__call__ = lambda *_args: None  # type: ignore[attr-defined]
    entered = threading.Event()
    captured: list[object] = []

    class Composer:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def compose(
            self,
            _execution_id: str,
            request: object,
            *,
            external_cancel_requested,
        ) -> object:
            captured.extend((request, external_cancel_requested))
            entered.set()
            sam.closed.wait(timeout=1.0)
            return SimpleNamespace(
                cancel_and_cleanup=lambda: None,
                work=object(),
                runner=lambda _work: passed_result("job-1"),
            )

    monkeypatch.setattr(production_module, "_editor_client", lambda *_a, **_k: editor)
    monkeypatch.setattr(production_module, "_sam_client", lambda *_a, **_k: sam)
    monkeypatch.setattr(
        production_module,
        "visual_pipeline_verifier_from_settings",
        lambda *_a, **_k: visual,
    )
    monkeypatch.setattr(production_module, "ReviewedCorrectionComposer", Composer)
    executor = _RouteExecutor(
        resolved=resolved,  # type: ignore[arg-type]
        service_id="sdxl",
        capabilities=capabilities,
        registry=Registry(authorization),  # type: ignore[arg-type]
        technical_profile=TechnicalVerificationProfile(
            max_candidate_bytes=1_000_000,
            max_image_pixels=1_000,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
    )
    cancelled = threading.Event()
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id="job-1",
        ordinal=0,
        service_id="sdxl",
        capability_id=capabilities.capability_id,
        authorization_id="authorization-1",
        support_deadline_monotonic=now + 1.0,
        deadline_monotonic=now + 2.0,
        max_logical_calls=1,
        max_safe_transport_attempts=3,
        retry_ambiguous_outcomes=False,
        gpu_ids=(0,),
        max_gpu_workers=1,
        cancel_requested=cancelled.is_set,
    )
    errors: list[Exception] = []

    def run() -> None:
        try:
            executor.execute(context)
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=run)
    worker.start()
    assert entered.wait(timeout=1.0)

    cancelled.set()
    executor.cancel_and_cleanup("job-1")
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert editor.closed.is_set() and sam.closed.is_set() and visual.closed.is_set()
    rebound = captured[0]
    assert rebound.deadline_monotonic == context.support_deadline_monotonic
    assert rebound.sam_timeout_seconds <= 1.0
    assert captured[1]() is True
    assert len(errors) == 1
    assert isinstance(errors[0], CorrectionProductionError)


def test_route_executor_closes_incrementally_owned_clients_on_constructor_failure(
    monkeypatch,
) -> None:
    capabilities = _capabilities()
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        capability_id=capabilities.capability_id,
        visual_context=object(),
        support_request=_request(capabilities=capabilities),
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            execution=SimpleNamespace(gpu_ids=(0,), max_gpu_workers=1),
            editor=SimpleNamespace(local_for_route=lambda _service_id: None),
        )
    )
    now = time.monotonic()
    context = CandidateExecutionContext(
        job_id="job-1",
        ordinal=0,
        service_id="sdxl",
        capability_id=capabilities.capability_id,
        authorization_id="authorization-1",
        support_deadline_monotonic=now + 1.0,
        deadline_monotonic=now + 2.0,
        max_logical_calls=1,
        max_safe_transport_attempts=3,
        retry_ambiguous_outcomes=False,
        gpu_ids=(0,),
        max_gpu_workers=1,
        cancel_requested=lambda: False,
    )
    profile = TechnicalVerificationProfile(
        max_candidate_bytes=1_000_000,
        max_image_pixels=1_000,
        preservation=NATIVE_ONLY_PRESERVATION,
    )

    first_editor = Closeable()
    monkeypatch.setattr(production_module, "_editor_client", lambda *_a, **_k: first_editor)
    monkeypatch.setattr(
        production_module,
        "_sam_client",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("sam setup failed")),
    )
    executor = _RouteExecutor(
        resolved=resolved,  # type: ignore[arg-type]
        service_id="sdxl",
        capabilities=capabilities,
        registry=Registry(authorization),  # type: ignore[arg-type]
        technical_profile=profile,
    )
    with pytest.raises(RuntimeError, match="sam setup failed"):
        executor.execute(context)
    assert first_editor.closed.is_set()

    second_editor = Closeable()
    sam = Closeable()
    monkeypatch.setattr(production_module, "_editor_client", lambda *_a, **_k: second_editor)
    monkeypatch.setattr(production_module, "_sam_client", lambda *_a, **_k: sam)
    monkeypatch.setattr(
        production_module,
        "visual_pipeline_verifier_from_settings",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("visual setup failed")),
    )
    executor = _RouteExecutor(
        resolved=resolved,  # type: ignore[arg-type]
        service_id="sdxl",
        capabilities=capabilities,
        registry=Registry(authorization),  # type: ignore[arg-type]
        technical_profile=profile,
    )
    with pytest.raises(RuntimeError, match="visual setup failed"):
        executor.execute(context)
    assert second_editor.closed.is_set()
    assert sam.closed.is_set()


def test_capability_loader_uses_shared_exact_evidence_verifier(monkeypatch) -> None:
    capabilities = _capabilities()
    service = object()
    local = SimpleNamespace(service=service)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"sdxl": SimpleNamespace(model_id="sdxl-inpaint-0.1")},
                local=local,
            )
        )
    )
    calls: list[tuple[object, object, object]] = []
    monkeypatch.setattr(
        production_module,
        "_load_editor_capabilities",
        lambda selected, selected_local, selected_service: (
            calls.append((selected, selected_local, selected_service)) or capabilities
        ),
    )

    loaded = _load_route_capabilities(resolved, "sdxl")  # type: ignore[arg-type]

    assert loaded == capabilities
    assert calls == [(resolved, local, service)]


def test_capability_loader_rejects_oversized_exact_evidence(
    monkeypatch,
    tmp_path,
) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    base = runs / "base.json"
    concurrency = runs / "concurrency.json"
    base.write_bytes(b"12345")
    concurrency.write_bytes(b"{}")
    service = SimpleNamespace(
        capability_evidence_path="runs/base.json",
        capability_evidence_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        concurrency_evidence_path="runs/concurrency.json",
        concurrency_evidence_sha256=hashlib.sha256(concurrency.read_bytes()).hexdigest(),
    )
    local = SimpleNamespace(backend="sdxl_inpainting", service=service)
    resolved = SimpleNamespace(
        project_paths=SimpleNamespace(
            root=tmp_path,
            resolve=lambda value, **_kwargs: tmp_path / value,
        ),
        component_paths={
            "editor_capability_evidence": base,
            "editor_concurrency_evidence": concurrency,
        },
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"sdxl": SimpleNamespace(model_id="sdxl-inpaint-0.1")},
                local=local,
            )
        ),
    )
    monkeypatch.setattr(managed_server_module, "MAX_CAPABILITY_EVIDENCE_BYTES", 4)

    with pytest.raises(CorrectionProductionError, match="qualification evidence"):
        _load_route_capabilities(resolved, "sdxl")  # type: ignore[arg-type]


def test_reviewed_manifest_import_binds_actor_job_route_and_destination(monkeypatch) -> None:
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        actor_id="actor-1",
        job_id="job-1",
        service_id="sdxl",
        capability_id="capability-1",
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={
                    "sdxl": SimpleNamespace(protocol="project_editor_v1"),
                },
                # The real classification is covered by test_openai_images_data_boundary.
                route_uses_cloud_boundary=lambda service_id: service_id != "sdxl",
            )
        )
    )
    references = object()

    class Runtime:
        def load_request_assets(  # type: ignore[no-untyped-def]
            self, job_id, *, cloud_editor, evaluated_at
        ):
            assert (job_id, cloud_editor) == ("job-1", False)
            assert evaluated_at == datetime(2028, 1, 1, tzinfo=UTC)
            return SimpleNamespace(references=references)

    class ImportRegistry:
        def import_manifest(  # type: ignore[no-untyped-def]
            self, payload, *, idempotency_key, destination_references
        ):
            assert (payload, idempotency_key, destination_references) == (
                b"manifest",
                "import-1",
                references,
            )
            return (
                SimpleNamespace(authorization_id="authorization-1"),
                True,
            )

    monkeypatch.setattr(
        production_module,
        "decode_reviewed_execution_authorization",
        lambda _payload: authorization,
    )
    record, created = _import_reviewed_authorization(
        resolved,  # type: ignore[arg-type]
        Runtime(),  # type: ignore[arg-type]
        ImportRegistry(),  # type: ignore[arg-type]
        {"sdxl": "capability-1"},
        b"manifest",
        idempotency_key="import-1",
        actor_id="actor-1",
        job_id="job-1",
        evaluated_at=datetime(2028, 1, 1, tzinfo=UTC),
    )
    assert record.authorization_id == "authorization-1"
    assert created is True

    with pytest.raises(CorrectionProductionError, match="actor or job"):
        _import_reviewed_authorization(
            resolved,  # type: ignore[arg-type]
            Runtime(),  # type: ignore[arg-type]
            ImportRegistry(),  # type: ignore[arg-type]
            {"sdxl": "capability-1"},
            b"manifest",
            idempotency_key="import-2",
            actor_id="actor-2",
            job_id="job-1",
            evaluated_at=datetime(2028, 1, 1, tzinfo=UTC),
        )

    authorization.capability_id = "stale-capability"
    with pytest.raises(CorrectionProductionError, match="not qualified"):
        _import_reviewed_authorization(
            resolved,  # type: ignore[arg-type]
            Runtime(),  # type: ignore[arg-type]
            ImportRegistry(),  # type: ignore[arg-type]
            {"sdxl": "capability-1"},
            b"manifest",
            idempotency_key="import-3",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=datetime(2028, 1, 1, tzinfo=UTC),
        )


def test_production_composition_wires_qualified_route_and_review_callbacks(
    monkeypatch,
) -> None:
    capabilities = _capabilities()
    service = SimpleNamespace(
        enabled=True,
        trusted_gateway_required=False,
        development_actor_id="actor-1",
        gateway_actor_id=None,
    )
    # R2 WP12-A2 (QA P2-3): correction composes only Images Edit (and Gemini) routes.
    selected = SimpleNamespace(
        protocol="openai_images_edit",
        backend="external",
    )
    images = SimpleNamespace(data_boundary="self_hosted")
    executors: list[dict[str, object]] = []
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=service,
                candidate_policy=SimpleNamespace(ordered_service_ids=("sdxl",)),
            ),
            editor=SimpleNamespace(
                services={"sdxl": selected},
                local_for_route=lambda _service_id: None,
                openai_images_for_route=lambda service_id: images if service_id == "sdxl" else None,
            ),
        )
    )
    store = object()
    runtime_settings = SimpleNamespace(config_sha256="c" * 64)
    requirement_runtime = object()
    candidates = object()
    app = object()
    captured_app: dict[str, object] = {}

    class FakeRegistry:
        def __init__(self, actual_store, *, config_sha256):  # type: ignore[no-untyped-def]
            assert actual_store is store
            assert config_sha256 == "c" * 64

        def resolve(self, authorization_id, *, actor_id):  # type: ignore[no-untyped-def]
            if authorization_id == "missing":
                return None
            assert actor_id == "actor-1"
            return SimpleNamespace(authorization_id=authorization_id)

    class FakeRuntime:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            assert kwargs == {
                "store": store,
                "requirement_runtime": requirement_runtime,
                "candidates": candidates,
                "settings": runtime_settings,
            }

    def capture_app(**kwargs):  # type: ignore[no-untyped-def]
        captured_app.update(kwargs)
        return app

    monkeypatch.setattr(production_module, "correction_store_from_runtime", lambda _r: store)
    monkeypatch.setattr(
        production_module,
        "correction_settings_from_runtime",
        lambda _r: runtime_settings,
    )
    monkeypatch.setattr(production_module, "ReviewedExecutionRegistry", FakeRegistry)
    monkeypatch.setattr(
        production_module,
        "technical_profiles_from_runtime",
        lambda _r: {"sdxl": object()},
    )
    monkeypatch.setattr(
        production_module,
        "_load_route_capabilities",
        lambda _r, service_id: capabilities if service_id == "sdxl" else None,
    )
    monkeypatch.setattr(
        production_module,
        "candidate_routes_from_runtime",
        lambda _r, callbacks: tuple(callbacks),
    )
    monkeypatch.setattr(production_module, "candidate_settings_from_runtime", lambda _r: object())
    monkeypatch.setattr(
        production_module,
        "CandidateCoordinator",
        lambda **kwargs: candidates if kwargs["store"] is store else None,
    )
    monkeypatch.setattr(
        production_module,
        "requirement_audit_runtime_from_settings",
        lambda _r: requirement_runtime,
    )
    monkeypatch.setattr(production_module, "DurableCorrectionRuntime", FakeRuntime)
    monkeypatch.setattr(production_module, "correction_jobs_app_from_runtime", capture_app)
    monkeypatch.setattr(
        production_module, "_openai_images_route_config", lambda _r, _service_id: "route-config"
    )
    monkeypatch.setattr(
        production_module,
        "openai_images_credential_provider",
        lambda _r, binding: ("credentials", binding),
    )

    class FakeImagesExecutor:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            executors.append(kwargs)

        def supports(self, *_args):  # type: ignore[no-untyped-def]
            raise AssertionError("composition must not run a route")

        execute = cancel_and_cleanup = supports

    monkeypatch.setattr(
        production_module, "OpenAIImagesCorrectionRouteExecutor", FakeImagesExecutor
    )

    composition = correction_production_from_settings(resolved)  # type: ignore[arg-type]

    assert composition.app is app
    assert composition.route_capability_ids == {"sdxl": capabilities.capability_id}
    (executor,) = executors
    assert executor["service_id"] == "sdxl" and executor["config"] == "route-config"
    assert executor["credential_provider"] == ("credentials", images)
    resolver = captured_app["review_resolver"]
    assert resolver("missing", "actor-1") is None  # type: ignore[operator]
    resolved_review = resolver("authorization-1", "actor-1")  # type: ignore[operator]
    assert resolved_review.authorization_id == "authorization-1"


@pytest.mark.parametrize(
    "backend", ["external", "sdxl_inpainting", "flux2_klein_native_mask", "qwen_image_2_1"]
)
def test_managed_editor_project_route_is_refused_before_any_store_opens(
    monkeypatch, backend: str
) -> None:
    # R2 WP12-A2 (QA P2-3): correction reaches every editor, managed or external,
    # only through Images Edit.
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=True,
                    trusted_gateway_required=False,
                    gateway_actor_id=None,
                ),
                candidate_policy=SimpleNamespace(ordered_service_ids=("images", "local")),
            ),
            editor=SimpleNamespace(
                services={
                    "images": SimpleNamespace(protocol="openai_images_edit", backend="external"),
                    "local": SimpleNamespace(protocol="project_editor_v1", backend=backend),
                }
            ),
        )
    )

    def no_store(_resolved: object) -> None:
        raise AssertionError("the store must not open for a refused composition")

    monkeypatch.setattr(production_module, "correction_store_from_runtime", no_store)
    with pytest.raises(CorrectionProductionError, match="only through an Images Edit route"):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]


def test_composition_registration_and_import_delegate_exact_bindings(monkeypatch) -> None:
    references = object()
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        service_id="sdxl",
        capability_id="capability-1",
        job_id="job-1",
    )
    selected = SimpleNamespace(protocol="project_editor_v1")
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"sdxl": selected},
                route_uses_cloud_boundary=lambda service_id: service_id != "sdxl",
            )
        )
    )
    calls: list[object] = []

    class Runtime:
        def load_request_assets(  # type: ignore[no-untyped-def]
            self, job_id, *, cloud_editor, evaluated_at
        ):
            calls.append((job_id, cloud_editor, evaluated_at))
            return SimpleNamespace(references=references)

    class RegistrationRegistry:
        def register(  # type: ignore[no-untyped-def]
            self, value, *, idempotency_key, destination_references
        ):
            calls.append((value, idempotency_key, destination_references))
            return object(), True

    composition = CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=Runtime(),  # type: ignore[arg-type]
        registry=RegistrationRegistry(),  # type: ignore[arg-type]
        resolved=resolved,
        route_capability_ids={"sdxl": "capability-1"},
    )
    now = datetime(2028, 1, 1, tzinfo=UTC)
    _, created = composition.register_reviewed_authorization(
        authorization,  # type: ignore[arg-type]
        idempotency_key="register-1",
        evaluated_at=now,
    )
    assert created is True
    assert calls == [
        ("job-1", False, now),
        (authorization, "register-1", references),
    ]

    with pytest.raises(CorrectionProductionError, match="not qualified"):
        composition.register_reviewed_authorization(
            SimpleNamespace(
                authorization_id="authorization-2",
                service_id="missing",
                capability_id="capability-2",
                job_id="job-1",
            ),  # type: ignore[arg-type]
            idempotency_key="register-2",
            evaluated_at=now,
        )

    monkeypatch.setattr(
        production_module,
        "_import_reviewed_authorization",
        lambda *_args, **_kwargs: (
            SimpleNamespace(authorization_id="authorization-imported"),
            False,
        ),
    )
    assert composition.import_reviewed_authorization(
        b"manifest",
        idempotency_key="import-1",
        actor_id="actor-1",
        job_id="job-1",
        evaluated_at=now,
    ) == ("authorization-imported", False)


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, True])
async def test_planning_invocation_uses_durable_source_and_enhanced_prompt(
    project_tmp, allow_cloud: bool
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    runtime = composed_runtime(project_tmp, allow_cloud=allow_cloud)
    source = png_bytes()
    base = request(source)
    correction_request = base.model_copy(
        update={
            "enhanced_prompt": "entity:cat, lighting:soft",
            "policy": base.policy.model_copy(update={"allow_cloud": allow_cloud}),
        }
    )
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="production-planning-invocation",
        evaluated_at=datetime.now(UTC),
    )

    invocation = _planning_invocation(runtime, submission, source)

    assert invocation.request == correction_request
    assert invocation.planning.allow_cloud is allow_cloud
    assert invocation.planning.original_prompt.declared_format.value == "tags"
    assert invocation.planning.enhanced_prompt is not None
    assert invocation.planning.enhanced_prompt.declared_format.value == "natural_language"
    assert invocation.planning.source_image.data == source
    assert invocation.audit.source_image.path == runtime.store.artifact_path(
        next(
            item.artifact_id
            for item in runtime.store.artifacts_for_job(correction_request.request_id)
            if item.kind.value == "source_image"
        )
    )
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, True])
async def test_planning_invocation_honors_verified_v06_format_and_rejects_mismatch(
    project_tmp,
    allow_cloud: bool,
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    from image_correction.contracts import CorrectionRequestV06
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

    source = png_bytes()
    original = "cat, dog"
    base_request = request(source)
    base = base_request.model_copy(
        update={
            "original_prompt": original,
            "policy": base_request.policy.model_copy(update={"allow_cloud": allow_cloud}),
        }
    )
    envelope = build_prompt_envelope(
        prompt_id="declared-original",
        role=PromptRole.ORIGINAL,
        raw_content=original,
        declared_format=PromptFormat.TAGS,
    )
    identity = {
        "prompt_id": envelope.prompt_id,
        "role": envelope.role.value,
        "sha256": envelope.sha256,
        "content_type": envelope.content_type,
        "declared_format": envelope.declared_format.value,
        "detected_format": envelope.detected_format.value,
        "parse_status": envelope.parse_status.value,
        "parser_name": envelope.parser_name,
        "parser_revision": envelope.parser_revision,
        "source_locator_count": len(envelope.source_locators),
        "diagnostic_codes": [item.code for item in envelope.diagnostics],
    }
    payload = base.model_dump(mode="python")
    payload.update(schema_version="0.6", prompt_evidence={"original": identity})
    declared_request = CorrectionRequestV06.model_validate(payload)
    runtime = composed_runtime(project_tmp, allow_cloud=allow_cloud)
    submission = runtime.submit(
        declared_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="production-v06-format",
        evaluated_at=datetime.now(UTC),
    )
    invocation = _planning_invocation(runtime, submission, source)
    assert invocation.request.schema_version == "0.5"
    assert invocation.planning.allow_cloud is allow_cloud
    assert invocation.planning.original_prompt.declared_format is PromptFormat.TAGS
    assert invocation.planning.original_prompt.prompt_id == "declared-original"
    await runtime.close()

    mismatched_payload = base.model_dump(mode="python")
    mismatched_payload.update(
        request_id="runtime-job-mismatch",
        schema_version="0.6",
        prompt_evidence={"original": {**identity, "source_locator_count": 1}},
    )
    mismatched_request = CorrectionRequestV06.model_validate(mismatched_payload)
    other_runtime = composed_runtime(project_tmp, allow_cloud=allow_cloud)
    other_submission = other_runtime.submit(
        mismatched_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="production-v06-format-mismatch",
        evaluated_at=datetime.now(UTC),
    )
    with pytest.raises(CorrectionProductionError, match="prompt evidence failed verification"):
        _planning_invocation(other_runtime, other_submission, source)
    await other_runtime.close()


def test_server_and_retention_helpers_forward_validated_configuration(monkeypatch) -> None:
    service = SimpleNamespace(
        bind_host="127.0.0.1",
        port=8765,
        server_workers=1,
        server_backlog=23,
        max_concurrent_jobs=2,
        max_queue_jobs=3,
        keep_alive_timeout_seconds=7,
        graceful_shutdown_seconds=9.8,
        access_log_enabled=False,
        proxy_headers_enabled=False,
        server_header_enabled=False,
        inbound_api_key_file=None,
        gateway_actor_id=None,
        tls=SimpleNamespace(
            mode="none", certificate_file=None, private_key_file=None, trusted_proxy_addresses=()
        ),
    )
    resolved = SimpleNamespace(
        project_paths=ProjectPaths(ROOT),
        settings=SimpleNamespace(correction=SimpleNamespace(service=service)),
    )
    app = object()
    monkeypatch.setattr(
        production_module,
        "correction_production_from_settings",
        lambda *_args, **_kwargs: SimpleNamespace(app=app),
    )
    calls: list[tuple[object, dict[str, object]]] = []
    serve_correction_jobs(
        resolved,  # type: ignore[arg-type]
        run_server=lambda actual_app, **kwargs: calls.append((actual_app, kwargs)),
    )
    assert calls[0][0] is app
    assert calls[0][1]["limit_concurrency"] == 6
    assert calls[0][1]["timeout_graceful_shutdown"] == 9
    assert calls[0][1]["ws"] == "none"
    # WP12-A1: uvicorn's env-driven proxy trust stays off; plaintext loopback has no TLS.
    assert calls[0][1]["proxy_headers"] is False
    assert calls[0][1]["ssl_certfile"] is None and calls[0][1]["ssl_keyfile"] is None

    now = datetime(2028, 1, 1, tzinfo=UTC)
    store = SimpleNamespace(retention_candidates=lambda *, now: (str(now),))
    monkeypatch.setattr(production_module, "correction_store_from_runtime", lambda _r: store)
    plan = correction_retention_plan(resolved, evaluated_at=now)  # type: ignore[arg-type]
    assert plan == (str(now),)


def test_production_helpers_reject_unqualified_routes_and_absent_secrets(monkeypatch) -> None:
    assert _authorization_value(SimpleNamespace(), None) is None  # type: ignore[arg-type]
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=False, trusted_gateway_required=False, gateway_actor_id=None
                )
            )
        )
    )
    with pytest.raises(CorrectionProductionError, match="not enabled"):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]

    selected = SimpleNamespace(protocol="gemini_interactions", backend="gemini")
    enabled = SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=False, gateway_actor_id=None
                ),
                candidate_policy=SimpleNamespace(ordered_service_ids=("gemini",)),
            ),
            editor=SimpleNamespace(services={"gemini": selected}),
        )
    )
    monkeypatch.setattr(production_module, "correction_store_from_runtime", lambda _r: object())
    monkeypatch.setattr(
        production_module,
        "correction_settings_from_runtime",
        lambda _r: SimpleNamespace(config_sha256="c" * 64),
    )
    monkeypatch.setattr(production_module, "ReviewedExecutionRegistry", lambda *_a, **_k: object())
    monkeypatch.setattr(production_module, "technical_profiles_from_runtime", lambda _r: {})
    with pytest.raises(CorrectionProductionError, match="qualified production adapter"):
        correction_production_from_settings(enabled)  # type: ignore[arg-type]


def test_managed_route_source_geometry_comes_from_its_own_validated_profile() -> None:
    from image_correction.correction_pipeline import SourceGeometryBounds
    from image_correction.correction_production import (
        CorrectionProductionError,
        _managed_source_geometry,
    )

    def resolved_with(local: object) -> SimpleNamespace:
        return SimpleNamespace(
            settings=SimpleNamespace(editor=SimpleNamespace(local_for_route=lambda _id: local))
        )

    managed = SimpleNamespace(
        deployment_mode="managed_local",
        source_min_side=32,
        source_max_side=768,
        source_max_pixels=393_216,
        source_size_multiple=16,
    )
    assert _managed_source_geometry(resolved_with(managed), "flux") == SourceGeometryBounds(
        min_side=32, max_side=768, max_pixels=393_216, size_multiple=16
    )
    external = SimpleNamespace(deployment_mode="external_service", source_max_pixels=None)
    assert _managed_source_geometry(resolved_with(external), "flux") is None
    assert _managed_source_geometry(resolved_with(None), "flux") is None
    incomplete = SimpleNamespace(
        deployment_mode="managed_local",
        source_min_side=32,
        source_max_side=None,
        source_max_pixels=393_216,
        source_size_multiple=16,
    )
    with pytest.raises(CorrectionProductionError, match="source geometry"):
        _managed_source_geometry(resolved_with(incomplete), "flux")
