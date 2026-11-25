"""C11 authority producer check (decision 700, PM ruling: primary producer; R-261).

``language_fields.authority`` grants authority per job only when every planner attempt of the job's
ledger is the one listed identity (``language_fields.segment_authority``, unchanged: an escalated,
mixed ledger admits nothing). A job's attempts always start with the chain's primary, so a listed
identity that is not the primary (an escalation, a fallback, a declared arm or a non-member) is
never the only producer of any job; the load refuses it with a named cause instead of accepting a
silent zero-reference profile. Profiles are the committed 8 GB profile (and the labelled Haiku 691
overlay) with test-only authority entries; no report is read and no provider is called. The
stand-ins in the matrix are labelled doubles, never live evidence.
"""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/evaluation/r3-gen-8gb.example.yaml"
HAIKU_OVERLAY = ROOT / "configs/overlays/haiku-lmf691.example.yaml"
CAUSE = "not the primary planner producer"

LOCAL = ("local", "qwen35-2b")
HAIKU = ("claude", "claude-haiku-5-5")
GEMINI = ("gemini", "gemini-text-model")


def _merge(target: dict[str, Any], extra: dict[str, Any]) -> None:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def _entry(identity: tuple[str, str]) -> dict[str, str]:
    return {
        "provider_id": identity[0],
        "model": identity[1],
        # Never read at load: the report is hashed only at composition.
        "report_path": "runs/double.json",
        "report_sha256": "0" * 64,
    }


