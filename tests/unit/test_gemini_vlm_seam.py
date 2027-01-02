"""R3-VLMN-R3 A1/A2: the provider seam refuses an unconfigured ``gemini`` and carries no image bytes
in a repr.

CPU only. The provider families are labelled in-process doubles; no network or key is used.
"""

from __future__ import annotations

import asyncio
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from image_correction import vlm_providers
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_providers import (
    UNAVAILABLE_CODE,
    VLM_PROVIDERS,
    ClaudeVlmProvider,
    LocalVlmProvider,
    ProviderBuild,
    ProviderEntry,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    provider_from_registry,
)
from tests.support.network_guard import no_network  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_network")

SECRET_BYTES = b"\x89PNG-image-bytes-must-not-be-printed"


def request_with(images: tuple[ProviderImage, ...]) -> ProviderRequest:
    return ProviderRequest(
        call_id="call-1",
        prompt_revision="rev",
        system_text="system",
        user_text="user",
        schema={},
        images=images,
    )


def test_a_request_repr_never_shows_the_image_bytes_or_the_images_field() -> None:
    image = ProviderImage(label="source", mime_type="image/png", data=SECRET_BYTES)

    request = request_with((image,))

    for text in (repr(request), repr(image), str(request)):
        assert "PNG-image-bytes" not in text and "89PNG" not in text
    assert "images" not in repr(request)
    assert request.images == (image,)


def test_a_request_carries_no_image_by_default() -> None:
    assert ProviderRequest("c", "r", "s", "u", {}).images == ()


def spy_registry(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The registry with spy factories for the two other families; ``gemini`` keeps its own."""

    called: list[str] = []

    def spy(name: str) -> Any:
        def factory(resolved: Any, build: ProviderBuild) -> Any:
            called.append(name)
            return SimpleNamespace(name=name)

        return factory

    rows = {
        "local": ProviderEntry("local", cloud=False, metered=False, factory=spy("local")),
        "claude": ProviderEntry("claude", cloud=True, metered=True, factory=spy("claude")),
        "gemini": VLM_PROVIDERS["gemini"],
    }
    monkeypatch.setattr(vlm_providers, "VLM_PROVIDERS", MappingProxyType(rows))
    return called


@pytest.mark.parametrize(
    ("block", "cloud"),
    [
        (None, True),
        (SimpleNamespace(enabled=False), True),
        (SimpleNamespace(enabled=True), False),
        (SimpleNamespace(enabled=True), True),  # no gemini stage named by the build
    ],
)
def test_the_registry_refuses_gemini_without_an_enabled_block_and_calls_no_other_family(
    monkeypatch: pytest.MonkeyPatch, block: object, cloud: bool
) -> None:
    called = spy_registry(monkeypatch)
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            gemini_vlm=block, claude=object(), policy=SimpleNamespace(allow_cloud=cloud)
        )
    )

    with pytest.raises(ProviderSetupError, match="vlm_gemini_not_enabled"):
        provider_from_registry("gemini", resolved, ProviderBuild(model_id="m", call_prefix="p"))

    assert called == []


def test_a_family_without_a_factory_is_refused_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = dict(VLM_PROVIDERS)
    rows["gemini"] = ProviderEntry("gemini", cloud=True, metered=True, factory=None)
    monkeypatch.setattr(vlm_providers, "VLM_PROVIDERS", MappingProxyType(rows))

    with pytest.raises(ProviderSetupError, match=UNAVAILABLE_CODE):
        provider_from_registry(
            "gemini", SimpleNamespace(), ProviderBuild(model_id="m", call_prefix="p")
        )


def test_the_spy_registry_does_reach_the_real_families_so_the_refusal_above_is_not_vacuous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = spy_registry(monkeypatch)
    build = ProviderBuild(model_id="m", call_prefix="p")

    provider_from_registry("local", SimpleNamespace(), build)
    provider_from_registry("claude", SimpleNamespace(), build)

    assert called == ["local", "claude"]


def test_the_gemini_row_is_cloud_metered_and_has_the_lazy_factory() -> None:
    row = VLM_PROVIDERS["gemini"]

    assert (row.cloud, row.metered) == (True, True)
    assert row.factory is vlm_providers._gemini_factory


def complete(provider: Any, request: ProviderRequest) -> Any:
    return asyncio.run(
        provider.complete(
            request,
            lambda value: value,
            job_id="job",
            deadline=1.0,
            role_cap=None,
            seen=ReplyCapture(),
        )
    )


def test_the_claude_provider_refuses_images_before_it_touches_a_controller() -> None:
    # No controller exists on this instance: the refusal must precede every use of it.
    provider = object.__new__(ClaudeVlmProvider)
    # Only the role is set: the refusal reads it (the reference judge alone takes pictures).
    provider._role = "planner"
    request = request_with((ProviderImage("source", "image/png", SECRET_BYTES),))

    with pytest.raises(ProviderSetupError, match="no images"):
        complete(provider, request)


def test_the_local_provider_refuses_images_before_it_opens_a_client() -> None:
    def never_context(*_: object) -> Any:
        raise AssertionError("the client context must not open for an image request")

    provider = LocalVlmProvider(
        model_id="m",
        vlm_stage="planner",
        client_context=never_context,
        cleanup_timeout_seconds=1.0,
        call_prefix="p",
    )
    request = request_with((ProviderImage("source", "image/png", SECRET_BYTES),))

    with pytest.raises(ProviderSetupError, match="no images"):
        complete(provider, request)
    assert asyncio.run(provider.reservations("job")) == 0
