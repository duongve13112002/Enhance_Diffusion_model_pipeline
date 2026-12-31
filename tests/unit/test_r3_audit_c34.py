"""C3/C4 regression contracts; all namespace objects below are labelled unit doubles."""

from dataclasses import asdict
from types import SimpleNamespace

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    CorrectionCandidatePolicySettings,
    CorrectionPreservationSettings,
    CorrectionTechnicalVerificationSettings,
    EditorServiceSelectionSettings,
    GeminiEditorSettings,
    GenerationStoreSettings,
    LocalEditorSettings,
    ModelSetupSettings,
    OpenAIImagesEditorSettings,
    PathSettings,
    PolicySettings,
    VisionSettings,
)
from image_correction.correction_composition import TechnicalVerificationProfile
from image_correction.correction_jobs import CorrectionJobStoreError, CorrectionStoreLimits
from image_correction.correction_pipeline import _editor_result_problem
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategy,
    sent_geometry,
)
from image_correction.editor_contracts import EditorCapabilities, EditorResultStatus
from image_correction.generation_jobs import GenerationStoreLimits
from image_correction.knowledge_api import KnowledgePublicRuntimeConfig, RetrievalRequest
from image_correction.knowledge_curator_import import CuratorImportProfile
from image_correction.vast_flow_profile import (
    FlowProfileError,
    StageCheck,
    StageRow,
    check_stages,
)
from image_correction.wp8_contracts import GenerationSettings as WP8GenerationSettings
from tests.config_factories import (
    generation_store_payload,
    keep_unchanged_off_payload,
    managed_vision_payload,
)
from tests.unit.test_correction_api import envelope, multipart, no_op_work
from tests.unit.test_preservation_metric import parameters


def test_preservation_resolution_is_an_explicit_nullable_choice() -> None:
    values = {
        "strategy": "native_only",
        "inner_feather_px": None,
        "png_compress_level": None,
        "max_feather_pixel_passes": None,
        "candidate_color_metadata": None,
        "restore_resample": None,
        "mask_dilation_px": 0,
        "mask_dilation_scope": "all",
        "source_resample": None,
        "keep_unchanged": keep_unchanged_off_payload(),
    }
    with pytest.raises(ValidationError, match="max_resolution"):
        CorrectionPreservationSettings.model_validate(values)
    assert CorrectionPreservationSettings.model_validate(values | {"max_resolution": None})
    values["max_resolution"] = None
    values.pop("mask_dilation_px")
    with pytest.raises(ValidationError, match="mask_dilation_px"):
        CorrectionPreservationSettings.model_validate(values)


@pytest.mark.parametrize("field", ["mask_dilation_px", "max_resolution"])
def test_composite_strategy_cannot_select_operational_defaults(field) -> None:
    values = asdict(NATIVE_ONLY_PRESERVATION)
    values.pop(field)
    with pytest.raises(TypeError):
        PreservationStrategy(**values)


def test_composite_resolution_has_no_source_floor_besides_positive_geometry() -> None:
    from tests.unit.test_composite_transforms import _strategy

    strategy = _strategy(max_resolution=32)
    assert strategy.max_resolution == 32
    assert sent_geometry(128, 96, strategy.max_resolution, 8) == (32, 24)
    configured = CorrectionPreservationSettings.model_validate(
        {
            "strategy": strategy.name,
            "keep_unchanged": keep_unchanged_off_payload(),
            **{
                key: value
                for key, value in asdict(strategy).items()
                if key not in {"name", "max_final_bytes", "max_image_pixels"}
            },
        }
    )
    assert configured.max_resolution == 32
    for invalid in (0, -1, True):
        with pytest.raises(ValidationError):
            CorrectionPreservationSettings.model_validate(
                configured.model_dump() | {"max_resolution": invalid}
            )


def test_fallback_routes_are_an_explicit_dumped_choice() -> None:
    values = {"mode": "ordered", "ordered_service_ids": ["primary"]}
    with pytest.raises(ValidationError, match="fallback_service_ids"):
        CorrectionCandidatePolicySettings.model_validate(values)
    disabled = CorrectionCandidatePolicySettings.model_validate(
        values | {"fallback_service_ids": []}
    )
    assert disabled.model_dump()["fallback_service_ids"] == ()
    configured = CorrectionCandidatePolicySettings.model_validate(
        values | {"fallback_service_ids": ["secondary"]}
    )
    assert configured.route_chain == ("primary", "secondary")
    with pytest.raises(ValidationError, match="repeats"):
        CorrectionCandidatePolicySettings.model_validate(
            values | {"fallback_service_ids": ["primary"]}
        )


