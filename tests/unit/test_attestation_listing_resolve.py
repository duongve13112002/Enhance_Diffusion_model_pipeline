"""Decisions 537, 564: every ``verification.attesting_providers`` listing is re-checked at resolve.

The validators refuse an unlisted attester at load, but ``model_copy`` and ``model_construct`` skip
validators (production uses both), so a settings object built that way could attest through an
unlisted provider. ``_verify_attestation_listings`` repeats each listing rule from the object
itself and ``resolve_runtime_settings`` calls it (decision 1011 retired the Claude verification
escalation site). Each of the validator-only sites gets a
``model_copy`` probe: the listed object passes, the same object copied with the listing removed
(or another provider listed) is refused by name, and no validator runs in between.

Labelled fixtures only: profiles from the repository's own test builders; no network.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import image_correction.config as config_module
from image_correction.config import ConfigurationError, RuntimeSettings
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_count_routes import claude_route_payload
from tests.unit.test_gemini_edit_profiles import edit_raw, with_path
from tests.unit.test_model_memory_config import runtime as memory_runtime
from tests.unit.test_reference_verifier_provider import payload as reference_payload
from tests.unit.test_vlm_gaps_1a_count import count_raw
from tests.unit.test_vlm_gaps_1b_config import sam_gemini_raw, sam_raw

pytestmark = pytest.mark.usefixtures("no_network")

REFUSAL = "listed in verification.attesting_providers"


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(bind_used_roles(copy.deepcopy(raw)))


def with_listing(settings: RuntimeSettings, listed: tuple[str, ...]) -> RuntimeSettings:
    """A ``model_copy`` that changes only the listing: no validator runs on the result."""

    return settings.model_copy(
        update={
            "verification": settings.verification.model_copy(update={"attesting_providers": listed})
        }
    )


def reference_claude() -> RuntimeSettings:
    raw = reference_payload("claude")
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    return load(raw)


def reference_local() -> RuntimeSettings:
    raw = reference_payload("local")
    raw["verification"].update(provider_id="local", model_id="qwen35-2b")
    raw["vlm_role_backends"]["edit_verifier"] = "local_vlm"
    raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    return load(raw)


def memory_claude() -> RuntimeSettings:
    return load(memory_runtime())


def memory_gemini() -> RuntimeSettings:
    """The Claude confirmer re-labelled ``gemini`` by ``model_copy`` (no validator runs)."""

    base = memory_claude()
    pipeline = base.generation_pipeline
    assert pipeline is not None and pipeline.model_memory_pass is not None
    memory = pipeline.model_memory_pass
    confirmers = tuple(
        item.model_copy(update={"provider_id": "gemini"}) if item.provider_id == "claude" else item
        for item in memory.confirmers
    )
    assert any(item.provider_id == "gemini" for item in confirmers)
    return base.model_copy(
        update={
            "generation_pipeline": pipeline.model_copy(
                update={"model_memory_pass": memory.model_copy(update={"confirmers": confirmers})}
            )
        }
    )


def claude_count() -> RuntimeSettings:
    return load(claude_route_payload())


def gemini_count() -> RuntimeSettings:
    raw = count_raw()
    raw["verification"]["attesting_providers"] = ["local", "gemini"]
    return load(raw)


def gemini_edit_verifier() -> RuntimeSettings:
    return load(with_path(edit_raw(), "verification.attesting_providers", ["local", "gemini"]))


def attesting(settings: RuntimeSettings) -> RuntimeSettings:
    """``use: attest`` set by ``model_copy`` (the loader would also demand a bound report)."""

    block = settings.count_verification
    assert block is not None
    return settings.model_copy(
        update={"count_verification": block.model_copy(update={"use": "attest"})}
    )


def sam_attest_claude() -> RuntimeSettings:
    return attesting(load(sam_raw("claude")))


def sam_attest_gemini() -> RuntimeSettings:
    return attesting(load(sam_gemini_raw()))


# (case id, builder, the provider the site requires listed)
SITES: tuple[tuple[str, Callable[[], RuntimeSettings], str], ...] = (
    ("reference-verifier-claude", reference_claude, "claude"),
    ("reference-verifier-local", reference_local, "local"),
    ("model-memory-confirmer-claude", memory_claude, "claude"),
    ("model-memory-confirmer-gemini", memory_gemini, "gemini"),
    ("claude-count-counter", claude_count, "claude"),
    ("gemini-count-counter", gemini_count, "gemini"),
    ("gemini-edit-verifier", gemini_edit_verifier, "gemini"),
    ("sam-concept-attest-claude", sam_attest_claude, "claude"),
    ("sam-concept-attest-gemini", sam_attest_gemini, "gemini"),
)


@pytest.mark.parametrize(
    ("builder", "provider"), [site[1:] for site in SITES], ids=[s[0] for s in SITES]
)
def test_a_model_copy_without_the_listing_is_refused_at_resolve(
    builder: Callable[[], RuntimeSettings], provider: str
) -> None:
    settings = builder()
    listed = with_listing(settings, ("local", provider))
    config_module._verify_attestation_listings(listed)  # the listed object passes

    for unlisted in ((), tuple(p for p in ("claude", "gemini") if p != provider)):
        with pytest.raises(ConfigurationError, match=f"{provider} {REFUSAL}"):
            config_module._verify_attestation_listings(with_listing(settings, unlisted))


@pytest.mark.parametrize("builder", [site[1] for site in SITES], ids=[s[0] for s in SITES])
def test_resolve_runtime_settings_runs_the_listing_check(
    builder: Callable[[], RuntimeSettings], project_tmp: Path
) -> None:
    # The wiring: the public resolver, not the helper, refuses the unlisted copy.
    unlisted = with_listing(builder(), ())

    with pytest.raises(ConfigurationError, match=REFUSAL):
        config_module.resolve_runtime_settings(unlisted, project_tmp)


def test_an_off_check_or_a_local_confirmer_needs_no_listing() -> None:
    off = reference_claude()
    pipeline = off.generation_pipeline
    assert pipeline is not None
    block = pipeline.retrieval.reference_verification
    assert block is not None
    off_pipeline = pipeline.model_copy(
        update={
            "retrieval": pipeline.retrieval.model_copy(
                update={"reference_verification": block.model_copy(update={"mode": "off"})}
            )
        }
    )
    config_module._verify_attestation_listings(
        with_listing(off.model_copy(update={"generation_pipeline": off_pipeline}), ())
    )
    # A qualify_only sam translator attests nothing, so it needs no listing.
    qualify_only = load(sam_raw("claude"))
    config_module._verify_attestation_listings(with_listing(qualify_only, ()))
