"""T-VLM-GAPS-1B: composition and qualification gates of the cloud SAM concept call (decision 555).

Fail-closed invariant: a cloud concept client is composed only for a profile that names a cloud
provider in ``count_verification.sam``; a local or missing choice is refused, and a cloud
translator is never qualified, so no count route can attest through one. CPU only, no key and no
socket; the profile is a real validated one and the resolved settings a labelled stand-in.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.concept_provider_clients import (
    cloud_concept_client_factory,
    cloud_translator_identity,
)
from image_correction.count_qualification import CountQualificationError, _translator_identity
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_vlm_gaps_1b_config import load, sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")


def resolved_of(provider: str | None) -> Any:
    sam = (
        None
        if provider is None
        else SimpleNamespace(concept_provider_id=provider, concept_max_calls_per_job=1)
    )
    block = SimpleNamespace(sam=sam)
    return SimpleNamespace(settings=SimpleNamespace(count_verification=block))


def test_a_local_concept_provider_composes_no_cloud_client() -> None:
    with pytest.raises(ValueError, match="not a cloud provider"):
        cloud_concept_client_factory(resolved_of("local"))


@pytest.mark.parametrize("provider", ["openai", "Claude", "gemini "])
def test_an_unknown_or_misspelled_provider_composes_nothing(provider: str) -> None:
    with pytest.raises(ValueError, match="not a cloud provider"):
        cloud_concept_client_factory(resolved_of(provider))


def test_a_missing_sam_block_or_provider_is_refused() -> None:
    with pytest.raises(ValueError, match="concept_provider_id is required"):
        cloud_concept_client_factory(resolved_of(None))


def test_a_claude_concept_provider_without_the_claude_block_is_refused() -> None:
    with pytest.raises(ValueError, match="needs the claude block"):
        cloud_concept_client_factory(
            SimpleNamespace(
                settings=SimpleNamespace(
                    count_verification=SimpleNamespace(
                        sam=SimpleNamespace(
                            concept_provider_id="claude", concept_max_calls_per_job=1
                        )
                    ),
                    claude=None,
                )
            )
        )


@pytest.mark.parametrize("raw", [sam_raw(), sam_gemini_raw()], ids=["claude", "gemini"])
def test_no_qualification_names_a_cloud_translator(raw: dict[str, Any]) -> None:
    settings = load(raw)
    with pytest.raises(CountQualificationError, match="cannot be qualified"):
        _translator_identity(settings)


def test_the_cloud_translator_identity_names_provider_and_model_only() -> None:
    settings = load(sam_gemini_raw())
    resolved = SimpleNamespace(settings=settings)
    identity = cloud_translator_identity(resolved)  # type: ignore[arg-type]
    assert set(identity) == {"provider_id", "model_id"}
    assert identity == {"provider_id": "gemini", "model_id": settings.gemini_vlm.model}  # type: ignore[union-attr]


def test_a_claude_translator_identity_names_the_claude_model() -> None:
    settings = load(sam_raw())
    identity = cloud_translator_identity(SimpleNamespace(settings=settings))  # type: ignore[arg-type]
    assert identity == {"provider_id": "claude", "model_id": settings.claude.model_id}  # type: ignore[union-attr]


def test_a_cloud_translator_identity_without_its_block_is_refused() -> None:
    with pytest.raises(ValueError, match="not a configured cloud provider"):
        cloud_translator_identity(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=SimpleNamespace(
                    count_verification=SimpleNamespace(
                        sam=SimpleNamespace(concept_provider_id="gemini")
                    ),
                    claude=None,
                    gemini_vlm=None,
                )
            )
        )
