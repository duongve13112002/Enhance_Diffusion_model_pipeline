"""Production correction composition tests with no provider or model work."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_support_assembly import _capabilities

import image_correction.correction_production as production_module
import image_correction.managed_service_server as managed_server_module
from image_correction.candidate_coordinator import CandidateRouteCallbacks
from image_correction.config import (
    CorrectionEditorTextSettings,
    MarkInventorySettings,
    SourceMarkSettings,
)
from image_correction.correction_gate import PromptPreflightEvidence
from image_correction.correction_production import (
    EDITOR_BACKEND_ADAPTER_MISSING,
    EDITOR_BACKEND_ADAPTERS,
    CorrectionProductionComposition,
    CorrectionProductionError,
    CorrectionTrustedGatewayIntegrationRequiredError,
    _authorization_value,
    _import_reviewed_authorization,
    _load_route_capabilities,
    _planning_invocation,
    _route_budget_finding,
    correction_production_from_settings,
    correction_retention_plan,
    serve_correction_jobs,
)
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.editor_contracts import MaskTransport
from image_correction.paths import ProjectPaths
from image_correction.prompt_budget import PromptBudgetRoute
from image_correction.qwen_prompt_contract import qwen_prompt_contract
from image_correction.qwen_prompt_tokens import QwenPromptCounter
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN_SHA256, EditReferencePlan
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS
from tests.support.signal_doubles import signal_settings

ROOT = Path(__file__).resolve().parents[2]


def _qwen_double(check: object = None) -> QwenPromptCounter:
    """The real Qwen adapter class without a tokenizer (labelled double; loads nothing)."""

    counter = QwenPromptCounter.__new__(QwenPromptCounter)
    counter.contract = qwen_prompt_contract(max_prompt_tokens=2048, condition_resolution=512)
    if check is not None:
        counter.check = check  # type: ignore[method-assign,assignment]
    return counter


def _budget_route(
    counter: object,
    *,
    route_id: str = "selected",
    projection: str = "qwen_image_indexed_v1",
    max_characters: int = 16384,
    max_references: int = 0,
    size_multiple: int = 32,
    tag_style: str | None = "qwen_angle",
) -> PromptBudgetRoute:
    return PromptBudgetRoute(
        route_id=route_id,
        model_family=counter.model_family,  # type: ignore[attr-defined]
        counter=counter,  # type: ignore[arg-type]
        projection=projection,
        mask_transport=MaskTransport.NONE,
        max_prompt_characters=max_characters,
        max_reference_images=max_references,
        size_multiple=size_multiple,
        max_resolution=None,
        reference_tag_style=tag_style,
    )


def _fits(
    plan: object,
    size: object,
    route: PromptBudgetRoute,
    references: object = None,
    support_request: object = None,
) -> bool:
    finding = _route_budget_finding(
        {route.route_id: route},
        route.route_id,
        plan,  # type: ignore[arg-type]
        size,  # type: ignore[arg-type]
        references,  # type: ignore[arg-type]
        support_request,  # type: ignore[arg-type]
    )
    return finding is None


def _reason(result: object) -> object:
    """The public code of a pre-review result (a typed measurement carries its own)."""

    return result.reason_code if isinstance(result, PromptPreflightEvidence) else result


def _patch_compile(monkeypatch: pytest.MonkeyPatch, function: object) -> None:
    """Replace the shared plan compiler both family counters read at call time."""

    import image_correction.flux_prompt_preflight as preflight_module

    monkeypatch.setattr(preflight_module, "compile_flux_plan_prompt", function)


# Decision 840: the committed off state of the source-mark block (test-only literal).
SOURCE_MARKS_OFF = SourceMarkSettings(
    mode="off", mark_inventory=MarkInventorySettings(enabled=False)
)

# Decision 1064: the committed editor text values (test-only literal).
EDITOR_TEXT_OFF = CorrectionEditorTextSettings(form="checklist", exclude_changed_from_keep=False)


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
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None,
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=True, gateway_actor_id=None
                )
            ),
        )
    )

    with pytest.raises(CorrectionTrustedGatewayIntegrationRequiredError):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]


def test_capability_loader_uses_shared_exact_evidence_verifier(monkeypatch) -> None:
    capabilities = _capabilities()
    service = object()
    local = SimpleNamespace(service=service)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={
                    "sdxl": SimpleNamespace(
                        model_id="sdxl-inpaint-0.1",
                        backend="sdxl_inpainting",
                        protocol="project_editor_v1",
                    )
                },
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
                services={
                    "sdxl": SimpleNamespace(
                        model_id="sdxl-inpaint-0.1",
                        backend="sdxl_inpainting",
                        protocol="project_editor_v1",
                    )
                },
                local=local,
            )
        ),
    )
    monkeypatch.setattr(managed_server_module, "MAX_CAPABILITY_EVIDENCE_BYTES", 4)

    with pytest.raises(CorrectionProductionError, match="qualification evidence"):
        _load_route_capabilities(resolved, "sdxl")  # type: ignore[arg-type]


def _registry_resolved(selected: object, local: object) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(services={"route": selected}, local=local),
        )
    )


@pytest.mark.parametrize("backend", ["gemini", "not_a_backend", "", None, 7])
def test_unknown_backend_refuses_without_sdxl_fallback(monkeypatch, backend: object) -> None:
    called: list[object] = []
    monkeypatch.setattr(
        production_module, "_load_editor_capabilities", lambda *args: called.append(args)
    )
    resolved = _registry_resolved(
        SimpleNamespace(model_id="sdxl-inpaint-0.1", backend=backend, protocol="project_editor_v1"),
        SimpleNamespace(service=object()),
    )
    with pytest.raises(CorrectionProductionError, match=EDITOR_BACKEND_ADAPTER_MISSING):
        _load_route_capabilities(resolved, "route")  # type: ignore[arg-type]
    assert called == []


def test_absent_backend_attribute_refuses_instead_of_defaulting_to_sdxl(monkeypatch) -> None:
    called: list[object] = []
    monkeypatch.setattr(
        production_module, "_load_editor_capabilities", lambda *args: called.append(args)
    )
    resolved = _registry_resolved(
        SimpleNamespace(model_id="sdxl-inpaint-0.1", protocol="project_editor_v1"),
        SimpleNamespace(service=object()),
    )
    with pytest.raises(CorrectionProductionError, match=EDITOR_BACKEND_ADAPTER_MISSING):
        _load_route_capabilities(resolved, "route")  # type: ignore[arg-type]
    assert called == []


def test_absent_protocol_attribute_is_refused_instead_of_read_as_project_editor_v1(
    monkeypatch,
) -> None:
    """F3 (decision 589): ``protocol`` is a required profile field, never defaulted in source."""
    called: list[object] = []
    monkeypatch.setattr(
        production_module, "_load_editor_capabilities", lambda *args: called.append(args)
    )
    resolved = _registry_resolved(
        SimpleNamespace(model_id="sdxl-inpaint-0.1", backend="sdxl_inpainting"),
        SimpleNamespace(service=object()),
    )
    with pytest.raises(AttributeError, match="protocol"):
        _load_route_capabilities(resolved, "route")  # type: ignore[arg-type]
    assert called == []


def test_backend_registry_covers_exactly_the_configurable_local_backends() -> None:
    from typing import get_args

    from image_correction.config import EditorServiceSelectionSettings

    configurable = set(get_args(EditorServiceSelectionSettings.model_fields["backend"].annotation))
    # The two hosted backends have their own protocols and never reach the local registry.
    assert set(EDITOR_BACKEND_ADAPTERS) == configurable - {"gemini", "openai_image"}
    assert EDITOR_BACKEND_ADAPTERS["sdxl_inpainting"].expected_backend_id == "sdxl_inpaint"
    assert EDITOR_BACKEND_ADAPTERS["external"].external is True
    with pytest.raises(TypeError):
        EDITOR_BACKEND_ADAPTERS["x"] = EDITOR_BACKEND_ADAPTERS["external"]  # type: ignore[index]


def test_registry_dispatch_routes_each_backend_to_its_own_adapter(monkeypatch) -> None:
    from dataclasses import replace

    seen: list[str] = []

    def fake(name: str):
        def load(context):
            seen.append(name)
            return _capabilities(), context.selected.model_id

        return load

    patched = {
        name: replace(adapter, load=fake(name), expected_backend_id=None)
        for name, adapter in EDITOR_BACKEND_ADAPTERS.items()
    }
    monkeypatch.setattr(production_module, "EDITOR_BACKEND_ADAPTERS", patched)
    for name in patched:
        resolved = _registry_resolved(
            SimpleNamespace(
                model_id=_capabilities().model_id, backend=name, protocol="project_editor_v1"
            ),
            SimpleNamespace(service=object()),
        )
        if name == "external":
            continue  # the external adapter additionally demands declared capacity
        _load_route_capabilities(resolved, "route")  # type: ignore[arg-type]
    assert seen == [name for name in patched if name != "external"]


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
            named_edit_verification=None,
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None,
            correction=SimpleNamespace(
                review=SimpleNamespace(automatic_add=None),
                service=service,
                region_replan_max_attempts=2,
                source_marks=SOURCE_MARKS_OFF,
                editor_text=EDITOR_TEXT_OFF,
                candidate_policy=SimpleNamespace(
                    ordered_service_ids=("sdxl",), route_chain=("sdxl",)
                ),
                preservation={"sdxl": SimpleNamespace(max_resolution=None)},
            ),
            editor=SimpleNamespace(
                services={"sdxl": selected},
                local_for_route=lambda _service_id: None,
                openai_images_for_route=lambda service_id: images if service_id == "sdxl" else None,
            ),
        )
    )
    resolved_settings = resolved
    store = object()
    runtime_settings = SimpleNamespace(config_sha256="c" * 64)
    # Test double of a RequirementAuditRuntime: no second reader (reviewed_second_reader off).
    requirement_runtime = SimpleNamespace(second_reader=None)
    candidates = object()
    app = object()
    captured_app: dict[str, object] = {}
    requirement_kwargs: dict[str, object] = {}

    class FakeRegistry:
        def __init__(  # type: ignore[no-untyped-def]
            self,
            actual_store,
            *,
            config_sha256,
            resolved,
            generated_source_check,
            generated_source_guard,
        ):
            # Decision 1175: a stored generated-SOURCE proof is asked again through the runtime.
            assert callable(generated_source_check)
            assert callable(generated_source_guard)
            assert actual_store is store
            assert config_sha256 == "c" * 64
            # F4: the registry receives the loaded settings to resolve placement authority.
            assert resolved is resolved_settings

        def resolve(self, authorization_id, *, actor_id):  # type: ignore[no-untyped-def]
            if authorization_id == "missing":
                return None
            assert actor_id == "actor-1"
            return SimpleNamespace(authorization_id=authorization_id)

    class FakeRuntime:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            # F4: the runtime publishes review-required placement proposals.
            assert callable(kwargs.pop("placement_publisher"))
            # R3-AUTO-MODE: the runtime also receives the automatic authorizer (G35 otherwise).
            assert callable(kwargs.pop("automatic_authorizer"))
            # R3-AUTO-ADD: both hooks stay off while the profile declares no automatic ADD.
            assert kwargs.pop("automatic_placement_acceptor") is None
            assert kwargs.pop("terminal_observer") is None
            # Decision 287a: no placement re-plan without ``placement_fallback: replan``.
            assert kwargs.pop("automatic_placement_replanner") is None
            assert kwargs == {
                "named_edit_runtime": None,
                "store": store,
                "requirement_runtime": requirement_runtime,
                "candidates": candidates,
                "settings": runtime_settings,
                "transfer_reader_policy": None,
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
        # The coordinator reloads stored authorizations, so it gets the same store and profile.
        lambda **kwargs: (
            candidates if kwargs["store"] is store and kwargs["resolved"] is resolved else None
        ),
    )
    monkeypatch.setattr(
        production_module,
        "requirement_audit_runtime_from_settings",
        lambda _r, **kwargs: (requirement_kwargs.update(kwargs), requirement_runtime)[1],
    )
    monkeypatch.setattr(production_module, "DurableCorrectionRuntime", FakeRuntime)
    monkeypatch.setattr(production_module, "correction_jobs_app_from_runtime", capture_app)
    monkeypatch.setattr(
        production_module,
        "_openai_images_route_config",
        lambda _r, _service_id: SimpleNamespace(
            prompt_projection="sdxl_clip_v1",
            mask_encoding="none",
            max_prompt_characters=16384,
            max_reference_images=0,
            source_size_multiple=32,
            reference_tag_style=None,
        ),
    )
    monkeypatch.setattr(
        production_module,
        "openai_images_credential_provider",
        lambda _r, binding: ("credentials", binding),
    )
    # Decision 64: the route's prompt token counter comes from its own binding.
    counter = _qwen_double()
    monkeypatch.setattr(
        production_module,
        "openai_images_prompt_token_counter",
        lambda _r, service_id: counter if service_id == "sdxl" else None,
    )

    class FakeImagesExecutor:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            executors.append(kwargs)

        def supports(self, *_args):  # type: ignore[no-untyped-def]
            raise AssertionError("composition must not run a route")

        execute = cancel_and_cleanup = unplanned_prompt_fits = unplanned_references_fit = supports

    monkeypatch.setattr(
        production_module, "OpenAIImagesCorrectionRouteExecutor", FakeImagesExecutor
    )

    composition = correction_production_from_settings(resolved)  # type: ignore[arg-type]

    assert composition.app is app
    # B4b: the gate's region re-plan carries exactly the profile's cap.
    assert requirement_kwargs["region_replan"].max_attempts == 2  # type: ignore[attr-defined]
    assert composition.route_capability_ids == {"sdxl": capabilities.capability_id}
    (executor,) = executors
    assert executor["service_id"] == "sdxl"
    assert executor["config"].prompt_projection == "sdxl_clip_v1"
    assert executor["credential_provider"] == ("credentials", images)
    assert executor["prompt_token_counter"] is counter
    assert composition.budget_routes["sdxl"].counter is counter
    # T-INTEG-1106 (test-ui D2): the profile digest reaches the jobs app, so service-info reports
    # it and the test UI's edit client does not refuse with ``server_profile_mismatch``.
    assert captured_app["config_sha256"] == "c" * 64
    resolver = captured_app["review_resolver"]
    assert resolver("missing", "actor-1") is None  # type: ignore[operator]
    resolved_review = resolver("authorization-1", "actor-1")  # type: ignore[operator]
    assert resolved_review.authorization_id == "authorization-1"

    # A missing or changed tokenizer artifact is a precise setup error at composition.
    def unavailable(_r: object, _service_id: str) -> None:
        raise production_module.ExternalServiceConfigurationError("tokenizer absent")

    monkeypatch.setattr(production_module, "openai_images_prompt_token_counter", unavailable)
    with pytest.raises(CorrectionProductionError, match=r"prompt tokenizer .* is not set up"):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]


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
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None,
            correction=SimpleNamespace(
                review=SimpleNamespace(automatic_add=None),
                region_replan_max_attempts=1,
                service=SimpleNamespace(
                    enabled=True,
                    trusted_gateway_required=False,
                    gateway_actor_id=None,
                ),
                candidate_policy=SimpleNamespace(
                    ordered_service_ids=("images", "local"), route_chain=("images", "local")
                ),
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
    assert invocation.prior is None
    assert invocation.audit.source_image.path == runtime.store.artifact_path(
        next(
            item.artifact_id
            for item in runtime.store.artifacts_for_job(correction_request.request_id)
            if item.kind.value == "source_image"
        )
    )
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing_prior", "wrong_digest", "wrong_source", "stripped"])
async def test_production_gate_refuses_unbound_edit_reference_plans(
    project_tmp: Path, case: str
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    from image_correction.correction_gate import PriorGenerationMaterial
    from tests.unit.test_correction_gate_prior import NO_BUNDLE, generation_ledger

    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    base = request(source)
    ledger = generation_ledger()
    plan = EditReferencePlan(
        source_sha256="0" * 64 if case == "wrong_source" else base.source_sha256,
        ledger_sha256=ledger.sha256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id=base.provider_profile_id,
        references=(),
    )
    metadata = {**base.upstream_metadata, EDIT_REFERENCE_PLAN_SHA256: plan.sha256}
    if case == "stripped":
        del metadata[EDIT_REFERENCE_PLAN_SHA256]
    prior = PriorGenerationMaterial(
        ledger=ledger,
        ledger_sha256=ledger.sha256,
        frozen_bundle=NO_BUNDLE,
        edit_reference_plan=plan,
    )
    if case == "wrong_digest":
        prior = replace(prior, edit_reference_plan=plan.model_copy(update={"route_id": "other"}))
    correction_request = base.model_copy(update={"upstream_metadata": metadata})
    try:
        submission = runtime.submit(
            correction_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="production-plan-binding-refusal",
            evaluated_at=datetime.now(UTC),
        )
        with pytest.raises(ValueError, match="gate edit reference plan does not match"):
            _planning_invocation(
                runtime, submission, source, prior=None if case == "missing_prior" else prior
            )
    finally:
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
        settings=signal_settings(correction=SimpleNamespace(service=service)),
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
    # Safety-bound: one server process, never a profile value.
    assert calls[0][1]["workers"] == 1
    # The in-app admission is the cap; uvicorn's connection limit would count signal polls (S1).
    assert "limit_concurrency" not in calls[0][1]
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


def test_graceful_shutdown_beyond_the_platform_wait_limit_reaches_the_listener_capped(
    monkeypatch,
) -> None:
    service = SimpleNamespace(
        bind_host="127.0.0.1",
        port=8765,
        server_backlog=23,
        keep_alive_timeout_seconds=7,
        graceful_shutdown_seconds=1e300,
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
        settings=signal_settings(correction=SimpleNamespace(service=service)),
    )
    monkeypatch.setattr(
        production_module,
        "correction_production_from_settings",
        lambda *_args, **_kwargs: SimpleNamespace(app=object()),
    )
    calls: list[dict[str, object]] = []
    serve_correction_jobs(
        resolved,  # type: ignore[arg-type]
        run_server=lambda _app, **kwargs: calls.append(kwargs),
    )
    assert calls[0]["timeout_graceful_shutdown"] == int(WAIT_PLATFORM_MAX_SECONDS)


def test_production_helpers_reject_unqualified_routes_and_absent_secrets(monkeypatch) -> None:
    assert _authorization_value(SimpleNamespace(), None) is None  # type: ignore[arg-type]
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None,
            correction=SimpleNamespace(
                service=SimpleNamespace(
                    enabled=False, trusted_gateway_required=False, gateway_actor_id=None
                )
            ),
        )
    )
    with pytest.raises(CorrectionProductionError, match="not enabled"):
        correction_production_from_settings(resolved)  # type: ignore[arg-type]

    selected = SimpleNamespace(protocol="gemini_interactions", backend="gemini")
    enabled = SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None,
            correction=SimpleNamespace(
                review=SimpleNamespace(automatic_add=None),
                region_replan_max_attempts=1,
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=False, gateway_actor_id=None
                ),
                candidate_policy=SimpleNamespace(
                    ordered_service_ids=("gemini",), route_chain=("gemini",)
                ),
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


@pytest.mark.parametrize("failure", ["programming", "type", "value", "prompt"])
def test_qwen_budget_programming_error_propagates_but_input_errors_refuse(failure: str) -> None:
    from test_audit_plan import valid_plan, validate

    from image_correction.contracts import ImageSize
    from image_correction.qwen_prompt_tokens import QwenPromptError

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    plan = validate(payload)
    error = {
        "programming": AttributeError("test-owned programming defect"),
        "type": TypeError("test-owned invalid input"),
        "value": ValueError("test-owned invalid input"),
        "prompt": QwenPromptError("test_owned", "test-owned prompt refusal"),
    }[failure]

    def check(*_args, **_kwargs):
        raise error

    route = _budget_route(_qwen_double(check))
    size = ImageSize(width=256, height=256)
    if failure == "programming":
        with pytest.raises(AttributeError) as raised:
            _fits(plan, size, route)
        assert raised.value is error
    else:
        assert not _fits(plan, size, route)


def test_qwen_budget_measures_a_reference_free_plan_without_reference_evidence() -> None:
    from test_audit_plan import valid_plan, validate

    from image_correction.contracts import ImageSize

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    plan = validate(payload)
    checked: list[dict[str, object]] = []
    route = _budget_route(_qwen_double(lambda _prompt, **kwargs: checked.append(kwargs)))
    # Registration and import pass the support request; without references it may carry
    # no evidence, which must not be read as a budget refusal.
    support_request = SimpleNamespace(evidence=None, max_image_pixels=1, editor_text=None)
    fits = _fits(plan, ImageSize(width=256, height=256), route, None, support_request)
    assert fits is True
    assert [item["condition_sizes"] for item in checked] == [((256, 256),)]


def _pre_review_budget_check(
    monkeypatch: pytest.MonkeyPatch,
    *,
    route_ids: tuple[str, ...],
    cloud_route_ids: frozenset[str],
    load_request_assets,
    counter_check,
    family="qwen",
    plan_override=None,
    mask_transports=None,
    route_callbacks=None,
    merged_mode=None,
    captured_out=None,
    glossary=None,
):
    """Compose production with test doubles and return its captured pre-review check.

    ``mask_transports`` maps a route to its qualified capability's mask transport (default
    ``none``); ``route_callbacks`` receives the callbacks production binds per route;
    ``merged_mode`` stands in for ``merged_vlm.mode`` and ``captured_out`` receives every keyword
    production passes to the requirement runtime (R3-MERGED-VLM M3b).
    """

    from test_audit_plan import valid_plan, validate

    # Typed test double: construction must never load a tokenizer/model/provider.
    counter = _qwen_double()
    monkeypatch.setattr(counter, "check", counter_check)
    if family == "flux":
        from prompt_token_fakes import fake_counter

        counter = fake_counter(limit=512)
        monkeypatch.setattr(counter, "fits", counter_check)
        # ``fits`` decides; the production check counts only to measure a refusal (n7fx3).
        monkeypatch.setattr(counter, "count", lambda _prompt: 513)
    captured = {}

    class RuntimeDouble:
        def __init__(self, **_kwargs):
            pass

        def load_request_assets(self, *args, **kwargs):
            return load_request_assets(*args, **kwargs)

    class ExecutorDouble:
        def __init__(self, **_kwargs):
            pass

        def supports(self, *_args):
            raise AssertionError("pre-review must not execute an editor")

        execute = cancel_and_cleanup = unplanned_prompt_fits = unplanned_references_fit = supports

    def capture_requirement(_resolved, **kwargs):
        captured.update(kwargs)
        # Test double of a RequirementAuditRuntime: no second reader (reviewed_second_reader off).
        return SimpleNamespace(second_reader=None)

    def capture_routes(_resolved, callbacks):
        if route_callbacks is not None:
            route_callbacks.update(callbacks)
        return ()

    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            named_edit_verification=None,
            generation_pipeline=None,
            requirement_planner=None,
            count_verification=None,
            merged_vlm=None if merged_mode is None else SimpleNamespace(mode=merged_mode),
            correction=SimpleNamespace(
                review=SimpleNamespace(automatic_add=None),
                region_replan_max_attempts=1,
                source_marks=SOURCE_MARKS_OFF,
                editor_text=EDITOR_TEXT_OFF,
                service=SimpleNamespace(
                    enabled=True, trusted_gateway_required=False, gateway_actor_id=None
                ),
                candidate_policy=SimpleNamespace(
                    ordered_service_ids=route_ids, route_chain=route_ids
                ),
                preservation={
                    route_id: SimpleNamespace(max_resolution=None) for route_id in route_ids
                },
            ),
            editor=SimpleNamespace(
                services={
                    route_id: SimpleNamespace(protocol="openai_images_edit")
                    for route_id in route_ids
                },
                openai_images_for_route=lambda _service_id: SimpleNamespace(),
                route_uses_cloud_boundary=lambda service_id: service_id in cloud_route_ids,
            ),
        ),
        glossary=glossary,
    )
    replacements = {
        "correction_store_from_runtime": lambda _resolved: object(),
        "correction_settings_from_runtime": lambda _resolved: SimpleNamespace(
            config_sha256="c" * 64
        ),
        "ReviewedExecutionRegistry": lambda *_args, **_kwargs: object(),
        "technical_profiles_from_runtime": lambda _resolved: {
            route_id: object() for route_id in route_ids
        },
        "_load_route_capabilities": lambda _resolved, service_id: SimpleNamespace(
            capability_id="qwen-capability",
            supports_pixel_exact=False,
            mask_transport=(mask_transports or {}).get(service_id, MaskTransport.NONE),
        ),
        "_openai_images_route_config": lambda *_args: SimpleNamespace(
            prompt_projection=(
                "qwen_image_indexed_v1" if family == "qwen" else "flux_reference_compact_v2"
            ),
            reference_tag_style="qwen_angle" if family == "qwen" else None,
            model_variant="qwen-image-2.1" if family == "qwen" else "flux2-klein-4b",
            mask_encoding="none",
            max_prompt_characters=16384,
            source_size_multiple=32,
            max_reference_images=0,
        ),
        "_openai_images_token_counter": lambda *_args: counter,
        "OpenAIImagesCorrectionRouteExecutor": ExecutorDouble,
        "openai_images_credential_provider": lambda *_args: None,
        "candidate_routes_from_runtime": capture_routes,
        "candidate_settings_from_runtime": lambda *_args: object(),
        "CandidateCoordinator": lambda **_kwargs: object(),
        "requirement_audit_runtime_from_settings": capture_requirement,
        "DurableCorrectionRuntime": RuntimeDouble,
        "correction_jobs_app_from_runtime": lambda **_kwargs: object(),
    }
    for name, value in replacements.items():
        monkeypatch.setattr(production_module, name, value)
    correction_production_from_settings(resolved)  # type: ignore[arg-type]
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    plan = validate(payload) if plan_override is None else plan_override
    invocation = SimpleNamespace(request=SimpleNamespace(request_id="pre-review-job"))
    pre_review_check = captured["pre_review_check"]
    if captured_out is not None:
        captured_out.update(captured)
    return lambda: pre_review_check(plan, invocation)


def test_each_route_carries_its_qualified_mask_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    # R3-ADD-EDITOR-PLACED attempt 2 (F1): the coordinator's mask fact is the same qualified
    # capability the operator mint reads; a mask-bound route is never marked mask-free.
    callbacks: dict[str, CandidateRouteCallbacks] = {}
    transports = {
        "free": MaskTransport.NONE,
        "native": MaskTransport.NATIVE_MASK,
        "hint": MaskTransport.VISUAL_HINT,
    }
    _pre_review_budget_check(
        monkeypatch,
        route_ids=tuple(transports),
        cloud_route_ids=frozenset(),
        load_request_assets=None,
        counter_check=None,
        mask_transports=transports,
        route_callbacks=callbacks,
    )
    assert {sid: item.mask_free for sid, item in callbacks.items()} == {
        "free": True,
        "native": False,
        "hint": False,
    }
    # Decision 1048: every Images Edit route caps a planning dispatch at one editor call.
    assert {sid: item.single_dispatch for sid, item in callbacks.items()} == {
        "free": True,
        "native": True,
        "hint": True,
    }


@pytest.mark.parametrize("family", ["flux", "qwen"])
@pytest.mark.parametrize(
    "code",
    [
        "prompt_index_token_in_plan_text",
        "reference_subject_missing",
        "reference_discriminator_unavailable",
    ],
)
@pytest.mark.parametrize("later", ["absent", "compiler", "budget", "fits"])
def test_pre_review_compiler_reason_survives_a_later_budget_refusal(
    monkeypatch: pytest.MonkeyPatch, family: str, code: str, later: str
) -> None:
    from image_correction.contracts import ImageSize
    from image_correction.qwen_prompt_tokens import QwenPromptError
    from image_correction.reference_prompt_compiler import ReferencePromptError

    visited = []

    def compile_double(*_args, **_kwargs):
        visited.append("compile")
        if len(visited) == 1 or later == "compiler":
            # Labelled compiler double: only the fixed code may cross the public boundary.
            raise ReferencePromptError(code, "private test-owned compiler payload")
        return "test-owned prompt"

    def counter_double(*_args, **_kwargs):
        if later == "budget":
            if family == "qwen":
                raise QwenPromptError("test_owned", "test-owned budget failure")
            return False
        return True

    _patch_compile(monkeypatch, compile_double)
    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=("first",) if later == "absent" else ("first", "second"),
        cloud_route_ids=frozenset(),
        load_request_assets=lambda *_args, **_kwargs: SimpleNamespace(
            references=None, request=SimpleNamespace(source_size=ImageSize(width=256, height=256))
        ),
        counter_check=counter_double,
        family=family,
    )
    # A later route's budget refusal never masks the first non-budget refusal (R3-RESID).
    expected = True if later == "fits" else code
    assert check() == expected
    assert len(visited) == (1 if later == "absent" else 2)


@pytest.mark.parametrize("family", ["flux", "qwen"])
@pytest.mark.parametrize(
    "code",
    [
        "prompt_index_token_in_plan_text",
        "reference_subject_missing",
        "reference_discriminator_unavailable",
    ],
)
def test_compiler_refusal_surfaces_before_review_and_authorization(
    monkeypatch: pytest.MonkeyPatch, family: str, code: str
) -> None:
    from prompt_token_fakes import fake_counter
    from test_audit_plan import valid_plan, validate

    import image_correction.correction_production as production
    from image_correction.contracts import ImageSize
    from image_correction.reference_prompt_compiler import ReferencePromptError

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    payload["edits"][0]["change_instruction"] = "Copy image 2"
    plan = validate(payload)
    size = ImageSize(width=256, height=256)
    assets = SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    if code != "prompt_index_token_in_plan_text":

        def compiler_double(*_args, **_kwargs):
            raise ReferencePromptError(code, "private test-owned compiler payload")

        _patch_compile(monkeypatch, compiler_double)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("compiler refusal must precede counting and registry writes")

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=("selected",),
        cloud_route_ids=frozenset(),
        load_request_assets=lambda *_args, **_kwargs: assets,
        counter_check=forbidden,
        family=family,
        plan_override=plan,
    )
    assert check() == code
    authorization = SimpleNamespace(
        actor_id="actor-1",
        job_id="job-1",
        service_id="selected",
        capability_id="capability-1",
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan), editor_text=None),
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                services={"selected": object()}, route_uses_cloud_boundary=lambda _service: False
            )
        )
    )
    composition = production.CorrectionProductionComposition(
        app=object(),
        runtime=SimpleNamespace(load_request_assets=lambda *_args, **_kwargs: assets),
        registry=SimpleNamespace(register=forbidden, import_manifest=forbidden),
        resolved=resolved,
        route_capability_ids={"selected": "capability-1"},
    )
    if family == "flux":
        composition.budget_routes["selected"] = _budget_route(
            fake_counter(limit=512),
            projection="flux_reference_compact_v2",
            size_multiple=16,
            tag_style=None,
        )
    else:
        counter = _qwen_double()
        monkeypatch.setattr(counter, "check", forbidden)
        composition.budget_routes["selected"] = _budget_route(counter)
    now = datetime.now(UTC)
    with pytest.raises(CorrectionProductionError) as raised:
        composition.register_reviewed_authorization(
            authorization, idempotency_key="register", evaluated_at=now
        )
    assert str(raised.value) == code
    monkeypatch.setattr(
        production, "decode_reviewed_execution_authorization", lambda _payload: authorization
    )
    with pytest.raises(CorrectionProductionError) as raised:
        composition.import_reviewed_authorization(
            b"test-owned manifest",
            idempotency_key="import",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )
    assert str(raised.value) == code


@pytest.mark.parametrize("site", ["counter", "assets"])
@pytest.mark.parametrize(
    "failure", ["programming", "unexpected", "type", "value", "prompt", "flux", "refused"]
)
def test_production_pre_review_budget_preserves_programming_error(
    monkeypatch: pytest.MonkeyPatch, site: str, failure: str
) -> None:
    from image_correction.contracts import ImageSize
    from image_correction.flux_prompt_tokens import FluxPromptTokenizerError
    from image_correction.qwen_prompt_tokens import QwenPromptError

    error = {
        "programming": AttributeError("test-owned programming defect"),
        "unexpected": RuntimeError("test-owned unexpected defect"),
        "type": TypeError("test-owned invalid input"),
        "value": ValueError("test-owned invalid input"),
        "prompt": QwenPromptError("test_owned", "test-owned prompt refusal"),
        "flux": FluxPromptTokenizerError("test-owned prompt refusal"),
        "refused": CorrectionRuntimeError("test-owned route input refusal"),
    }[failure]
    size = ImageSize(width=256, height=256)

    def broken_check(*_args, **_kwargs):
        raise error

    def load_request_assets(*_args, **_kwargs):
        if site == "assets":
            raise error
        return SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=("qwen",),
        cloud_route_ids=frozenset(),
        load_request_assets=load_request_assets,
        counter_check=broken_check,
    )
    if failure in {"programming", "unexpected"}:
        with pytest.raises(type(error)) as raised:
            check()
        assert raised.value is error
    elif failure == "refused":
        assert check() == "correction_runtime_refused"
    else:
        # A raised tokenizer/setup error or an input error is its own outcome; a counter that
        # cannot admit the plan is the generic budget-unsupported code (n7gen1).
        setup_error = failure == "flux" or site == "assets"
        assert _reason(check()) == (
            "prompt_compile_failed" if setup_error else "prompt_budget_unsupported"
        )


@pytest.mark.parametrize(
    ("route_ids", "expected"),
    [(("cloud-qwen", "local-qwen"), True), (("cloud-qwen",), "cloud_editor_disallowed")],
)
def test_production_pre_review_skips_route_whose_inputs_the_runtime_refuses(
    monkeypatch: pytest.MonkeyPatch, route_ids: tuple[str, ...], expected: bool | str
) -> None:
    from image_correction.contracts import CorrectionPolicy, ImageSize

    # The real binder refuses a cloud route under the default policy.
    assert CorrectionPolicy().allow_cloud is False
    size = ImageSize(width=256, height=256)
    loaded: list[bool] = []

    def load_request_assets(*_args, cloud_editor: bool, **_kwargs):
        loaded.append(cloud_editor)
        if cloud_editor:
            from image_correction.reference_pipeline import InputRefusalCode

            raise CorrectionRuntimeError(
                "cloud editor is disallowed by correction policy",
                reason_code=InputRefusalCode.CLOUD_DISALLOWED,
            )
        return SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=route_ids,
        cloud_route_ids=frozenset({"cloud-qwen"}),
        load_request_assets=load_request_assets,
        counter_check=lambda *_args, **_kwargs: None,
    )
    assert check() == expected
    assert loaded == [route_id == "cloud-qwen" for route_id in route_ids]


@pytest.mark.parametrize("later_fits", [False, True])
@pytest.mark.parametrize("reason", ["expired", "ambiguous", "invalid", "deadline", "foreign"])
def test_pre_review_reports_input_refusal_and_preserves_route_order(
    monkeypatch: pytest.MonkeyPatch, reason: str, later_fits: bool
) -> None:
    from image_correction.contracts import ImageSize
    from image_correction.reference_pipeline import InputRefusalCode

    code = {
        "expired": InputRefusalCode.BUNDLE_EXPIRED,
        "ambiguous": InputRefusalCode.RECOVERY_AMBIGUOUS,
        "invalid": InputRefusalCode.RECOVERY_INVALID,
        "deadline": InputRefusalCode.BINDING_DEADLINE,
        "foreign": "private request/path text",
    }[reason]
    error = CorrectionRuntimeError(
        "private exception payload",
        reason_code=code,  # type: ignore[arg-type]
    )
    visited: list[bool] = []
    size = ImageSize(width=256, height=256)

    def load(*_args, cloud_editor: bool, **_kwargs):
        visited.append(cloud_editor)
        if cloud_editor:
            raise error
        if not later_fits:
            raise CorrectionRuntimeError("later private refusal")
        return SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=("cloud", "local"),
        cloud_route_ids=frozenset({"cloud"}),
        load_request_assets=load,
        counter_check=lambda *_args, **_kwargs: None,
    )
    assert check() == (
        True
        if later_fits
        else code.value
        if isinstance(code, InputRefusalCode)
        else "correction_runtime_refused"
    )
    assert visited == [True, False]


@pytest.mark.parametrize("route_ids", [("cloud", "local"), ("local", "cloud")])
def test_pre_review_preserves_input_refusal_when_another_route_is_over_budget(
    monkeypatch: pytest.MonkeyPatch, route_ids: tuple[str, ...]
) -> None:
    from image_correction.contracts import ImageSize
    from image_correction.qwen_prompt_tokens import QwenPromptError
    from image_correction.reference_pipeline import InputRefusalCode

    size = ImageSize(width=256, height=256)

    def load(*_args, cloud_editor: bool, **_kwargs):
        if cloud_editor:
            raise CorrectionRuntimeError(
                "cloud editor is disallowed by correction policy",
                reason_code=InputRefusalCode.CLOUD_DISALLOWED,
            )
        return SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    def over_budget(*_args, **_kwargs):
        raise QwenPromptError("test_owned", "test-owned prompt over budget")

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=route_ids,
        cloud_route_ids=frozenset({"cloud"}),
        load_request_assets=load,
        counter_check=over_budget,
    )
    # A separate route's prompt-budget failure must not erase the cloud route's
    # original policy refusal, regardless of route order.
    assert check() == InputRefusalCode.CLOUD_DISALLOWED.value


def test_check_a_budget_routes_propagate_resolved_glossary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from prompt_token_fakes import fake_counter
    from test_audit_plan import valid_plan, validate

    import image_correction.correction_production as production
    from image_correction.contracts import ImageSize
    from image_correction.editor_contracts import RewrittenIntent

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []
    payload["requirements"][0]["text"] = "Add a trường kỷ inside the porch."
    payload["edits"][0]["change_instruction"] = "Place the trường kỷ cleanly."
    plan = validate(payload)
    size = ImageSize(width=256, height=256)
    assets = SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))
    intent = RewrittenIntent(
        text="Place the trường kỷ beside the porch rail.", keep_pose=False, keep_layout=False
    )

    from image_correction.csv_glossary import compile_glossary_pairs

    glossary = compile_glossary_pairs(
        [("trường kỷ", "wooden bench")],
        render_mode="replace",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=2,
    )

    def _run_pre_review(family: str) -> list[str]:
        seen_prompts: list[str] = []
        captured: dict[str, object] = {}

        def record_prompt(prompt: str, *_args: object, **_kwargs: object) -> bool:
            seen_prompts.append(prompt)
            return True

        check = _pre_review_budget_check(
            monkeypatch,
            route_ids=("selected",),
            cloud_route_ids=frozenset(),
            load_request_assets=lambda *_args, **_kwargs: assets,
            counter_check=record_prompt,
            family=family,
            plan_override=plan,
            captured_out=captured,
            glossary=glossary,
        )
        assert check() is True
        rewrite_check = captured["rewrite_fit_check"]
        assert callable(rewrite_check)
        assert rewrite_check(
            plan, SimpleNamespace(request=SimpleNamespace(request_id="rewrite-job")), intent
        )
        return seen_prompts

    for family in ("flux", "qwen"):
        seen_prompts = _run_pre_review(family)
        assert len(seen_prompts) == 2
        for rendered in seen_prompts:
            assert "wooden bench" in rendered
            assert "trường kỷ" not in rendered

    def _run_direct_registration(route_family: str) -> list[str]:
        recorded_direct: list[str] = []
        authorization = SimpleNamespace(
            authorization_id="authorization-1",
            actor_id="actor-1",
            job_id="job-1",
            service_id="selected",
            capability_id="capability-1",
            support_request=SimpleNamespace(
                evidence=None,
                max_image_pixels=1,
                reviewed_plan=SimpleNamespace(plan=plan),
                editor_text=None,
            ),
        )
        resolved = SimpleNamespace(
            glossary=glossary,
            settings=SimpleNamespace(
                editor=SimpleNamespace(
                    services={"selected": object()}, route_uses_cloud_boundary=lambda _svc: False
                )
            ),
        )
        composition = production.CorrectionProductionComposition(
            app=object(),  # type: ignore[arg-type]
            runtime=SimpleNamespace(  # type: ignore[arg-type]
                load_request_assets=lambda *_args, **_kwargs: assets
            ),
            registry=SimpleNamespace(  # type: ignore[arg-type]
                register=lambda value, **_kw: (value, True),
                import_manifest=lambda *_a, **_kw: (authorization, False),
            ),
            resolved=resolved,
            route_capability_ids={"selected": "capability-1"},
        )
        if route_family == "flux":
            counter = fake_counter(limit=512)
            monkeypatch.setattr(
                counter,
                "fits",
                lambda prompt, *_a, **_kw: recorded_direct.append(prompt) is None,
            )
            composition.budget_routes["selected"] = _budget_route(
                counter,
                projection="flux_reference_compact_v2",
                size_multiple=16,
                tag_style=None,
            )
        else:
            qwen_counter = _qwen_double()
            monkeypatch.setattr(
                qwen_counter,
                "check",
                lambda prompt, *_a, **_kw: recorded_direct.append(prompt),
            )
            composition.budget_routes["selected"] = _budget_route(qwen_counter)

        now = datetime.now(UTC)
        composition.register_reviewed_authorization(
            authorization,  # type: ignore[arg-type]
            idempotency_key="reg-glossary",
            evaluated_at=now,
        )
        monkeypatch.setattr(
            production, "decode_reviewed_execution_authorization", lambda _payload: authorization
        )
        composition.import_reviewed_authorization(
            b"manifest",
            idempotency_key="imp-glossary",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )
        return recorded_direct

    for route_family in ("flux", "qwen"):
        recorded_direct = _run_direct_registration(route_family)
        assert len(recorded_direct) == 2
        for rendered in recorded_direct:
            assert "wooden bench" in rendered
            assert "trường kỷ" not in rendered

    with pytest.raises(ValueError, match="CompiledGlossary"):
        production._resolved_glossary(SimpleNamespace(glossary="not-a-glossary"))


def _flux_measure(
    monkeypatch: pytest.MonkeyPatch,
    compiled: str | BaseException,
    *,
    limit: int = 8,
    max_characters: int = 100,
    fits_error: BaseException | None = None,
):
    """Measure a labelled compile double against a real counter over the word-count fake."""

    from prompt_token_fakes import fake_counter

    def compile_double(*_args, **_kwargs):
        if isinstance(compiled, BaseException):
            raise compiled
        return compiled

    counter = fake_counter(limit=limit)
    if fits_error is not None:

        def broken_fits(_prompt: str) -> bool:
            raise fits_error

        monkeypatch.setattr(counter, "fits", broken_fits)
    _patch_compile(monkeypatch, compile_double)
    from image_correction.contracts import ImageSize

    route = _budget_route(
        counter,
        route_id="r",
        projection="flux_reference_compact_v2",
        max_characters=max_characters,
        size_multiple=16,
        tag_style=None,
    )
    finding = _route_budget_finding(
        {"r": route},
        "r",
        object(),
        ImageSize(width=256, height=256),
        None,  # type: ignore[arg-type]
    )
    if finding is None:
        return None
    return production_module.PromptPreflightEvidence.from_finding(
        finding,
        route_id="r",
        model_family=route.model_family,
        max_prompt_characters=max_characters,
        max_tokens=route.counter.max_prompt_tokens,
    )


def test_flux_budget_measure_gives_each_outcome_its_own_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.flux_prompt_tokens import FluxPromptTokenizerError

    # Word tokenizer: tokens = words + 2 wrapper tokens. Boundaries fit (<=), one over refuses.
    assert _flux_measure(monkeypatch, "a b c") is None
    assert _flux_measure(monkeypatch, "a b c d e f", limit=8) is None
    assert _flux_measure(monkeypatch, "x" * 100, max_characters=100, limit=8) is None

    tokens = _flux_measure(monkeypatch, "a b c d e f g", limit=8)
    assert tokens is not None and tokens.reason_code == "prompt_tokens_exceeded"
    assert (tokens.prompt_characters, tokens.max_prompt_characters) == (13, 100)
    assert (tokens.prompt_tokens, tokens.max_tokens, tokens.route_id) == (9, 8, "r")
    assert tokens.error_class is None

    characters = _flux_measure(monkeypatch, "x" * 101, max_characters=100, limit=8)
    assert characters is not None and characters.reason_code == "prompt_characters_exceeded"
    assert (characters.prompt_characters, characters.max_prompt_characters) == (101, 100)
    # Tokens are not counted for a prompt already over the character limit.
    assert (characters.prompt_tokens, characters.max_tokens) == (None, 8)

    for error in (TypeError("t"), ValueError("v"), FluxPromptTokenizerError("f")):
        compile_failed = _flux_measure(monkeypatch, error)
        assert compile_failed is not None
        assert compile_failed.reason_code == "prompt_compile_failed"
        assert compile_failed.error_class == type(error).__name__
        assert compile_failed.prompt_characters is None
        assert (compile_failed.max_prompt_characters, compile_failed.max_tokens) == (100, 8)

    # A tokenizer error after a successful compile keeps the measured length.
    late = _flux_measure(monkeypatch, "a b c", fits_error=FluxPromptTokenizerError("late"))
    assert late is not None and late.reason_code == "prompt_compile_failed"
    assert (late.prompt_characters, late.error_class) == (5, "FluxPromptTokenizerError")


def test_flux_budget_measure_lets_a_reference_compiler_refusal_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.reference_prompt_compiler import ReferencePromptError

    with pytest.raises(ReferencePromptError):
        _flux_measure(monkeypatch, ReferencePromptError("reference_subject_missing", "private"))


@pytest.mark.parametrize("site", ["counter", "assets"])
def test_production_pre_review_returns_flux_measurement_not_the_budget_code(
    monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    from image_correction.contracts import ImageSize

    _patch_compile(monkeypatch, lambda *_a, **_k: "test-owned prompt")
    size = ImageSize(width=256, height=256)

    def load_request_assets(*_args, **_kwargs):
        if site == "assets":
            raise TypeError("test-owned invalid input")
        return SimpleNamespace(references=None, request=SimpleNamespace(source_size=size))

    check = _pre_review_budget_check(
        monkeypatch,
        route_ids=("first",),
        cloud_route_ids=frozenset(),
        load_request_assets=load_request_assets,
        counter_check=lambda *_args, **_kwargs: False,
        family="flux",
    )
    evidence = check()
    assert isinstance(evidence, production_module.PromptPreflightEvidence)
    assert evidence.route_id == "first"
    if site == "counter":
        assert evidence.reason_code == "prompt_tokens_exceeded"
        assert (evidence.prompt_characters, evidence.max_prompt_characters) == (17, 16384)
        assert (evidence.prompt_tokens, evidence.max_tokens) == (513, 512)
    else:
        assert evidence.reason_code == "prompt_compile_failed"
        assert evidence.error_class == "TypeError"
