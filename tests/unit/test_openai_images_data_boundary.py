"""Data-boundary classification for editor routes and its three consumer sites (R2 WP7).

``self_hosted`` Images Edit routes use the normal reference projections and need no cloud
policy; ``third_party`` keeps the cloud handling. Gemini is always third-party and a
``project_editor_v1`` route is project-operated. The former protocol-set test lived in
``register_reviewed_authorization``, ``_import_reviewed_authorization`` and
``register_human_reviewed_plan``; each is exercised here with real resolved settings.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from prompt_token_fakes import counter_for
from pydantic import ValidationError
from test_openai_images_correction_route import (
    DUMMY_KEY,
    ROUTE,
    Registry,
    Runtime,
    hosted_reference_transfer,
    profile_payload,
    resolved_for,
)

import image_correction.correction_production as production_module
from image_correction.config import (
    ConfigurationError,
    EditorSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_production import (
    CorrectionProductionComposition,
    _import_reviewed_authorization,
    _load_route_capabilities,
    _openai_images_route_config,
)
from image_correction.correction_review_operator import (
    HumanPlanReview,
    register_human_reviewed_plan,
)
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteError,
    OpenAIImagesCorrectionRouteExecutor,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2028, 1, 1, tzinfo=UTC)


class _AssetsLoadedError(Exception):
    """Stops a consumer right after it chose its reference projection."""


class RecordingRuntime:
    def __init__(self) -> None:
        self.cloud_flags: list[bool] = []
        # F4: an ordinary reviewed plan has no frozen placement proposal for its job, and
        # (AUTO-ADD) no automatic placement artifact either.
        self.store = SimpleNamespace(
            get_job=self._job,
            placement_for_child=lambda _job_id: None,
            artifacts_for_job=lambda _job_id: (),
        )

    @staticmethod
    def _job(job_id: str) -> Any:
        return SimpleNamespace(
            job_id=job_id,
            actor_id="actor-1",
            etag="e" * 64,
            state=CorrectionJobState.AWAITING_PLAN_REVIEW,
            deadline_at=NOW + timedelta(hours=1),
            candidate_index=0,
        )

    def load_request_assets(self, job_id: str, *, cloud_editor: bool, evaluated_at: Any) -> Any:
        self.cloud_flags.append(cloud_editor)
        return SimpleNamespace(references=object())


class RecordingRegistry:
    def register(self, *_args: object, **_kwargs: object) -> tuple[object, bool]:
        return object(), True

    def import_manifest(self, *_args: object, **_kwargs: object) -> tuple[object, bool]:
        return SimpleNamespace(authorization_id="authorization-1"), True


def test_route_classification_is_explicit_per_protocol() -> None:
    self_hosted = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein.example.yaml", ROOT
    ).settings.editor
    assert self_hosted.route_data_boundary("vllm-omni-flux2-klein") == "self_hosted"
    assert not self_hosted.route_uses_cloud_boundary("vllm-omni-flux2-klein")
    third_party = load_runtime_settings(
        "configs/external-openai-images.example.yaml", ROOT
    ).settings.editor
    assert third_party.route_data_boundary("external-openai-images") == "third_party"
    assert third_party.route_uses_cloud_boundary("external-openai-images")
    evaluation = load_runtime_settings(
        "configs/r1-c06-three-route-evaluation.example.yaml", ROOT
    ).settings.editor
    assert evaluation.route_data_boundary("gemini-c06") == "third_party"
    assert evaluation.route_data_boundary("sdxl") == "project_operated"
    assert evaluation.route_data_boundary("flux2-klein") == "project_operated"
    assert not evaluation.route_uses_cloud_boundary("sdxl")
    with pytest.raises(ConfigurationError, match="not configured"):
        evaluation.route_data_boundary("missing-route")
    assert evaluation.openai_images_for_route("sdxl") is None
    unbound = EditorSettings(services=dict(third_party.services), openai_images=None)
    with pytest.raises(ConfigurationError, match="endpoint settings"):
        unbound.route_data_boundary("external-openai-images")


def test_self_hosted_route_needs_no_cloud_policy_and_third_party_does() -> None:
    payload = profile_payload()
    assert payload["policy"]["allow_cloud"] is False
    assert RuntimeSettings.model_validate(payload).editor.openai_images is not None
    images = payload["editor"]["openai_images"]
    images["data_boundary"] = "third_party"
    images["reference_transfer"] = hosted_reference_transfer(images)
    with pytest.raises(ValidationError, match="requires cloud policy approval"):
        RuntimeSettings.model_validate(payload)
    payload["policy"]["allow_cloud"] = True
    accepted = RuntimeSettings.model_validate(payload)
    assert accepted.editor.route_uses_cloud_boundary(ROUTE)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"data_boundary": None}, "data_boundary"),
        ({"base_url": "http://vllm-omni.internal.example:8000/v1"}, "HTTPS"),
        ({"service_api_key_file": None}, "requires a service key file"),
        ({"allow_remote_endpoint": False}, "non-loopback base_url requires explicit"),
    ],
)
def test_self_hosted_endpoint_still_requires_https_and_a_key_file(
    updates: dict[str, Any], message: str
) -> None:
    payload = profile_payload()
    payload["editor"]["openai_images"].update(updates)
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(payload)
    missing = profile_payload()
    del missing["editor"]["openai_images"]["data_boundary"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        RuntimeSettings.model_validate(missing)


def test_one_openai_route_per_endpoint_binding() -> None:
    payload = profile_payload()
    services = payload["editor"]["services"]
    services["second-openai-route"] = dict(services[ROUTE])
    with pytest.raises(ValidationError, match="cannot share one endpoint binding"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("boundary", "allow_cloud", "expected"),
    [("self_hosted", False, False), ("third_party", True, True)],
)
def test_authorization_registration_and_import_use_the_route_boundary(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
    allow_cloud: bool,
    expected: bool,
) -> None:
    resolved = resolved_for(
        project_tmp, "http://127.0.0.1:9/v1", data_boundary=boundary, allow_cloud=allow_cloud
    )
    runtime = RecordingRuntime()
    composition = CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=runtime,  # type: ignore[arg-type]
        registry=RecordingRegistry(),  # type: ignore[arg-type]
        resolved=resolved,
        route_capability_ids={ROUTE: f"{ROUTE}-capability"},
    )
    authorization = SimpleNamespace(
        authorization_id="authorization-1",
        actor_id="actor-1",
        job_id="job-1",
        service_id=ROUTE,
        capability_id=f"{ROUTE}-capability",
    )
    composition.register_reviewed_authorization(
        authorization,  # type: ignore[arg-type]
        idempotency_key="register-1",
        evaluated_at=NOW,
    )
    monkeypatch.setattr(
        production_module,
        "decode_reviewed_execution_authorization",
        lambda _payload: authorization,
    )
    _import_reviewed_authorization(
        resolved,
        runtime,  # type: ignore[arg-type]
        RecordingRegistry(),  # type: ignore[arg-type]
        {ROUTE: f"{ROUTE}-capability"},
        b"manifest",
        idempotency_key="import-1",
        actor_id="actor-1",
        job_id="job-1",
        evaluated_at=NOW,
    )
    assert runtime.cloud_flags == [expected, expected]


@pytest.mark.parametrize(
    ("boundary", "allow_cloud", "expected"),
    [("self_hosted", False, False), ("third_party", True, True)],
)
def test_human_review_operator_uses_the_route_boundary(
    project_tmp: Path, boundary: str, allow_cloud: bool, expected: bool
) -> None:
    resolved = resolved_for(
        project_tmp, "http://127.0.0.1:9/v1", data_boundary=boundary, allow_cloud=allow_cloud
    )
    runtime = RecordingRuntime()

    def stop_after_assets(job_id: str, *, cloud_editor: bool, evaluated_at: Any) -> Any:
        runtime.cloud_flags.append(cloud_editor)
        raise _AssetsLoadedError

    runtime.load_request_assets = stop_after_assets  # type: ignore[method-assign]
    composition = CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=runtime,  # type: ignore[arg-type]
        registry=RecordingRegistry(),  # type: ignore[arg-type]
        resolved=resolved,
        route_capability_ids={ROUTE: f"{ROUTE}-capability"},
    )
    decision = HumanPlanReview(
        job_id="job-1",
        actor_id="actor-1",
        reviewer_id="reviewer-1",
        expected_job_etag="e" * 64,
        expected_bundle_sha256="b" * 64,
        approved_plan_sha256="a" * 64,
        authorization_id="authorization-1",
        idempotency_key="review-1",
        service_id=ROUTE,
        capability_id=f"{ROUTE}-capability",
        reviewed_at=NOW,
        support_evidence=object(),  # type: ignore[arg-type]
        expected_sam_provenance=None,
        editor_seed=None,
    )
    with pytest.raises(_AssetsLoadedError):
        register_human_reviewed_plan(composition, decision, evaluated_at=NOW)
    assert runtime.cloud_flags == [expected]


@pytest.mark.parametrize(
    ("boundary", "allow_cloud"), [("self_hosted", False), ("third_party", True)]
)
def test_executor_loads_request_assets_with_the_route_boundary(
    project_tmp: Path, boundary: str, allow_cloud: bool
) -> None:
    resolved = resolved_for(
        project_tmp, "http://127.0.0.1:9/v1", data_boundary=boundary, allow_cloud=allow_cloud
    )
    capabilities = _load_route_capabilities(resolved, ROUTE)
    registry = Registry(capabilities)
    runtime = Runtime(registry, expect_cloud=boundary == "third_party")
    config = _openai_images_route_config(resolved, ROUTE)
    executor = OpenAIImagesCorrectionRouteExecutor(
        resolved=resolved,
        service_id=ROUTE,
        capabilities=capabilities,
        config=config,
        registry=registry,  # type: ignore[arg-type]
        runtime_loader=lambda: runtime,  # type: ignore[arg-type,return-value]
        technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
        sam_client_factory=lambda: None,  # type: ignore[arg-type,return-value]
        credential_provider=lambda: DUMMY_KEY,
        # Decision 64: both boundaries guard the external FLUX.2 Klein prompt.
        prompt_token_counter=counter_for(config),
    )
    authorization = registry.for_job_route("job-b", ROUTE)
    if boundary == "third_party":
        # A cloud route re-checks the job's own policy, not only the profile policy.
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="policy"):
            executor._revalidate(authorization, source_sha256="0" * 64)
    else:
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="source"):
            executor._revalidate(authorization, source_sha256="0" * 64)
    assert runtime.cloud_flags == [boundary == "third_party"]


def test_third_party_executor_refuses_a_profile_without_cloud_policy(project_tmp: Path) -> None:
    resolved = resolved_for(
        project_tmp, "http://127.0.0.1:9/v1", data_boundary="third_party", allow_cloud=True
    )
    capabilities = _load_route_capabilities(resolved, ROUTE)
    policy = resolved.settings.policy.model_copy(update={"allow_cloud": False})
    drifted = resolved.settings.model_copy(update={"policy": policy})
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="cloud policy"):
        OpenAIImagesCorrectionRouteExecutor(
            resolved=SimpleNamespace(settings=drifted),  # type: ignore[arg-type]
            service_id=ROUTE,
            capabilities=capabilities,
            config=_openai_images_route_config(resolved, ROUTE),
            registry=Registry(capabilities),  # type: ignore[arg-type]
            runtime_loader=lambda: None,  # type: ignore[arg-type,return-value]
            technical_profile=technical_profiles_from_runtime(resolved)[ROUTE],
            sam_client_factory=lambda: None,  # type: ignore[arg-type,return-value]
            credential_provider=lambda: DUMMY_KEY,
        )


def test_images_route_timeout_is_part_of_the_candidate_stage_budget() -> None:
    payload = profile_payload()
    service = payload["correction"]["service"]
    covered = (
        service["candidate_timeout_seconds"]
        - service["support_timeout_seconds"]
        - service["cleanup_timeout_seconds"]
    )
    payload["editor"]["openai_images"]["request_timeout_seconds"] = float(covered)
    assert RuntimeSettings.model_validate(payload).editor.openai_images is not None
    payload["editor"]["openai_images"]["request_timeout_seconds"] = float(covered) + 1.0
    with pytest.raises(ValidationError, match="correction candidate stage must cover"):
        RuntimeSettings.model_validate(payload)