def test_resume_bound_is_required_and_has_no_source_ceiling() -> None:
    values = generation_store_payload()
    values.pop("max_resumes_bound", None)
    with pytest.raises(ValidationError, match=r"explicitly|max_resumes_bound"):
        GenerationStoreSettings.model_validate(values)
    configured = GenerationStoreSettings.model_validate(
        values | {"max_resumes_bound": 31, "max_resumes_per_job": 27}
    )
    limits = GenerationStoreLimits(5000, 60, 60, 10, "resume", 27, 31)
    assert configured.max_resumes_bound == limits.max_resumes_bound == 31
    assert configured.max_resumes_per_job == limits.max_resumes_per_job == 27


@pytest.mark.parametrize("bound", [-1, True, 10.5, "10", None])
def test_resume_bound_refuses_invalid_values(bound: object) -> None:
    with pytest.raises(ValidationError):
        GenerationStoreSettings.model_validate(generation_store_payload(max_resumes_bound=bound))


def test_handoff_retry_values_already_fixed_in_baseline_remain_explicit(project_root) -> None:
    values = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))["correction"][
        "store"
    ]
    values = {key: values[key] for key in CorrectionStoreLimits.model_fields}
    configured = CorrectionStoreLimits.model_validate(
        values
        | {
            "handoff_max_attempts": 17,
            "handoff_retry_backoff_seconds": 0.125,
        }
    )
    assert configured.handoff_max_attempts == 17
    assert configured.handoff_retry_backoff_seconds == 0.125
    for field in ("handoff_max_attempts", "handoff_retry_backoff_seconds"):
        with pytest.raises(ValidationError):
            CorrectionStoreLimits.model_validate(
                {key: value for key, value in values.items() if key != field}
            )
        for invalid in (0, -1, True, None):
            with pytest.raises(ValidationError):
                CorrectionStoreLimits.model_validate(values | {field: invalid})


def test_wp8_edit_retry_policy_is_configurable_and_required(project_root) -> None:
    values = yaml.safe_load(
        (project_root / "configs/evaluation/wp8.example.yaml").read_text("utf-8")
    )["generation"]
    configured = WP8GenerationSettings.model_validate(values | {"images_edit_retries": 3})
    assert configured.images_edit_retries == 3
    values.pop("images_edit_retries")
    with pytest.raises(ValidationError, match="images_edit_retries"):
        WP8GenerationSettings.model_validate(values)
    for invalid in (-1, True, 1.5, "3", None):
        with pytest.raises(ValidationError, match="images_edit_retries"):
            WP8GenerationSettings.model_validate(values | {"images_edit_retries": invalid})


@given(
    bound=st.integers(min_value=0, max_value=1000), excess=st.integers(min_value=1, max_value=1000)
)
def test_resume_count_cannot_exceed_its_configured_bound(bound: int, excess: int) -> None:
    with pytest.raises(ValidationError, match="max_resumes"):
        GenerationStoreSettings.model_validate(
            generation_store_payload(max_resumes_bound=bound, max_resumes_per_job=bound + excess)
        )
    with pytest.raises(ValueError):
        GenerationStoreLimits(5000, 60, 60, 10, "resume", bound + excess, bound)


def test_manifest_capability_declaration_has_no_compatibility_default() -> None:
    from tests.unit.test_editor_contracts import capabilities

    values = capabilities().model_dump()
    values.pop("reference_manifest_required")
    with pytest.raises(ValidationError, match="reference_manifest_required"):
        EditorCapabilities.model_validate(values)


def test_manifest_declaration_is_strict_and_bound_to_adapter_evidence() -> None:
    from tests.unit.test_openai_images_editor import config, evidence

    binding = evidence(reference_manifest_required=True)
    configured = config(reference_manifest_required=True, capability_evidence=binding)
    assert configured.reference_manifest_required is True
    with pytest.raises(
        ValidationError, match="capability evidence belongs to another endpoint profile"
    ):
        config(reference_manifest_required=False, capability_evidence=binding)
    for model in (type(configured), type(binding)):
        values = (configured if model is type(configured) else binding).model_dump()
        values.pop("reference_manifest_required")
        with pytest.raises(ValidationError, match="reference_manifest_required"):
            model.model_validate(values)
        for invalid in (None, "true", 1):
            with pytest.raises(ValidationError, match="reference_manifest_required"):
                model.model_validate(values | {"reference_manifest_required": invalid})


