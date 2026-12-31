"""T-LANG-MODEL-FIRST B5c: a cloud reader runs on its own ``reader`` role or stage (decision 589).

Every key added for it has an override that reaches the settings and a refusal test: the Claude
role switch and its window (``claude.roles.reader``, ``claude.ledger.role_limits.reader``), the
Gemini ``reader`` stage and its stage limit. The committed profiles keep the reader off so nothing
starts spending; these tests switch it on in a copy. Labelled doubles only, no network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_gemini_edit_profiles import edit_raw

ROOT = Path(__file__).resolve().parents[2]
CLAUDE_READER_GRANT_REFUSAL = (
    r"claude\.roles\.reader\.enabled exactly when a configured reader "
    r"or store_description names claude"
)


def dev() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def judge(payload: dict[str, Any], provider: str, *, image_calls: int = 1) -> dict[str, Any]:
    """Both language readers on, answering from ``provider`` (the audit provider stays local)."""

    fields = payload["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    # Test-only C11 e3 keys: no split call, reader cap 2.
    fields.update({"mixed_span_repair_max_calls": 0, "mixed_span_repair_timeout_seconds": 30.0})
    fields["mixed_span_repair_max_split_items"] = 64
    fields["reviewed_second_reader"].update(
        {"mode": "judge", "provider_id": provider, "max_calls_per_job": 2}
    )
    fields["image_reader"].update(
        {"mode": "judge", "provider_id": provider, "max_calls": image_calls}
    )
    return bind_used_roles(payload)


def claude_reader(limit: int = 6) -> dict[str, Any]:
    payload = judge(dev(), "claude")
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["reader"]["enabled"] = True
    payload["claude"]["ledger"]["role_limits"]["reader"] = limit
    return bind_used_roles(payload)


def gemini_reader(limit: int | None = 6) -> dict[str, Any]:
    raw = judge(edit_raw(), "gemini")
    block = raw["gemini_vlm"]
    block["stages"] = [*block["stages"], "reader"]
    block["stage_limits"]["reader"] = limit
    block["max_calls_per_job"] = 12
    return bind_used_roles(raw)


def refused(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(payload)


def test_count_verdict_route_profile_override() -> None:
    payload = claude_reader()
    planner = payload["requirement_planner"]
    assert planner["count_verdict"]["route"] == "none"
    wire_overlay = yaml.safe_load(
        (ROOT / "configs/overlays/planner-wire-v16.example.yaml").read_text(encoding="utf-8")
    )
    planner.update(wire_overlay["requirement_planner"])
    parsed = RuntimeSettings.model_validate(payload).requirement_planner
    assert parsed is not None and parsed.wire_revision == "v16"
    assert parsed.count_verdict.route == "reader"


@pytest.mark.parametrize("failure", ["missing", "invalid", "v15", "disabled"])
def test_count_verdict_route_load_refusals(failure: str) -> None:
    payload = dev() if failure == "disabled" else claude_reader()
    planner = payload["requirement_planner"]
    planner["wire_revision"] = "v15" if failure == "v15" else "v16"
    if failure == "missing":
        del planner["count_verdict"]
        refused(payload, "declare every setting explicitly")
    elif failure == "invalid":
        planner["count_verdict"] = {"route": "fallback"}
        refused(payload, "count_verdict.route")
    else:
        planner["count_verdict"] = {"route": "reader"}
        refused(payload, "planner_count_reader_unavailable")


def test_a_claude_reader_loads_with_a_local_audit_and_its_own_window() -> None:
    parsed = RuntimeSettings.model_validate(claude_reader(limit=9))

    assert parsed.requirement_planner is not None
    assert parsed.requirement_planner.audit_provider_id == "local"
    assert parsed.claude is not None
    assert parsed.claude.roles.reader.enabled is True
    assert parsed.claude.roles.audit.enabled is False
    assert parsed.claude.ledger.role_limits.reader == 9


def test_the_committed_profiles_keep_the_reader_off() -> None:
    parsed = load_runtime_settings("configs/dev.yaml", ROOT).settings

    assert parsed.claude is not None
    assert parsed.claude.roles.reader.enabled is False
    assert parsed.claude.ledger.role_limits.reader == 0


def test_a_claude_reader_without_its_role_is_refused() -> None:
    payload = claude_reader()
    payload["claude"]["roles"]["reader"]["enabled"] = False
    payload["claude"]["ledger"]["role_limits"]["reader"] = 0
    # An enabled Claude block with no role is refused by the block itself ...
    refused(payload, "enabled Claude requires an explicit role")
    # ... and a disabled block leaves the reader with no provider to answer from.
    payload["claude"]["enabled"] = False
    refused(payload, CLAUDE_READER_GRANT_REFUSAL)


def test_the_reader_role_without_a_claude_reader_is_refused() -> None:
    payload = dev()
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["reader"]["enabled"] = True
    payload["claude"]["ledger"]["role_limits"]["reader"] = 6
    refused(payload, CLAUDE_READER_GRANT_REFUSAL)


def test_the_reader_role_and_its_window_are_on_together_or_off_together() -> None:
    payload = claude_reader()
    payload["claude"]["ledger"]["role_limits"]["reader"] = 0
    refused(payload, "claude.roles.reader.enabled exactly when")


def test_a_claude_reader_needs_the_cloud_policy() -> None:
    payload = claude_reader()
    payload["policy"]["allow_cloud"] = False
    refused(payload, "requires policy.allow_cloud")


@pytest.mark.parametrize(("image_calls", "rereads"), [(1, 0), (3, 0), (1, 1), (3, 2)])
def test_the_claude_reader_window_must_hold_one_request(image_calls: int, rereads: int) -> None:
    # The reviewed fork asks once and the image reader up to ``max_calls`` plus its re-reads
    # (decision 936), each with the SDK's retries counted (``attempts_per_call``): the exact
    # need loads, one less is refused.
    payload = judge(claude_reader(), "claude", image_calls=image_calls)
    payload["requirement_planner"]["language_fields"]["image_reader"]["max_unbound_rereads"] = (
        rereads
    )
    need = (1 + image_calls + rereads) * (1 + payload["claude"]["sdk_max_retries"])

    payload["claude"]["ledger"]["role_limits"]["reader"] = need
    assert RuntimeSettings.model_validate(payload).claude is not None
    payload["claude"]["ledger"]["role_limits"]["reader"] = need - 1
    refused(payload, "cannot hold one request")


def test_an_unlimited_claude_reader_window_is_accepted() -> None:
    payload = claude_reader()
    payload["claude"]["ledger"]["max_successful_calls"] = None
    payload["claude"]["ledger"]["role_limits"]["reader"] = None
    parsed = RuntimeSettings.model_validate(payload)

    assert parsed.claude is not None
    assert parsed.claude.ledger.role_limits.reader is None


def test_a_gemini_reader_lists_the_stage_and_loads() -> None:
    parsed = RuntimeSettings.model_validate(gemini_reader(limit=8))

    assert parsed.gemini_vlm is not None
    assert "reader" in parsed.gemini_vlm.stages
    assert parsed.gemini_vlm.stage_limit("reader") == 8
    assert parsed.requirement_planner is not None
    assert parsed.requirement_planner.audit_provider_id == "local"


def test_a_gemini_reader_without_the_stage_is_refused() -> None:
    raw = gemini_reader()
    raw["gemini_vlm"]["stages"].remove("reader")
    del raw["gemini_vlm"]["stage_limits"]["reader"]
    refused(raw, "reader")


def test_the_gemini_reader_stage_without_a_gemini_reader_is_refused() -> None:
    raw = judge(edit_raw(), "local")
    raw["gemini_vlm"]["stages"] = [*raw["gemini_vlm"]["stages"], "reader"]
    raw["gemini_vlm"]["stage_limits"]["reader"] = 6
    refused(raw, "reader")


def test_a_gemini_reader_stage_limit_must_hold_one_request() -> None:
    raw = gemini_reader(limit=1)
    judge(raw, "gemini", image_calls=3)
    refused(raw, "reader")


def test_a_gemini_reader_needs_the_cloud_policy() -> None:
    raw = gemini_reader()
    raw["policy"]["allow_cloud"] = False
    refused(raw, "allow_cloud|reader")


def test_the_reader_factories_refuse_a_profile_that_does_not_grant_the_reader() -> None:
    from types import SimpleNamespace

    from image_correction.audit_provider_clients import gemini_reader_context_factory
    from image_correction.claude_audit import claude_audit_context_factory

    # A Gemini block that lists the audit stage but not the reader stage grants no reader.
    audit_only = SimpleNamespace(
        settings=SimpleNamespace(
            gemini_vlm=SimpleNamespace(enabled=True, stages=("audit",)), claude=None
        )
    )
    with pytest.raises(ValueError, match="Gemini reader stage"):
        gemini_reader_context_factory(audit_only)
    # A Claude block that grants the audit role but not the reader role grants no reader.
    claude_audit_only = SimpleNamespace(
        settings=SimpleNamespace(
            gemini_vlm=None,
            claude=SimpleNamespace(
                enabled=True, roles=SimpleNamespace(allows=lambda role: role == "audit")
            ),
        )
    )
    with pytest.raises(ValueError, match="Claude reader role"):
        claude_audit_context_factory(  # type: ignore[arg-type]
            claude_audit_only, ledger=None, client_factory=None, secret_loader=None, role="reader"
        )


def test_the_identity_payload_omits_the_reader_rows_while_the_role_is_off() -> None:
    off = runtime_settings_identity_payload(RuntimeSettings.model_validate(dev()))
    on = runtime_settings_identity_payload(RuntimeSettings.model_validate(claude_reader()))

    assert "reader" not in off["claude"]["roles"]
    assert "reader" not in off["claude"]["ledger"]["role_limits"]
    assert "reader" not in off["claude"]["role_inference"]
    assert "role_response_format_modes" not in off["claude"]
    assert on["claude"]["roles"]["reader"] == {"enabled": True}
    assert on["claude"]["ledger"]["role_limits"]["reader"] == 6
    assert "reader" in on["claude"]["role_inference"]
    assert on["claude"]["role_response_format_modes"] == {"reader": "json_schema"}

    # Non-reader overrides remain part of the identity while reader is off.
    planner_override = dev()
    planner_override["claude"]["role_response_format_modes"] = {
        "planner": "prompt_only",
        "reader": "json_schema",
    }
    off_with_planner = runtime_settings_identity_payload(
        RuntimeSettings.model_validate(planner_override)
    )
    assert off_with_planner["claude"]["role_response_format_modes"] == {"planner": "prompt_only"}


def test_every_shipped_base_profile_declares_the_reader_rows_off() -> None:
    names = (
        "configs/claude-vlm.example.yaml",
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    )
    for name in names:
        block = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["claude"]
        assert block["roles"]["reader"] == {"enabled": False}, name
        assert block["ledger"]["role_limits"]["reader"] == 0, name
        assert block["role_response_format_modes"] == {"reader": "json_schema"}, name
        assert set(block["role_inference"]["reader"]) == {
            "thinking_mode",
            "thinking_budget_tokens",
            "thinking_display",
            "effort",
        }, name
