"""R3-REFVERIFY-B: the reference verifier's VLM provider is a profile choice (decisions 454, 477).

CPU only, no credential and no socket: the settings layer is exercised on real profiles, the
runtime composition on the real ledger under the test's project directory, and the dispatch with
labelled stand-ins. Fail-closed allowlist invariant: a reference check reaches Claude only when
``reference_verification.provider_id`` says ``claude`` AND the arm window grants
``reference_verify_primary``, the profile allows cloud use and counts calls (no SDK retry); every
other state refuses at load or at composition and never falls back to the local verifier.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.claude_reference_verifier as claude_module
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_reference_verifier import (
    ClaudeReferenceVerifier,
    claude_reference_verifier_from_settings,
)
from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED
from image_correction.config import RuntimeSettings
from image_correction.generation_pipeline_runtime import reference_verifier_from_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.test_generation_verifier_select import composed, overlay_payload

pytestmark = pytest.mark.usefixtures("no_network")


def payload(provider: str = "claude", **verification: Any) -> dict[str, Any]:
    raw = overlay_payload()
    block = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    block["provider_id"] = provider
    block.update(verification)
    if provider == "claude":
        bind_role_to_cloud(raw, "reference_verifier")
    return raw


def load(raw: dict[str, Any]) -> RuntimeSettings:
    # Decision 1011: each used role binds the one backend its fields name (test-only step).
    return RuntimeSettings.model_validate(bind_used_roles(raw))


def reference_block(settings: RuntimeSettings) -> Any:
    assert settings.generation_pipeline is not None
    return settings.generation_pipeline.retrieval.reference_verification


# ----------------------------------------------------------------------------- the settings layer


def test_a_window_that_grants_the_reference_role_admits_the_claude_provider() -> None:
    settings = load(payload("claude"))
    assert reference_block(settings).provider_id == "claude"
    assert settings.claude is not None
    assert settings.claude.escalation.allows("reference_verify_primary")


def test_the_local_provider_loads_without_the_reference_role() -> None:
    settings = load(overlay_payload(claude_verifier=False))
    assert reference_block(settings).provider_id == "local"
    assert settings.claude is not None
    assert not settings.claude.escalation.allows("reference_verify_primary")


def test_the_reference_provider_does_not_move_the_verification_provider_or_its_trust() -> None:
    # Reference verification is not attestation: the verifier's provider, model and independence
    # scope are read from ``verification`` only, so switching the reference key changes none.
    claude_reference = load(payload("claude"))
    local_reference = load(payload("local"))
    assert reference_block(claude_reference).provider_id == "claude"
    assert reference_block(local_reference).provider_id == "local"
    assert claude_reference.verification == local_reference.verification
    assert claude_reference.merged_vlm == local_reference.merged_vlm
    assert claude_reference.verification.provider_id == "claude"


def test_a_local_verifier_profile_may_still_meter_the_reference_check_through_claude() -> None:
    raw = payload("claude")
    local = overlay_payload(claude_verifier=False)["verification"]
    # Decision 537: the metered provider is listed.
    local["attesting_providers"] = ["local", "claude"]
    raw["verification"] = local
    raw["vlm_role_backends"]["edit_verifier"] = "local_vlm"
    raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    settings = load(raw)
    assert settings.verification.provider_id == local["provider_id"] == "local"
    assert reference_block(settings).provider_id == "claude"


LISTING_REFUSAL = r"reference_verification\.provider_id \w+ must be listed"


@pytest.mark.parametrize("provider", ["claude", "local"])
@pytest.mark.parametrize("attesting", [[], ["gemini"]])
def test_an_unlisted_reference_provider_is_refused_at_load(
    provider: str, attesting: list[str]
) -> None:
    # Decision 537: the reference verdict admits or drops references, so its provider is listed.
    raw = payload(provider)
    raw["verification"]["attesting_providers"] = attesting
    with pytest.raises(ValidationError, match=LISTING_REFUSAL):
        load(raw)


@pytest.mark.parametrize(
    ("provider", "attesting"),
    [("claude", ["claude"]), ("claude", ["local", "claude"]), ("local", ["local", "claude"])],
)
def test_a_listed_reference_provider_loads_whichever_other_providers_are_listed(
    provider: str, attesting: list[str]
) -> None:
    raw = payload(provider)
    if provider == "local":
        raw["verification"].update(provider_id="local", model_id="qwen35-2b")
        raw["vlm_role_backends"]["edit_verifier"] = "local_vlm"
        raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    raw["verification"]["attesting_providers"] = attesting
    assert reference_block(load(raw)).provider_id == provider


def test_a_reference_check_that_is_off_needs_no_listing() -> None:
    raw = payload("local", mode="off")
    raw["verification"]["attesting_providers"] = ["claude"]
    assert reference_block(load(raw)).mode == "off"


@pytest.mark.parametrize("provider", ["claude", "local"])
def test_the_composition_refuses_an_unlisted_reference_provider_before_any_adapter(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("an unlisted provider must compose no verifier")

    monkeypatch.setattr(claude_module, "claude_reference_verifier_from_settings", refuse)
    with pytest.raises(ClaudeSetupError, match="reference_verifier_not_listed"):
        reference_verifier_from_settings(
            stub(provider, attesting=("gemini",)), local_context=lambda: None, ledger=None
        )


def test_the_claude_reference_composition_itself_refuses_an_unlisted_claude() -> None:
    # Defence in depth for a direct caller of the Claude composition.
    with pytest.raises(ClaudeSetupError, match="reference_verifier_not_listed"):
        claude_reference_verifier_from_settings(
            stub("claude", attesting=("local",)),
            ledger=object(),  # type: ignore[arg-type]
        )
    # Decision 555 (1B): a model-memory confirmation lifts a cap, so it needs the listing too;
    # a listed one proceeds to the profile check.
    unlisted = SimpleNamespace(
        settings=SimpleNamespace(
            claude=None, verification=SimpleNamespace(attesting_providers=("local",))
        )
    )
    with pytest.raises(ClaudeSetupError, match="reference_verifier_not_listed"):
        claude_reference_verifier_from_settings(
            unlisted,  # type: ignore[arg-type]
            ledger=None,
            role="model_memory_confirm",
        )
    with pytest.raises(ClaudeSetupError, match="Claude profile and ledger"):
        claude_reference_verifier_from_settings(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=SimpleNamespace(
                    claude=None, verification=SimpleNamespace(attesting_providers=("claude",))
                )
            ),
            ledger=None,
            role="model_memory_confirm",
        )


def test_a_gemini_reference_verifier_needs_its_window_stage() -> None:
    # Decision 555 (1B) gave gemini a reference verifier: it books the stage ``reference_verify``,
    # which the window must list (the full provider gates: tests/unit/test_vlm_gaps_1b_config.py).
    with pytest.raises(ValidationError, match="lists reference_verify exactly when"):
        load(payload("gemini"))


def test_the_backend_binding_compiles_an_omitted_provider_key() -> None:
    raw = payload("claude")
    del raw["generation_pipeline"]["retrieval"]["reference_verification"]["provider_id"]
    assert reference_block(load(raw)).provider_id == "claude"
    del raw["vlm_role_backends"]["reference_verifier"]
    with pytest.raises(ValidationError, match="must declare every setting"):
        RuntimeSettings.model_validate(raw)


def test_the_claude_provider_needs_the_role_in_the_arm_window() -> None:
    raw = overlay_payload(claude_verifier=False)  # the 412 arm window: no reference role
    raw["generation_pipeline"]["retrieval"]["reference_verification"]["provider_id"] = "claude"
    with pytest.raises(ValidationError, match="reference_verify_primary"):
        load(raw)


def test_the_claude_provider_needs_cloud_permission() -> None:
    raw = payload("claude")
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError):
        load(raw)


def test_the_claude_provider_refuses_sdk_retries_that_the_window_would_not_count() -> None:
    # One retry is the boundary: any larger count is already refused first by the ledger's budget
    # rule, which is why a bare ValidationError (or a larger count) cannot pin this rule. Match
    # the rule's own message so loosening it to ``> 1`` fails here.
    raw = payload("claude")
    raw["claude"]["sdk_max_retries"] = 1
    with pytest.raises(ValidationError, match=r"reference_verification\.provider_id claude books"):
        load(raw)


def test_the_claude_provider_accepts_zero_sdk_retries() -> None:
    raw = payload("claude")
    assert raw["claude"]["sdk_max_retries"] == 0
    assert reference_block(load(raw)).provider_id == "claude"


def test_the_claude_provider_needs_the_claude_profile_enabled() -> None:
    raw = payload("claude")
    raw["claude"]["enabled"] = False
    with pytest.raises(ValidationError):
        load(raw)


# ----------------------------------------------------------------------------- the composition


def test_the_composition_builds_the_arm_verifier_inertly_and_refuses_a_cloud_free_job(
    project_tmp: Path,
) -> None:
    resolved, ledger = composed(project_tmp, payload("claude"))

    verifier = claude_reference_verifier_from_settings(resolved, ledger=ledger)

    assert isinstance(verifier, ClaudeReferenceVerifier)
    assert verifier.admission_refusal(allow_cloud=False, original_prompt_sha256="0" * 64) == (
        CLOUD_NOT_ALLOWED
    )


def test_the_composition_without_a_ledger_is_refused() -> None:
    with pytest.raises(ClaudeSetupError):
        claude_reference_verifier_from_settings(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=SimpleNamespace(
                    claude=None, verification=SimpleNamespace(attesting_providers=("claude",))
                )
            ),
            ledger=None,
        )


# ----------------------------------------------------------------------------- the dispatch


def stub(provider: str, mode: str = "on", attesting: tuple[str, ...] = ("local", "claude")) -> Any:
    block = SimpleNamespace(mode=mode, provider_id=provider)
    pipeline = SimpleNamespace(retrieval=SimpleNamespace(reference_verification=block))
    return SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=pipeline,
            verification=SimpleNamespace(attesting_providers=attesting),
        )
    )


def test_the_local_provider_composes_the_stage_client_and_no_admission_rule() -> None:
    verifier, rule = reference_verifier_from_settings(
        stub("local"), local_context=lambda: None, ledger=None
    )
    assert callable(verifier) and rule is None


def test_the_claude_provider_composes_the_arm_verifier_and_its_admission_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class Composed:
        def admission_refusal(self, **_: Any) -> str | None:
            return None

    composed_verifier = Composed()

    def build(resolved: Any, *, ledger: Any) -> Composed:
        seen["ledger"] = ledger
        return composed_verifier

    monkeypatch.setattr(claude_module, "claude_reference_verifier_from_settings", build)
    marker = object()

    verifier, rule = reference_verifier_from_settings(
        stub("claude"),
        local_context=lambda: None,
        ledger=marker,  # type: ignore[arg-type]
    )

    assert verifier is composed_verifier and rule == composed_verifier.admission_refusal
    assert seen["ledger"] is marker


def test_an_unknown_provider_is_refused_by_name_and_never_served_locally() -> None:
    with pytest.raises(ClaudeSetupError, match=r"reference_verification\.provider_id 'openai'"):
        reference_verifier_from_settings(
            stub("openai", attesting=("local", "claude", "openai")),
            local_context=lambda: None,
            ledger=None,
        )


def test_an_off_check_composes_nothing_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("an off check must not compose the Claude verifier")

    monkeypatch.setattr(claude_module, "claude_reference_verifier_from_settings", refuse)

    verifier, rule = reference_verifier_from_settings(
        stub("claude", mode="off"), local_context=lambda: None, ledger=None
    )

    assert callable(verifier) and rule is None