def test_manifest_matching_is_provider_neutral_and_checks_claims_even_when_optional(
    monkeypatch,
) -> None:
    import image_correction.correction_pipeline as pipeline

    expected = (SimpleNamespace(reference_id="unit-reference", sha256="a" * 64),)
    monkeypatch.setattr(pipeline, "reference_input_manifest", lambda _request: expected)
    capability = SimpleNamespace(
        capability_id="unit", provider_id="unit-provider", reference_manifest_required=False
    )
    request = SimpleNamespace(request_id="unit-request", capabilities=capability)
    result = SimpleNamespace(
        request_id=request.request_id,
        capability_id="unit",
        status=EditorResultStatus.COMPLETED,
        provenance=None,
    )
    assert _editor_result_problem(request, result) is None
    result.provenance = SimpleNamespace(reference_inputs=expected)
    assert _editor_result_problem(request, result) is None
    result.provenance = SimpleNamespace(
        reference_inputs=(SimpleNamespace(reference_id="other", sha256="b" * 64),)
    )
    assert _editor_result_problem(request, result) == "editor_result_reference_manifest_mismatch"


@pytest.mark.parametrize("provider", ["new-unit-provider", "gemini", "weellm_diffusers"])
def test_required_manifest_cannot_be_bypassed_by_provider_spelling(provider: str) -> None:
    # Unit doubles isolate the pipeline's result gate; no inference or transport is involved.
    capability = SimpleNamespace(
        capability_id="unit-capability", provider_id=provider, reference_manifest_required=True
    )
    request = SimpleNamespace(
        request_id="unit-request", capabilities=capability, references=(object(),)
    )
    result = SimpleNamespace(
        request_id=request.request_id,
        capability_id=capability.capability_id,
        status=EditorResultStatus.COMPLETED,
        provenance=None,
    )
    assert _editor_result_problem(request, result) == "editor_result_reference_manifest_mismatch"


def test_missing_stage_document_is_an_error_even_when_another_check_passes() -> None:
    row = StageRow(
        "unit-stage",
        "on",
        "",
        (StageCheck("present", "enabled", True), StageCheck("absent", "enabled", True)),
    )
    with pytest.raises(FlowProfileError, match="absent"):
        check_stages(SimpleNamespace(stages=(row,)), {"present": {"enabled": True}})


def test_active_stage_with_no_checks_is_not_verified() -> None:
    with pytest.raises(FlowProfileError, match="unit-stage"):
        check_stages(SimpleNamespace(stages=(StageRow("unit-stage", "on", "", ()),)), {})


def test_active_stage_with_no_checks_is_refused_beside_a_passing_stage() -> None:
    rows = (
        StageRow("empty-stage", "on", "", ()),
        StageRow("passing-stage", "on", "", (StageCheck("present", "enabled", True),)),
    )
    with pytest.raises(FlowProfileError, match="empty-stage"):
        check_stages(SimpleNamespace(stages=rows), {"present": {"enabled": True}})


@given(count=st.integers(min_value=1, max_value=8), missing=st.integers(min_value=0, max_value=7))
def test_every_declared_stage_document_must_be_checked(count: int, missing: int) -> None:
    names = [f"unit-document-{index}" for index in range(count)]
    omitted = names[missing % count]
    checks = tuple(StageCheck(name, "enabled", True) for name in names)
    spec = SimpleNamespace(stages=(StageRow("unit-stage", "on", "", checks),))
    built = {name: {"enabled": True} for name in names if name != omitted}
    with pytest.raises(FlowProfileError, match=omitted):
        check_stages(spec, built)


def test_curator_attempt_policy_can_exceed_the_old_source_ceiling(project_root) -> None:
    values = yaml.safe_load(
        (project_root / "configs/knowledge-curator-import.example.yaml").read_text("utf-8")
    )["knowledge_curator_import"]
    configured = CuratorImportProfile.model_validate(values | {"pin_max_attempts": 23})
    assert configured.pin_max_attempts == 23


