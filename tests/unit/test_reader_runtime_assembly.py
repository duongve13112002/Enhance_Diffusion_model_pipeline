"""T-LANG-MODEL-FIRST B3: the runtime builds each reader from the profile, never from the planner.

The profile is ``configs/dev.yaml`` with the language fields on; only the profile values change
between cases. Labelled doubles stand for the clients; no key is read, nothing is sent.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.requirement_runtime import (
    RequirementAuditRuntime,
    requirement_audit_runtime_from_settings,
)
from tests.support.partial_off import without_partial_results
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, FakeClient, FakeFactory, paths
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context


def runtime_for(
    tmp_path: Path,
    *,
    second: dict[str, Any] | None = None,
    image: dict[str, Any] | None = None,
    claude_audit: bool = False,
    grant_reader: bool = True,
) -> tuple[RequirementAuditRuntime, DummySecretLoader, FakeFactory]:
    paths(tmp_path)
    shutil.copytree(ROOT / "prompts", tmp_path / "prompts")
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = True
    raw["correction"] = None
    without_partial_results(raw)
    if claude_audit:
        raw["claude"]["enabled"] = True
        raw["claude"]["roles"]["audit"]["enabled"] = True
        raw["requirement_planner"]["audit_provider_id"] = "claude"
    if grant_reader and "claude" in (
        (second or {}).get("provider_id"),
        (image or {}).get("provider_id"),
    ):
        # Decision 589: a Claude reader has its own role and window, whatever the audit provider is.
        raw["claude"]["enabled"] = True
        raw["claude"]["roles"]["reader"]["enabled"] = True
        raw["claude"]["ledger"]["role_limits"]["reader"] = 6
    fields = raw["requirement_planner"]["language_fields"]
    fields["mode"] = "required"
    # Test-only C11 e3 keys: no split call, reader cap 2.
    fields.update({"mixed_span_repair_max_calls": 0, "mixed_span_repair_timeout_seconds": 30.0})
    fields["mixed_span_repair_max_split_items"] = 64
    fields["reviewed_second_reader"].update(
        {"mode": "judge", "max_calls_per_job": 2, **(second or {})}
    )
    fields["image_reader"].update({"mode": "judge", **(image or {})})
    loader = DummySecretLoader()
    factory = FakeFactory(FakeClient())
    runtime = requirement_audit_runtime_from_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(raw)), tmp_path),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        claude_client_factory=factory,
        secret_loader=loader,
    )
    return runtime, loader, factory


def test_a_local_reader_may_be_the_planners_own_model_and_the_evidence_says_so(
    tmp_path: Path,
) -> None:
    runtime, loader, factory = runtime_for(tmp_path)
    try:
        assert callable(runtime.second_reader) and callable(runtime.image_reader)
        for record in (runtime.second_reader_identity, runtime.image_reader_identity):
            assert record is not None
            assert (record["provider_id"], record["relation"], record["same_model"]) == (
                "local",
                "same_model",
                True,
            )
            assert record["require_different_model"] is False
        assert loader.calls == 0 and not factory.calls
    finally:
        runtime.close()


@pytest.mark.parametrize("name", ["second", "image"])
def test_require_different_model_refuses_a_reader_that_is_the_planner(
    tmp_path: Path, name: str
) -> None:
    changes = {"require_different_model": True}
    key = "reviewed_second_reader" if name == "second" else "image_reader"
    with pytest.raises(ValueError, match=rf"language_fields\.{key}\.require_different_model"):
        runtime_for(tmp_path, **({"second": changes} if name == "second" else {"image": changes}))


def test_a_claude_reader_without_its_role_is_refused_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"claude\.roles\.reader\.enabled exactly when"):
        runtime_for(tmp_path, second={"provider_id": "claude"}, grant_reader=False)


def test_a_gemini_reader_without_its_stage_is_refused_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"gemini_vlm\.stages lists reader exactly when"):
        runtime_for(tmp_path, image={"provider_id": "gemini"})


def test_a_local_reader_stays_local_when_the_audit_provider_is_claude(tmp_path: Path) -> None:
    runtime, _, _ = runtime_for(tmp_path, claude_audit=True)
    try:
        for record in (runtime.second_reader_identity, runtime.image_reader_identity):
            assert record is not None
            assert (record["provider_id"], record["relation"]) == ("local", "same_model")
    finally:
        runtime.close()


@pytest.mark.parametrize("role", ["audit", "planner"])
@pytest.mark.parametrize("claude_audit", [False, True])
def test_a_claude_reader_runs_on_its_own_role_whatever_the_stage_role_and_the_audit_provider_are(
    tmp_path: Path, role: str, claude_audit: bool
) -> None:
    # Decision 589: the cloud reader books the Claude ``reader`` role; ``role`` names nothing it
    # uses and the audit provider (local or Claude) does not matter.
    runtime, loader, factory = runtime_for(
        tmp_path,
        second={"provider_id": "claude", "require_different_model": True, "role": role},
        image={"provider_id": "claude", "require_different_model": True, "role": role},
        claude_audit=claude_audit,
    )
    try:
        for record in (runtime.second_reader_identity, runtime.image_reader_identity):
            assert record is not None
            assert (record["provider_id"], record["relation"], record["same_model"]) == (
                "claude",
                "different_provider",
                False,
            )
            assert record["require_different_model"] is True
        # Inert composition: no key read and no call sent before the first reader call.
        assert loader.calls == 0 and not factory.calls
    finally:
        runtime.close()


@pytest.mark.parametrize("role", ["base", "planner", "prompt_enhancer", "concept_cards"])
def test_a_reader_role_other_than_audit_is_wired_with_its_stage_model_while_audit_is_claude(
    tmp_path: Path, role: str
) -> None:
    # Decision 589: the reader's role is its own choice; the audit provider (Claude here) is not
    # forced on it. The stage's model id is its descriptor's, the provider is the stage's (local).
    runtime, loader, factory = runtime_for(
        tmp_path, second={"role": role}, image={"role": role}, claude_audit=True
    )
    try:
        for record in (runtime.second_reader_identity, runtime.image_reader_identity):
            assert record is not None
            assert (record["provider_id"], record["relation"]) == ("local", "same_model")
        assert loader.calls == 0 and not factory.calls
    finally:
        runtime.close()


def test_an_off_reader_has_no_judge_and_no_identity(tmp_path: Path) -> None:
    runtime, _, _ = runtime_for(tmp_path, image={"mode": "off"})
    try:
        assert callable(runtime.second_reader)
        assert (runtime.image_reader, runtime.image_reader_identity) == (None, None)
    finally:
        runtime.close()
