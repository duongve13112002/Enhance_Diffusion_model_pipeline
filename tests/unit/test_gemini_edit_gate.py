"""The provider-neutral edit gate with a Gemini edit window (decisions 526, 527, 528).

Pre-mortem rows P0-1 (a legacy, unmetered Gemini surface must not be opened by a granting
``gemini_vlm`` window: the provider id ``gemini`` names two surfaces), A02/A03 (window mixing and
provider spelling) and the Hypothesis properties of decision 130 over the provider / role / stage
allowlist. Labelled profile doubles (``test_provider_windows``) stand in for a profile.

Fail-closed invariant under test: a role is granted only to an exact current provider id whose own
declared, enabled, ledgered window lists exactly the stage its adapter row names; every other
hosted surface is refused by surface whatever a window grants; any unreadable or unknown value is
a refusal.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.gemini_vlm_settings import GEMINI_VLM_STAGES
from image_correction.provider_windows import (
    EDIT_ADAPTER_ROLES,
    EDIT_ROLE_PLANNER,
    EDIT_ROLE_VERIFIER,
    LEGACY_UNMETERED_PLANNER_MEMBERS,
    REASON_NO_WINDOW,
    REASON_PROVIDER_UNSUPPORTED,
    REASON_VERIFIER_NOT_GRANTED,
    GeminiWindow,
    edit_cloud_refusal,
    window_grants_edit,
)
from tests.unit.test_provider_windows import (
    PLANNER,
    VERIFIER,
    claude_block,
    gemini_block,
    profile,
)

EDIT_STAGES = ("edit_planner", "edit_verifier")
ROLES = (EDIT_ROLE_PLANNER, EDIT_ROLE_VERIFIER)


def gemini_edit_profile(**over: Any) -> SimpleNamespace:
    """A Gemini-only edit profile: both edit stages listed, the Gemini verifier selected."""

    base: dict[str, Any] = {
        "claude": None,
        "gemini_vlm": gemini_block(stages=EDIT_STAGES),
        "verification": SimpleNamespace(provider_id="gemini"),
    }
    return profile(**{**base, **over})


def test_a_gemini_only_edit_profile_with_both_stages_is_permitted() -> None:
    assert edit_cloud_refusal(gemini_edit_profile()) is None
    # A local verifier beside a Gemini planner window needs only the planner stage.
    local_verifier = gemini_edit_profile(
        gemini_vlm=gemini_block(stages=("edit_planner",)),
        verification=SimpleNamespace(provider_id="local"),
    )
    assert edit_cloud_refusal(local_verifier) is None


def test_the_gemini_verifier_needs_its_own_stage_and_the_planner_stage_opens_the_gate() -> None:
    planner_only = gemini_edit_profile(gemini_vlm=gemini_block(stages=("edit_planner",)))
    assert edit_cloud_refusal(planner_only) == REASON_VERIFIER_NOT_GRANTED
    verifier_only = gemini_edit_profile(gemini_vlm=gemini_block(stages=("edit_verifier",)))
    # No window grants the planner: the gate stays shut even though the verifier is granted.
    assert edit_cloud_refusal(verifier_only) == REASON_NO_WINDOW
    route_a = gemini_edit_profile(gemini_vlm=gemini_block(stages=("concept_select",)))
    assert edit_cloud_refusal(route_a) == REASON_NO_WINDOW


# --- the legacy Gemini surfaces stay refused by surface (P0-1) ---

LEGACY_SURFACES = [
    ("editor.gemini", SimpleNamespace(enabled=True)),
    ("vlm_diagnostic", SimpleNamespace(enabled=True)),
    ("requirement_planner.gemini_fallback", SimpleNamespace(enabled=True)),
    (
        "requirement_planner.chain",
        (SimpleNamespace(member="local_vlm"), SimpleNamespace(member="gemini")),
    ),
    (
        "editor.services.local",
        SimpleNamespace(enabled=True, protocol="gemini_interactions", backend="x"),
    ),
    (
        "editor.services.local",
        SimpleNamespace(enabled=True, protocol="project_editor_v1", backend="gemini"),
    ),
]


@pytest.mark.parametrize(("path", "value"), LEGACY_SURFACES)
def test_a_granting_gemini_window_never_opens_a_legacy_gemini_surface(
    path: str, value: Any
) -> None:
    settings = gemini_edit_profile()
    assert edit_cloud_refusal(settings) is None
    target: Any = settings
    *parents, leaf = path.split(".")
    for name in parents:
        target = target[name] if isinstance(target, dict) else getattr(target, name)
    if isinstance(target, dict):
        target[leaf] = value
    else:
        setattr(target, leaf, value)
    assert edit_cloud_refusal(settings) == REASON_PROVIDER_UNSUPPORTED


def test_the_legacy_planner_member_is_named_and_is_not_a_window_provider() -> None:
    assert frozenset({"gemini"}) == LEGACY_UNMETERED_PLANNER_MEMBERS
    # The same refusal beside a Claude window: the legacy member is never the window's provider.
    beside_claude = profile(
        requirement_planner=SimpleNamespace(
            gemini_fallback=SimpleNamespace(enabled=False),
            chain=(SimpleNamespace(member="gemini"),),
        ),
        gemini_vlm=gemini_block(stages=EDIT_STAGES),
    )
    assert edit_cloud_refusal(beside_claude) == REASON_PROVIDER_UNSUPPORTED


# --- window mixing ---


def test_each_role_is_granted_by_its_own_providers_window_only() -> None:
    explicit_claude = claude_block(allowed=frozenset({PLANNER, VERIFIER}), explicit=True)
    # Claude plans, Gemini verifies: each window grants its own role.
    mixed = profile(
        claude=explicit_claude,
        gemini_vlm=gemini_block(stages=("edit_verifier",)),
        verification=SimpleNamespace(provider_id="gemini"),
    )
    assert edit_cloud_refusal(mixed) is None
    assert window_grants_edit(mixed, "gemini", EDIT_ROLE_PLANNER) is False
    assert window_grants_edit(mixed, "claude", EDIT_ROLE_PLANNER) is True
    # Gemini plans, Claude verifies, with the Claude verifier grant explicit.
    other_way = profile(
        claude=explicit_claude,
        gemini_vlm=gemini_block(stages=("edit_planner",)),
        verification=SimpleNamespace(provider_id="claude"),
    )
    assert edit_cloud_refusal(other_way) is None
    # A Claude window without the verifier grant does not lend its planner role to the verifier.
    ungranted = profile(
        claude=claude_block(),
        gemini_vlm=gemini_block(stages=("edit_planner",)),
        verification=SimpleNamespace(provider_id="claude"),
    )
    assert edit_cloud_refusal(ungranted) == REASON_VERIFIER_NOT_GRANTED


def test_a_disabled_or_windowless_gemini_block_grants_nothing() -> None:
    off = SimpleNamespace(enabled=False, window=object(), stages=EDIT_STAGES)
    no_window = SimpleNamespace(enabled=True, window=None, stages=EDIT_STAGES)
    for block in (off, no_window):
        settings = gemini_edit_profile(gemini_vlm=block)
        assert window_grants_edit(settings, "gemini", EDIT_ROLE_PLANNER) is False
        assert window_grants_edit(settings, "gemini", EDIT_ROLE_VERIFIER) is False
        assert edit_cloud_refusal(settings) == REASON_NO_WINDOW


@pytest.mark.parametrize(
    "spelling",
    ["Gemini", "GEMINI", " gemini", "gemini ", "gemini\x00", "gemini_vlm", "gemini-api", ""],
)
def test_a_misspelled_gemini_verifier_is_unsupported_even_with_a_granting_window(
    spelling: str,
) -> None:
    settings = gemini_edit_profile(verification=SimpleNamespace(provider_id=spelling))
    assert edit_cloud_refusal(settings) == REASON_PROVIDER_UNSUPPORTED
    assert window_grants_edit(settings, spelling, EDIT_ROLE_PLANNER) is False


class _Spelled(str):
    __slots__ = ()


def test_a_str_subclass_is_never_a_provider_id() -> None:
    settings = gemini_edit_profile(verification=SimpleNamespace(provider_id=_Spelled("gemini")))
    assert edit_cloud_refusal(settings) == REASON_PROVIDER_UNSUPPORTED
    assert window_grants_edit(settings, _Spelled("gemini"), EDIT_ROLE_PLANNER) is False


# --- properties over the provider / role / stage allowlist (decision 130) ---

STAGE_ATOMS = st.sampled_from([*GEMINI_VLM_STAGES, "edit_verify", "Edit_Planner", "", "x"])


@given(
    stages=st.lists(STAGE_ATOMS, max_size=6),
    role=st.sampled_from([*ROLES, "other", "", "planner "]),
)
def test_property_a_gemini_window_grants_a_role_only_for_its_exact_listed_stage(
    stages: list[str], role: str
) -> None:
    window = GeminiWindow(gemini_block(stages=tuple(stages)))
    stored = EDIT_ADAPTER_ROLES["gemini"].get(role)
    expected = stored is not None and stored in stages
    assert window.grants_edit(role) is expected


@given(
    provider=st.one_of(
        st.text(max_size=12),
        st.sampled_from(["gemini", "claude", "local", "gemini_vlm", "Gemini"]),
        st.none(),
        st.integers(),
    ),
    stages=st.lists(st.sampled_from(GEMINI_VLM_STAGES), max_size=3),
    role=st.sampled_from(ROLES),
)
def test_property_only_an_exact_provider_id_with_its_own_granting_window_is_granted(
    provider: object, stages: list[str], role: str
) -> None:
    settings = profile(
        claude=claude_block(allowed=frozenset({PLANNER, VERIFIER}), explicit=True),
        gemini_vlm=gemini_block(stages=tuple(stages)),
    )
    granted = window_grants_edit(settings, provider, role)
    if granted:
        assert type(provider) is str and provider in {"claude", "gemini"}
        if provider == "gemini":
            assert EDIT_ADAPTER_ROLES["gemini"][role] in stages


@given(verifier=st.one_of(st.text(max_size=12), st.sampled_from(["gemini", "claude", "local"])))
def test_property_an_unknown_verifier_text_never_opens_the_gate(verifier: str) -> None:
    settings = gemini_edit_profile(verification=SimpleNamespace(provider_id=verifier))
    refusal = edit_cloud_refusal(settings)
    if verifier in {"gemini", "local"}:
        assert refusal is None
    else:
        assert refusal is not None