def test_curator_sibling_choices_are_required_and_overridable(project_root) -> None:
    values = yaml.safe_load(
        (project_root / "configs/knowledge-curator-import.example.yaml").read_text("utf-8")
    )["knowledge_curator_import"]
    for field, override, invalid in (
        ("stamp_asset_concept_kind", True, "true"),
        (
            "default_publisher",
            {
                "publisher_id": "unit-publisher",
                "name": "Unit publisher",
                "authority_tier": "unit-test",
                "jurisdiction": None,
            },
            13,
        ),
    ):
        configured = CuratorImportProfile.model_validate(values | {field: override})
        observed = getattr(configured, field)
        assert (observed.model_dump() if hasattr(observed, "model_dump") else observed) == override
        missing = {key: value for key, value in values.items() if key != field}
        with pytest.raises(ValidationError):
            CuratorImportProfile.model_validate(missing)
        with pytest.raises(ValidationError):
            CuratorImportProfile.model_validate(missing | {field: invalid})


def test_managed_vision_requires_an_explicit_topology_strategy() -> None:
    values = managed_vision_payload() | {"server_strategy": None}
    with pytest.raises(ValidationError, match="server_strategy"):
        VisionSettings.model_validate(values)


def test_editor_resource_budgets_have_no_unconfigured_source_floors(project_root) -> None:
    values = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))["editor"][
        "local_services"
    ]["flux2-klein"]
    resources = values["resources"]
    resources["gpu_vram_budget_bytes"] = dict.fromkeys(
        resources["gpu_vram_budget_bytes"], 512 * 1024**2
    )
    resources["ram_budget_bytes"] = 2 * 1024**3
    resources["gpu_reserve_bytes"] = 0
    configured = LocalEditorSettings.model_validate(values)
    assert configured.resources.ram_budget_bytes == resources["ram_budget_bytes"]
    assert configured.resources.gpu_reserve_bytes == 0


def test_listener_evidence_uses_the_same_configured_memory_domains() -> None:
    from image_correction.openai_images_editor import ManagedListenerBudget

    values = {
        "backend": "flux2_klein_native_mask",
        "vram_budget_bytes": 512 * 1024**2,
        "vram_reserve_bytes": 0,
        "ram_budget_bytes": 2 * 1024**3,
        "weellm_prefetch": False,
        "weellm_cache_to_ram": False,
    }
    assert ManagedListenerBudget.model_validate(values).vram_reserve_bytes == 0
    for field in ("vram_budget_bytes", "ram_budget_bytes"):
        with pytest.raises(ValidationError):
            ManagedListenerBudget.model_validate(values | {field: 0})
    with pytest.raises(ValidationError):
        ManagedListenerBudget.model_validate(values | {"vram_reserve_bytes": -1})


def test_technical_metric_binding_cannot_be_silently_disabled() -> None:
    with pytest.raises(TypeError):
        TechnicalVerificationProfile(
            preservation=NATIVE_ONLY_PRESERVATION,
            max_candidate_bytes=65536,
            max_image_pixels=16,
            outside_support_mode="report",
            max_outside_support_change_ratio=0.1,
            max_protected_change_ratio=0.2,
            pixel_change_threshold=17,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
        )


def test_technical_quality_choices_are_required_at_the_composition_boundary() -> None:
    values = {
        "preservation": NATIVE_ONLY_PRESERVATION,
        "preservation_metric": None,
        "max_candidate_bytes": 65536,
        "max_image_pixels": 16,
        "outside_support_mode": "report",
        "max_outside_support_change_ratio": 0.1,
        "max_protected_change_ratio": 0.2,
        "pixel_change_threshold": 17,
        "fixed_canvas_width": 4,
        "fixed_canvas_height": 4,
    }
    configured = TechnicalVerificationProfile(**values)
    assert configured.pixel_change_threshold == 17
    assert configured.max_outside_support_change_ratio == 0.1
    assert configured.max_protected_change_ratio == 0.2
    assert configured.fixed_canvas_width == configured.fixed_canvas_height == 4
    for key in (
        "max_outside_support_change_ratio",
        "max_protected_change_ratio",
        "pixel_change_threshold",
        "fixed_canvas_width",
        "fixed_canvas_height",
    ):
        with pytest.raises(TypeError):
            TechnicalVerificationProfile(
                **{name: value for name, value in values.items() if name != key}
            )
    for key, invalid in (
        ("max_outside_support_change_ratio", 1.1),
        ("max_protected_change_ratio", -0.1),
        ("pixel_change_threshold", 256),
        ("fixed_canvas_width", 0),
        ("fixed_canvas_height", None),
    ):
        with pytest.raises(ValueError):
            TechnicalVerificationProfile(**(values | {key: invalid}))