def _profile(shape: str, listed: list[tuple[str, str]]) -> dict[str, Any]:
    """The 8 GB profile in one chain shape with ``listed`` as the authority list.

    ``escalation`` is the committed chain (local primary, then the decision-236 escalation),
    ``local`` the local planner alone, ``haiku`` the labelled 691 overlay (Haiku primary).
    """

    data: dict[str, Any] = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    if shape == "haiku":
        _merge(data, yaml.safe_load(HAIKU_OVERLAY.read_text(encoding="utf-8")))
    elif shape == "local":
        data["requirement_planner"]["chain"] = [{"member": "local_vlm", "attempts": 2}]
        data["claude"]["escalation"]["enabled"] = False
        data["claude"]["enabled"] = False
    else:
        assert shape == "escalation"
    fields = data["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    fields.update({"mixed_span_repair_max_calls": 0, "mixed_span_repair_timeout_seconds": 30.0})
    fields["mixed_span_repair_max_split_items"] = 64
    fields["authority"] = [_entry(identity) for identity in listed]
    return data


def _listed(settings: RuntimeSettings) -> list[tuple[str, str]]:
    assert settings.requirement_planner is not None
    authority = settings.requirement_planner.language_fields.authority
    return [(item.provider_id, item.model) for item in authority]


def test_an_escalation_only_listing_is_refused() -> None:
    # The committed chain is local first: a ledger holding a Claude attempt also holds the local
    # one, so the escalation identity alone is never the only producer (the silent-zero hazard).
    with pytest.raises(ValidationError, match=CAUSE) as caught:
        RuntimeSettings.model_validate(_profile("escalation", [HAIKU]))
    assert "primary: local/qwen35-2b" in str(caught.value)
    assert "claude/claude-haiku-5-5" in str(caught.value)


def test_a_primary_listing_on_a_chain_with_escalation_loads() -> None:
    # An un-escalated job is wholly the primary and admits; an escalated job admits nothing at
    # run time, which is fail-closed per job (segment_authority is unchanged).
    settings = RuntimeSettings.model_validate(_profile("escalation", [LOCAL]))
    assert settings.requirement_planner is not None
    assert settings.requirement_planner.chain_kinds == ("local_vlm", "claude_escalation")
    assert _listed(settings) == [LOCAL]


def test_a_primary_listing_alone_loads_and_a_non_member_is_refused() -> None:
    assert _listed(RuntimeSettings.model_validate(_profile("local", [LOCAL]))) == [LOCAL]
    with pytest.raises(ValidationError, match=CAUSE):
        RuntimeSettings.model_validate(_profile("local", [HAIKU]))


def test_a_haiku_primary_chain_admits_only_the_haiku_listing() -> None:
    settings = RuntimeSettings.model_validate(_profile("haiku", [HAIKU]))
    assert settings.requirement_planner is not None
    assert settings.requirement_planner.chain_kinds == ("claude",)
    with pytest.raises(ValidationError, match=CAUSE):
        RuntimeSettings.model_validate(_profile("haiku", [LOCAL]))


def test_an_empty_list_is_never_refused_by_the_producer_check() -> None:
    for shape in ("escalation", "local", "haiku"):
        RuntimeSettings.model_validate(_profile(shape, []))


def test_a_non_primary_identity_beside_the_primary_is_refused() -> None:
    # Every entry is checked, none is dropped: the escalation identity is refused beside the
    # primary one.
    with pytest.raises(ValidationError, match=CAUSE):
        RuntimeSettings.model_validate(_profile("escalation", [LOCAL, HAIKU]))


def _check(stub: Any) -> Any:
    """The real validator function on a stand-in (pydantic wraps it, so it is called unbound)."""

    return cast(Any, RuntimeSettings).validate_reference_admission(stub)


def _stub(
    kinds: tuple[str, ...],
    listed: list[tuple[str, str]],
    *,
    arm: bool = False,
    local: bool = True,
) -> Any:
    """The validator's inputs as a labelled stand-in of the settings it reads."""

    def descriptor(stage: str) -> Any:
        if not local:
            raise ValueError("planner_role_not_configured")
        return SimpleNamespace(model_id=LOCAL[1])

    fields = SimpleNamespace(
        mode="required",
        authority=[SimpleNamespace(provider_id=p, model=m) for p, m in listed],
        reviewed_second_reader=SimpleNamespace(mode="off"),
    )
    stub = SimpleNamespace(
        requirement_planner=SimpleNamespace(
            language_fields=fields,
            chain_kinds=kinds,
            gemini_fallback=SimpleNamespace(model=GEMINI[1]),
        ),
        generation_pipeline=None,
        correction=None,
        claude=SimpleNamespace(
            model_id=HAIKU[1],
            escalation=SimpleNamespace(
                primary_vlm_arm=SimpleNamespace(declared=True) if arm else None
            ),
        ),
        vlm=SimpleNamespace(descriptor=descriptor),
    )
    stub._configured_planner_identities = lambda: cast(
        Any, RuntimeSettings
    )._configured_planner_identities(stub)
    return stub


@pytest.mark.parametrize(
    ("kinds", "arm", "local", "listed", "refused"),
    [
        (("local_vlm",), False, True, [LOCAL], False),
        (("claude",), False, True, [HAIKU], False),
        (("claude", "claude_escalation"), False, True, [HAIKU], False),
        (("gemini",), False, True, [GEMINI], False),
        (("local_vlm", "claude_escalation"), False, True, [LOCAL], False),
        (("local_vlm", "claude_escalation"), False, True, [HAIKU], True),
        (("local_vlm", "claude_escalation"), False, True, [LOCAL, HAIKU], True),
        # The Haiku primary VLM arm (decision 412) is a producer, never the chain primary.
        (("local_vlm",), True, True, [LOCAL], False),
        (("local_vlm",), True, True, [HAIKU], True),
        # A primary identity that cannot be derived fails closed (nothing can match it).
        (("local_vlm",), False, False, [LOCAL], True),
        (("local_vlm", "claude_escalation"), False, True, [], False),
        (("local_vlm",), False, True, [GEMINI], True),
    ],
    ids=[
        "local_alone",
        "haiku_primary",
        "haiku_primary_and_escalation",
        "gemini_alone",
        "primary_with_escalation",
        "escalation_only",
        "both_listed",
        "arm_beside_local_primary",
        "arm_only",
        "underivable_primary",
        "empty_list",
        "non_member",
    ],
)
def test_the_rule_on_a_stand_in_of_every_producer_shape(
    kinds: tuple[str, ...],
    arm: bool,
    local: bool,
    listed: list[tuple[str, str]],
    refused: bool,
) -> None:
    stub = _stub(kinds, listed, arm=arm, local=local)
    if refused:
        with pytest.raises(ValueError, match=CAUSE):
            _check(stub)
    else:
        assert _check(stub) is stub


_IDENTITY_OF = {"local_vlm": LOCAL, "claude": HAIKU, "claude_escalation": HAIKU, "gemini": GEMINI}


@given(
    kinds=st.lists(st.sampled_from(sorted(_IDENTITY_OF)), min_size=1, max_size=4),
    listed=st.lists(st.sampled_from([LOCAL, HAIKU, GEMINI]), max_size=3, unique=True),
)
def test_property_a_list_loads_only_when_every_entry_is_the_primary(
    kinds: list[str], listed: list[tuple[str, str]]
) -> None:
    stub = _stub(tuple(kinds), listed)
    primary = _IDENTITY_OF[kinds[0]]
    if all(entry == primary for entry in listed):
        assert _check(stub) is stub
    else:
        with pytest.raises(ValueError, match=CAUSE):
            _check(stub)


def test_only_the_c11_haiku_laptop_overlay_lists_an_authority_entry() -> None:
    """The check adds no refusal to a committed profile: two labelled overlays list an entry.

    Decision 700 kept every committed profile at none; decision 706 (97bf3787) added the C11 Haiku
    laptop generation overlay with exactly one entry (its own producer, the chain's primary); the
    listing pins that entry's provider and model, not only its count.
    """

    paths = sorted(tracked_configs(ROOT, "*.yaml"))
    listing: dict[str, list[tuple[str, str]]] = {}
    for path in paths:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        fields = (data.get("requirement_planner") or {}).get("language_fields") or {}
        if fields.get("authority"):
            listing[path.relative_to(ROOT).as_posix()] = [
                (entry["provider_id"], entry["model"]) for entry in fields["authority"]
            ]
    assert listing == {
        "configs/overlays/c11-haiku-laptop-edit.example.yaml": [("claude", "claude-haiku-5-5")],
        "configs/overlays/c11-haiku-laptop-gen.example.yaml": [("claude", "claude-haiku-5-5")],
    }
