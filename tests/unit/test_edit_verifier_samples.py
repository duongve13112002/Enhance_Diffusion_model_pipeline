"""Check durable consent at both editor routes before post-edit verifier composition."""

import hashlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from image_correction.contracts import CorrectionPolicy
from image_correction.gemini_correction_route import (
    GeminiCorrectionRouteError,
    GeminiCorrectionRouteExecutor,
)
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteError,
    OpenAIImagesCorrectionRouteExecutor,
)
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    declare_user_references,
)
from tests.unit.test_support_assembly import SOURCE
from tests.unit.test_user_supplied_references import user_reference


@pytest.mark.parametrize(
    "route,refusal",
    [
        (OpenAIImagesCorrectionRouteExecutor, OpenAIImagesCorrectionRouteError),
        (GeminiCorrectionRouteExecutor, GeminiCorrectionRouteError),
    ],
)
@pytest.mark.parametrize(
    "provider,consent,permitted",
    [
        ("local", "absent", True),
        ("claude", "absent", False),
        ("claude", "exact", True),
        ("gemini", "reversed", False),
        ("gemini", "exact", True),
    ],
)
def test_editor_cloud_grant_does_not_replace_comparison_consent(
    route: Any, refusal: type[RuntimeError], provider: str, consent: str, permitted: bool
) -> None:
    # Only the store, registry and unused services are doubles. No network or live model.
    policy = CorrectionPolicy(allow_cloud=True, preservation_mode="semantic", max_extra_vlm_calls=0)
    samples = (user_reference(1), user_reference(2))
    metadata = declare_user_references(samples)
    if consent != "absent":
        granted = samples if consent == "exact" else samples[::-1]
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(item.sha256 for item in granted)
    assets = SimpleNamespace(
        request=SimpleNamespace(policy=policy, upstream_metadata=metadata),
        source_bytes=SOURCE,
        references=(),
        user_references=samples,
    )
    runtime = SimpleNamespace(load_request_assets=Mock(return_value=assets))
    settings = SimpleNamespace(correction=None, verification=SimpleNamespace(provider_id=provider))
    capability = object()
    registry = SimpleNamespace(validate_destination_now=Mock())
    executor = SimpleNamespace(
        _resolved=SimpleNamespace(settings=settings),
        _runtime_loader=lambda: runtime,
        _cloud_editor=True,
        _registry=registry,
        _capabilities=capability,
    )
    authorization = SimpleNamespace(
        job_id="job-1",
        support_request=SimpleNamespace(policy=policy, capabilities=capability),
    )
    sink: list[Any] = []

    def revalidate() -> bytes:
        return route._revalidate(
            executor,
            authorization,
            source_sha256=hashlib.sha256(SOURCE).hexdigest(),
            user_reference_sink=sink,
        )

    if permitted:
        assert revalidate() == SOURCE
        assert sink == list(samples)
        registry.validate_destination_now.assert_called_once()
    else:
        with pytest.raises(refusal, match=USER_REFERENCES_CLOUD_NOT_ALLOWED):
            revalidate()
        registry.validate_destination_now.assert_not_called()
        assert not sink