@pytest.mark.parametrize("field", ["negative_prompt", "preservation_metric"])
def test_neighboring_editor_and_metric_choices_refuse_omission(project_root, field) -> None:
    values = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))
    if field == "negative_prompt":
        model = LocalEditorSettings
        payload = values["editor"]["local_services"]["sdxl"]
        override = "unit-negative-prompt"
    else:
        model = CorrectionTechnicalVerificationSettings
        payload = next(iter(values["correction"]["technical_verification"].values()))
        payload = payload | {"outside_support_mode": "report"}
        override = {"parameters": parameters(tile_px=24).model_dump(), "calibration": None}
    missing = {key: value for key, value in payload.items() if key != field}
    with pytest.raises(ValidationError):
        model.model_validate(missing)
    configured = model.model_validate(payload | {field: None})
    assert field in configured.model_dump()
    assert configured.model_dump()[field] is None
    configured = model.model_validate(payload | {field: override})
    assert configured.model_dump()[field] == override
    with pytest.raises(ValidationError):
        model.model_validate(payload | {field: 13})


@pytest.mark.parametrize(
    "model,block",
    [
        (PathSettings, "paths"),
        (ModelSetupSettings, "model_setup"),
        (PolicySettings, "policy"),
    ],
)
def test_operational_choices_beside_required_keys_cannot_be_omitted(
    model, block, project_root
) -> None:
    values = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))[block]
    assert values
    model.model_validate(values)
    for key in values:
        missing = {name: value for name, value in values.items() if name != key}
        with pytest.raises(ValidationError):
            model.model_validate(missing)


@pytest.mark.parametrize(
    "fragment",
    [
        "configs/overlays/claude-haiku-primary-arm.example.yaml",
        "configs/overlays/gemini-generator.example.yaml",
    ],
)
def test_permission_fragments_preserve_explicit_base_inheritance(project_root, fragment) -> None:
    base = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))["policy"]
    overlay = yaml.safe_load((project_root / fragment).read_text("utf-8"))["policy"]
    inherited = PolicySettings.model_validate(base | overlay)
    assert inherited.allow_cloud is True
    assert inherited.allow_pose_change == base["allow_pose_change"]
    assert inherited.allow_layout_change == base["allow_layout_change"]


@pytest.mark.parametrize(
    "model,path,field",
    [
        (GeminiEditorSettings, ("editor", "gemini"), "reference_manifest_required"),
        (
            LocalEditorSettings,
            ("editor", "local_services", "flux2-klein"),
            "reference_manifest_required",
        ),
        (
            OpenAIImagesEditorSettings,
            ("editor", "openai_images_routes", "flux2-klein-images-edit"),
            "reference_manifest_required",
        ),
        (
            EditorServiceSelectionSettings,
            ("editor", "services", "flux2-klein-images-edit"),
            "verify_with_diagnostic_support",
        ),
    ],
)
def test_adapter_policy_flags_require_strict_explicit_profile_values(
    model, path, field, project_root
) -> None:
    values = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))
    for key in path:
        values = values[key]
    original = model.model_validate(values)
    configured = model.model_validate(values | {field: not getattr(original, field)})
    assert getattr(configured, field) is not getattr(original, field)
    missing = {key: value for key, value in values.items() if key != field}
    with pytest.raises(ValidationError):
        model.model_validate(missing)
    for invalid in (None, 1, "true"):
        with pytest.raises(ValidationError):
            model.model_validate(missing | {field: invalid})


