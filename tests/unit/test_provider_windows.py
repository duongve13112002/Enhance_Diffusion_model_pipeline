"""The provider-neutral edit-cloud gate and window view (decisions 526, 527, 528).

Pre-mortem attacks A01-A06, A16, A17 and findings 3, 5: which provider may open ``allow_cloud``
for an edit, which roles a window grants, what a purely local or Gemini-only profile gets, and
that a legacy (byte-pinned) window never becomes an edit verification window. The Claude cases of
the driver keep their own tests in ``test_r3_e2e_edit_driver``; labelled doubles stand in for a
profile except where a test names the real stacks.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.provider_windows import (
    EDIT_ADAPTER_ROLES,
    EDIT_ROLE_PLANNER,
    EDIT_ROLE_VERIFIER,
    PLANNER_MEMBER_PROVIDERS,
    REASON_MERGED_STEP_OFF,
    REASON_NO_WINDOW,
    REASON_POLICY_OFF,
    REASON_PROVIDER_UNSUPPORTED,
    REASON_SURFACE,
    REASON_UNREADABLE,
    REASON_VERIFIER_NOT_GRANTED,
    ClaudeWindow,
    GeminiWindow,
    edit_cloud_refusal,
    edit_windows,
    window_grants_edit,
)

PLANNER = "merged_vlm_primary"
VERIFIER = "verification_primary"


def claude_block(*, allowed: frozenset[str] = frozenset({PLANNER}), explicit: bool = False) -> Any:
    return SimpleNamespace(
        enabled=True,
        ledger=object(),
        escalation=SimpleNamespace(
            enabled=True,
            allows=lambda role: role in allowed,
            primary_vlm_arm=SimpleNamespace(
                declared=True, grants_explicitly=lambda role: explicit and role in allowed
            ),
        ),
    )


def gemini_block(*, stages: tuple[str, ...] = ("concept_select",)) -> Any:
    return SimpleNamespace(enabled=True, window=object(), stages=stages)


def profile(**over: Any) -> SimpleNamespace:
    """A labelled double of an edit profile that passes every rung."""

    base: dict[str, Any] = {
        "policy": SimpleNamespace(allow_cloud=True),
        "claude": claude_block(),
        "gemini_vlm": None,
        "merged_vlm": SimpleNamespace(mode="on"),
        "vlm_diagnostic": None,
        "generation_pipeline": None,
        "editor": SimpleNamespace(
            gemini=None,
            services={
                "local": SimpleNamespace(
                    enabled=True, protocol="project_editor_v1", backend="sdxl_inpainting"
                )
            },
            route_data_boundary=lambda _route_id: "project_operated",
        ),
        "requirement_planner": SimpleNamespace(
            gemini_fallback=SimpleNamespace(enabled=False),
            chain=(SimpleNamespace(member="local_vlm"),),
        ),
        "verification": SimpleNamespace(provider_id="local"),
    }
    return SimpleNamespace(**{**base, **over})


def with_verifier(provider_id: object, **claude: Any) -> SimpleNamespace:
    return profile(
        claude=claude_block(**claude), verification=SimpleNamespace(provider_id=provider_id)
    )


# --- the neutral view -------------------------------------------------------------------------


def test_the_adapter_table_names_claude_roles_and_the_gemini_edit_stages() -> None:
    assert EDIT_ADAPTER_ROLES["claude"] == {
        EDIT_ROLE_PLANNER: PLANNER,
        EDIT_ROLE_VERIFIER: VERIFIER,
    }
    # Decision 526: the Gemini rows are its ``gemini_vlm`` stages; the legacy planner member
    # ``gemini`` is NOT mapped to the provider (it is refused by surface, see LEGACY_...).
    assert dict(EDIT_ADAPTER_ROLES["gemini"]) == {
        EDIT_ROLE_PLANNER: "edit_planner",
        EDIT_ROLE_VERIFIER: "edit_verifier",
    }
    assert dict(PLANNER_MEMBER_PROVIDERS) == {
        "local_vlm": "local",
        "claude": "claude",
        "claude_escalation": "claude",
    }


def test_the_stored_role_literals_are_the_haiku_arm_ones() -> None:
    from image_correction.claude_settings import (
        CLAUDE_PRIMARY_VERIFY_ROLE,
        CLAUDE_PRIMARY_VLM_ROLE,
        CLAUDE_PRIMARY_VLM_TRIGGER,
    )

    assert (CLAUDE_PRIMARY_VLM_ROLE, CLAUDE_PRIMARY_VERIFY_ROLE) == (PLANNER, VERIFIER)
    assert CLAUDE_PRIMARY_VLM_TRIGGER == "primary_vlm_route"


def test_a_claude_window_grants_the_planner_and_the_verifier_only_when_listed_and_explicit() -> (
    None
):
    planner_only = ClaudeWindow(claude_block())
    assert planner_only.grants_edit(EDIT_ROLE_PLANNER) is True
    assert planner_only.grants_edit(EDIT_ROLE_VERIFIER) is False
    legacy_fill = ClaudeWindow(claude_block(allowed=frozenset({PLANNER, VERIFIER}), explicit=False))
    assert legacy_fill.grants_edit(EDIT_ROLE_PLANNER) is True
    assert legacy_fill.grants_edit(EDIT_ROLE_VERIFIER) is False
    explicit = ClaudeWindow(claude_block(allowed=frozenset({PLANNER, VERIFIER}), explicit=True))
    assert explicit.grants_edit(EDIT_ROLE_VERIFIER) is True
    assert explicit.grants_edit("anything_else") is False


@pytest.mark.parametrize("stages", [("concept_select",), ("concept_select", "concept_select"), ()])
def test_a_route_a_only_gemini_window_grants_no_edit_role(stages: tuple[str, ...]) -> None:
    window = GeminiWindow(gemini_block(stages=stages))
    assert (window.grants_edit(EDIT_ROLE_PLANNER), window.grants_edit(EDIT_ROLE_VERIFIER)) == (
        False,
        False,
    )
    # A window that lists the Claude role names is not a Gemini edit grant either.
    odd = GeminiWindow(gemini_block(stages=(PLANNER, VERIFIER)))
    assert (
        odd.grants_edit(EDIT_ROLE_PLANNER) is False and odd.grants_edit(EDIT_ROLE_VERIFIER) is False
    )


def test_a_gemini_window_grants_exactly_the_edit_stages_it_lists() -> None:
    planner = GeminiWindow(gemini_block(stages=("edit_planner",)))
    verifier = GeminiWindow(gemini_block(stages=("edit_verifier",)))
    both = GeminiWindow(gemini_block(stages=("edit_planner", "edit_verifier")))
    assert (planner.grants_edit(EDIT_ROLE_PLANNER), planner.grants_edit(EDIT_ROLE_VERIFIER)) == (
        True,
        False,
    )
    assert (verifier.grants_edit(EDIT_ROLE_PLANNER), verifier.grants_edit(EDIT_ROLE_VERIFIER)) == (
        False,
        True,
    )
    assert (both.grants_edit(EDIT_ROLE_PLANNER), both.grants_edit(EDIT_ROLE_VERIFIER)) == (
        True,
        True,
    )


def test_windows_are_listed_per_declared_provider_block() -> None:
    both = profile(gemini_vlm=gemini_block())
    assert [window.provider_id for window in edit_windows(both)] == ["claude", "gemini"]
    assert edit_windows(profile(claude=None)) == ()


def test_window_grants_edit_needs_an_exact_current_provider_id() -> None:
    settings = with_verifier("claude", allowed=frozenset({PLANNER, VERIFIER}), explicit=True)
    assert window_grants_edit(settings, "claude", EDIT_ROLE_VERIFIER) is True
    for spelling in ("Claude", "claude ", "CLAUDE", "claude-api", "", None, 7):
        assert window_grants_edit(settings, spelling, EDIT_ROLE_VERIFIER) is False

    class Spelled(str):
        pass

    assert window_grants_edit(settings, Spelled("claude"), EDIT_ROLE_VERIFIER) is False


# --- the gate ---------------------------------------------------------------------------------


def test_the_planner_window_alone_permits_an_edit_and_every_reason_is_a_closed_code() -> None:
    assert edit_cloud_refusal(profile()) is None
    reasons = {
        REASON_POLICY_OFF,
        REASON_MERGED_STEP_OFF,
        REASON_NO_WINDOW,
        REASON_PROVIDER_UNSUPPORTED,
        REASON_VERIFIER_NOT_GRANTED,
        REASON_SURFACE,
        REASON_UNREADABLE,
    }
    assert all(code.isidentifier() for code in reasons) and len(reasons) == 7


def test_a_purely_local_profile_with_allow_cloud_is_refused_not_vacuously_permitted() -> None:
    # Finding 5 / A05: no hosted surface at all must never read as "every surface is ledgered".
    local = profile(claude=None)
    assert edit_cloud_refusal(local) == REASON_NO_WINDOW
    declared_off = profile(claude=SimpleNamespace(enabled=False, ledger=object(), escalation=None))
    assert edit_cloud_refusal(declared_off) in {REASON_NO_WINDOW, REASON_UNREADABLE}
    undeclared = profile()
    undeclared.claude.escalation.primary_vlm_arm.declared = False
    assert edit_cloud_refusal(undeclared) == REASON_NO_WINDOW


def test_the_deployment_policy_and_the_merged_step_come_first() -> None:
    off = profile(policy=SimpleNamespace(allow_cloud=False))
    assert edit_cloud_refusal(off) == REASON_POLICY_OFF
    assert edit_cloud_refusal(profile(policy=SimpleNamespace(allow_cloud="true"))) == (
        REASON_POLICY_OFF
    )
    assert edit_cloud_refusal(profile(merged_vlm=SimpleNamespace(mode="off"))) == (
        REASON_MERGED_STEP_OFF
    )


def test_a_route_a_only_gemini_profile_is_refused_as_no_window() -> None:
    # Decision 526: a Gemini window that lists only the route-A stage grants no edit role, so
    # it opens nothing (the same stable code as any profile without a granting window).
    gemini_only = profile(claude=None, gemini_vlm=gemini_block())
    assert edit_cloud_refusal(gemini_only) == REASON_NO_WINDOW


@pytest.mark.parametrize(
    ("path", "value"),
    [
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
    ],
)
def test_every_gemini_surface_beside_a_claude_window_is_unsupported(path: str, value: Any) -> None:
    settings = profile(gemini_vlm=gemini_block())
    target: Any = settings
    *parents, leaf = path.split(".")
    for name in parents:
        target = target[name] if isinstance(target, dict) else getattr(target, name)
    if isinstance(target, dict):
        target[leaf] = value
    else:
        setattr(target, leaf, value)
    assert edit_cloud_refusal(settings) == REASON_PROVIDER_UNSUPPORTED


def test_a_declared_gemini_window_does_not_borrow_the_claude_window_or_the_other_way() -> None:
    # A02: a profile with a Claude planner window and a declared Gemini block permits only what
    # Claude's window grants; a chain member of the other provider is refused.
    settings = profile(gemini_vlm=gemini_block())
    assert edit_cloud_refusal(settings) is None
    claude_member = profile(
        claude=None,
        gemini_vlm=gemini_block(),
        requirement_planner=SimpleNamespace(
            gemini_fallback=SimpleNamespace(enabled=False),
            chain=(SimpleNamespace(member="claude"),),
        ),
    )
    assert edit_cloud_refusal(claude_member) == REASON_NO_WINDOW
    no_claude_window = profile(claude=claude_block(allowed=frozenset()))
    assert edit_cloud_refusal(no_claude_window) == REASON_NO_WINDOW


def test_an_unknown_planner_member_or_third_party_route_is_a_surface_refusal() -> None:
    other = profile(
        requirement_planner=SimpleNamespace(
            gemini_fallback=SimpleNamespace(enabled=False),
            chain=(SimpleNamespace(member="openai"),),
        )
    )
    assert edit_cloud_refusal(other) == REASON_SURFACE
    third = profile()
    third.editor.route_data_boundary = lambda _id: "third_party"
    assert edit_cloud_refusal(third) == REASON_SURFACE
    generation = profile(generation_pipeline=SimpleNamespace(enabled=True))
    assert edit_cloud_refusal(generation) == REASON_SURFACE


def test_an_unreadable_profile_is_refused_never_raised() -> None:
    assert edit_cloud_refusal(SimpleNamespace()) == REASON_UNREADABLE
    broken = profile()
    del broken.verification
    assert edit_cloud_refusal(broken) == REASON_UNREADABLE


# --- the verifier ----------------------------------------------------------------------------


def test_a_claude_verifier_needs_the_window_to_grant_it_in_the_profiles_own_list() -> None:
    both = frozenset({PLANNER, VERIFIER})
    # A01: the window lists the planner only.
    assert edit_cloud_refusal(with_verifier("claude")) == REASON_VERIFIER_NOT_GRANTED
    # Counterexample 2: a legacy fill lists the role, but the profile did not write it.
    assert edit_cloud_refusal(with_verifier("claude", allowed=both, explicit=False)) == (
        REASON_VERIFIER_NOT_GRANTED
    )
    assert edit_cloud_refusal(with_verifier("claude", allowed=both, explicit=True)) is None


@pytest.mark.parametrize("spelling", ["Claude", "claude ", "CLAUDE", "claude-api", "", None, 3])
def test_a_misspelt_or_retired_verifier_provider_is_refused(spelling: object) -> None:
    both = frozenset({PLANNER, VERIFIER})
    assert edit_cloud_refusal(with_verifier(spelling, allowed=both, explicit=True)) in {
        REASON_PROVIDER_UNSUPPORTED,
        REASON_UNREADABLE,
    }


def test_a_str_subclass_verifier_provider_is_refused() -> None:
    class Spelled(str):
        pass

    both = frozenset({PLANNER, VERIFIER})
    assert (
        edit_cloud_refusal(with_verifier(Spelled("claude"), allowed=both, explicit=True))
        == REASON_PROVIDER_UNSUPPORTED
    )


def test_a_gemini_verifier_needs_its_own_window_to_list_the_edit_verifier_stage() -> None:
    settings = with_verifier("gemini", allowed=frozenset({PLANNER}))
    # The Claude planner window grants the planner; the Gemini verifier has no window yet.
    assert edit_cloud_refusal(settings) == REASON_VERIFIER_NOT_GRANTED
    # The Claude role name is not a Gemini stage.
    settings.gemini_vlm = gemini_block(stages=("concept_select", VERIFIER))
    assert edit_cloud_refusal(settings) == REASON_VERIFIER_NOT_GRANTED
    settings.gemini_vlm = gemini_block(stages=("edit_planner",))
    assert edit_cloud_refusal(settings) == REASON_VERIFIER_NOT_GRANTED
    settings.gemini_vlm = gemini_block(stages=("concept_select", "edit_verifier"))
    assert edit_cloud_refusal(settings) is None


@given(st.text(max_size=12))
def test_property_only_the_exact_local_or_granted_claude_id_passes(spelling: str) -> None:
    both = frozenset({PLANNER, VERIFIER})
    refusal = edit_cloud_refusal(with_verifier(spelling, allowed=both, explicit=True))
    assert (refusal is None) is (spelling in {"local", "claude"})


# --- the real stacks -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["412", "429", "439", "451"])
def test_no_committed_legacy_overlay_grants_the_edit_verifier(name: str) -> None:
    # Counterexample 2, each committed legacy window: the loader fills verification_primary into
    # the grant list, and the gate still refuses it as an edit verification role.
    from tests.unit.test_call_limit_null import STACKS

    settings = STACKS[name]()
    arm = settings.claude.escalation.primary_vlm_arm
    assert arm.legacy_window is True and arm.grants("verification_primary") is True
    assert arm.grants_explicitly("verification_primary") is False
    assert window_grants_edit(settings, "claude", EDIT_ROLE_VERIFIER) is False
    assert window_grants_edit(settings, "claude", EDIT_ROLE_PLANNER) is True