def test_knowledge_pagination_and_retrieval_use_configured_limits() -> None:
    from tests.unit.test_knowledge_api import _api_settings, _public_runtime

    configured = _api_settings(
        record_scan_limit=501,
        public_page_size=151,
        public_retrieval_default_limit=201,
        public_retrieval_max_limit=301,
        public_request_timeout_ms=25,
    )
    public = KnowledgePublicRuntimeConfig.model_validate(
        _public_runtime().model_dump()
        | {
            "page_size": configured.public_page_size,
            "retrieval_default_limit": configured.public_retrieval_default_limit,
            "retrieval_max_limit": configured.public_retrieval_max_limit,
            "max_payload_bytes": configured.public_max_payload_bytes,
            "request_timeout_ms": configured.public_request_timeout_ms,
        }
    )
    request = RetrievalRequest.model_validate(
        {
            "requirementId": "unit-requirement",
            "query": "unit query",
            "language": "en",
            "domain": "other",
            "limit": 301,
        }
    )
    assert public.page_size == 151 and request.limit == public.retrieval_max_limit == 301


def test_knowledge_payload_budget_has_no_source_minimum_besides_positive_domain() -> None:
    from tests.unit.test_knowledge_api import _api_settings

    curation = _api_settings().curation_limits.model_dump() | {"max_conflict_payload_bytes": 256}
    configured = _api_settings(public_max_payload_bytes=512, curation_limits=curation)
    assert configured.public_max_payload_bytes == 512


@pytest.mark.parametrize(
    "field",
    [
        "public_page_size",
        "public_retrieval_default_limit",
        "public_retrieval_max_limit",
        "public_max_payload_bytes",
        "public_request_timeout_ms",
    ],
)
def test_knowledge_public_policy_requires_positive_explicit_values(field) -> None:
    from tests.unit.test_knowledge_api import _api_settings

    values = _api_settings().model_dump()
    values.pop(field)
    from image_correction.config import KnowledgeApiSettings

    with pytest.raises(ValidationError):
        KnowledgeApiSettings.model_validate(values)
    for invalid in (0, -1, None, True, "1"):
        with pytest.raises(ValidationError):
            KnowledgeApiSettings.model_validate(values | {field: invalid})


def test_knowledge_page_query_default_and_ceiling_come_from_profile(
    project_root, project_tmp
) -> None:
    from image_correction.knowledge_api import create_knowledge_app
    from tests.unit.test_knowledge_api import _api_settings, _import_limits, _public_runtime, _store

    app = create_knowledge_app(
        store=_store(project_root, project_tmp),
        import_limits=_import_limits(),
        api_settings=_api_settings(enable_asset_regions=True, enable_conflicts=True),
        public_runtime=_public_runtime(asset_regions=True, conflicts=True),
        record_scan_limit=17,
        authorizer=None,
    )
    paths = app.openapi()["paths"]
    seen = 0
    for route in (
        "/knowledge-v1/records",
        "/knowledge-v1/assets/{asset_id}/regions",
        "/knowledge-v1/conflicts",
    ):
        for parameter in paths[route]["get"]["parameters"]:
            if parameter["name"] == "limit":
                seen += 1
                assert parameter["schema"]["default"] == 7
                assert parameter["schema"]["maximum"] == 17
    assert seen == 3


def test_selected_scope_cannot_hide_a_missing_selected_document() -> None:
    spec = SimpleNamespace(
        stages=(
            StageRow(
                "unit-stage",
                "on",
                "",
                (
                    StageCheck("selected", "enabled", True),
                    StageCheck("other", "enabled", True),
                ),
            ),
        )
    )
    with pytest.raises(FlowProfileError, match="selected"):
        check_stages(spec, {"other": {"enabled": True}}, selected_documents=frozenset({"selected"}))


def test_a_scope_without_any_active_obligations_is_refused() -> None:
    spec = SimpleNamespace(
        stages=(StageRow("unit-stage", "on", "", (StageCheck("other", "enabled", True),)),)
    )
    with pytest.raises(FlowProfileError, match="no active stage"):
        check_stages(spec, {}, selected_documents=frozenset({"selected"}))


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [OSError, RuntimeError, CorrectionJobStoreError])
@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/v1/correction/jobs"),
        ("get", "/v1/correction/jobs/unit-job"),
        ("get", "/v1/correction/jobs/unit-job/deliverable"),
        ("post", "/v1/correction/jobs/unit-job/support-preview"),
        ("post", "/v1/correction/jobs/unit-job/plan-review"),
        ("post", "/v1/correction/jobs/unit-job/cancel"),
    ],
)
async def test_internal_job_api_errors_are_never_reported_as_invalid_input(
    method,
    path,
    project_tmp,
    monkeypatch,
    error_type,
) -> None:
    from image_correction.correction_jobs_api import (
        _OwnedRequestOperations,
        create_correction_jobs_app,
    )
    from tests.unit.test_correction_jobs_api import api_limits, authorize, composed_runtime

    async def broken_operation(self, operation, **kwargs):
        # A labelled infrastructure-failure double; close the unused coroutine.
        operation.close()
        raise error_type("unit-only private infrastructure detail")

    monkeypatch.setattr(_OwnedRequestOperations, "run", broken_operation)
    app = create_correction_jobs_app(
        runtime=composed_runtime(project_tmp),
        limits=api_limits(),
        planning_factory=lambda *_args: None,
        review_resolver=lambda *_args: None,
        review_importer=lambda *_args: None,
        authorize_request=authorize,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://unit"
    ) as client:
        response = await client.request(method, path, headers={"x-actor": "actor-1"})
    assert response.status_code == 500
    assert "private infrastructure" not in response.text


@pytest.mark.parametrize("status,expected", [("rendered", 0), ("not_run", 2)])
def test_render_arm_cli_refuses_incomplete_render(
    project_tmp, monkeypatch, status, expected
) -> None:
    from types import SimpleNamespace

    import image_correction.vast_flow_profile as flow

    monkeypatch.setattr(flow, "render_arm", lambda *_args, **_kwargs: {"status": status})
    monkeypatch.setattr(flow, "_emit", lambda _report: None)
    args = SimpleNamespace(
        command="render-arm",
        fold_check=False,
        fold_check_record=None,
        arm="unit-arm",
        base_config="configs/unit.yaml",
        run_dir="runs/unit",
    )
    assert flow._run(args, project_tmp, SimpleNamespace()) == expected


def test_render_all_requires_every_declared_service_document(project_tmp, monkeypatch) -> None:
    from types import SimpleNamespace

    import image_correction.vast_flow_profile as flow

    selected = SimpleNamespace(
        config_doc="cfg",
        preflight_doc=None,
        client_doc=None,
        service_docs=("svc",),
    )
    spec = SimpleNamespace(
        flows={"unit": selected},
        documents={"svc": SimpleNamespace(service_kind="vlm")},
        stages=(
            flow.StageRow(
                "unit-stage", "on", "unit obligation", (flow.StageCheck("cfg", "enabled", True),)
            ),
        ),
    )
    # Labelled renderer doubles isolate a missing declared service document. The flow has no
    # knowledge consumer, so the knowledge-reader binding of decision 925 selects nothing.
    monkeypatch.setattr(
        flow, "RenderContext", lambda *_args: SimpleNamespace(built={"cfg": {"enabled": True}})
    )
    monkeypatch.setattr(flow, "_build_flow_runtime", lambda *_args: {"enabled": True})
    monkeypatch.setattr(flow, "_selected_knowledge_profiles", lambda *_args: {})
    monkeypatch.setattr(flow, "_knowledge_listener_apis", lambda *_args: ({}, {}))
    monkeypatch.setattr(flow, "render_services", lambda *_args, **_kwargs: [{"status": "not_run"}])
    monkeypatch.setattr(flow, "render_flow", lambda *_args, **_kwargs: {"status": "rendered"})
    monkeypatch.setattr(flow, "check_references", lambda *_args: {})
    monkeypatch.setattr(flow, "unmeasured_report", lambda *_args: {})
    report = flow.render_all(
        project_tmp, spec, base_config="configs/unit.yaml", run_dir="runs/unit", flows=["unit"]
    )
    assert report["stages_verified"] is False
    assert report["stages"][0]["state"] == "not_run"


@pytest.mark.asyncio
async def test_reviewed_execution_internal_binding_failure_is_a_server_error(monkeypatch) -> None:
    import image_correction.correction_api as api
    from tests.config_factories import make_correction_app

    def broken_binding(*_args):
        raise OSError("unit-private binding failure")

    monkeypatch.setattr(api, "_validate_reviewed_binding", broken_binding)
    app = make_correction_app(resolver=lambda _identity: object())
    item = envelope("unit-execution", no_op_work("unit-job"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://unit"
    ) as client:
        response = await client.post("/v1/reviewed-corrections/execute", files=multipart(item))
    assert response.status_code == 500
    assert "unit-private" not in response.text
