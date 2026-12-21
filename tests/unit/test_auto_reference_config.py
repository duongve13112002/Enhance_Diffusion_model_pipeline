"""R3-A3 reference configuration: tracked profiles, off-mode digest identity and auto validation.

Profiles are read from the worktree; no credential file is opened (the key path is only
validated as a ``.secrets`` child).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    CorrectionReferenceKnowledgeSettings,
    CorrectionReferenceSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
    validate_knowledge_client_url,
)
from tests.support.generation_polarity import (
    EDIT_LEDGER_AUTHORITY_CAUSE,
    with_edit_judge,
    with_test_authority,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]


def _dev() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def _client(**updates: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 30.0,
        "total_deadline_seconds": 120.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "cancel_poll_interval_seconds": 0.05,
        "max_bundle_bytes": 1_048_576,
        "max_blob_bytes": 16_777_216,
        "max_total_blob_bytes": 67_108_864,
        "allowed_media_types": ["image/png", "image/jpeg", "image/webp"],
    }
    block.update(updates)
    return block


def _references(**updates: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "mode": "auto",
        "trigger": "on_vlm_mismatch",
        "total_reference_limit": 2,
        "per_keyword_max_references": 2,
        "max_keywords": 8,
        "max_audit_reference_images": 2,
        "max_identity_reference_images": 2,
        "judge_provider_id": "local",
        "judge_max_calls_per_job": None,
        "negation_judgement": {"mode": "ledger", "timeout_seconds": None},
        "frozen_reuse_unproven_negation": "refuse",
        "catalogue": None,
        "synthesize_mismatch_edits": True,
        "mismatch_edit_operation": "replace",
        "synthesize_absent_add": False,
        "retention_sweep_interval_seconds": 1.0,
        "expiry_safety_margin_seconds": 1.0,
        "use_lease_ttl_seconds": 300.0,
        "multipass": {
            "enabled": False,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 60.0,
        },
        "knowledge": _client(),
    }
    block.update(updates)
    return block


def _with_references(block: dict[str, Any] | None, *, edit_judge: bool = True) -> dict[str, Any]:
    """dev with ``block`` as the edit references. ``edit_judge=False`` keeps the block's own
    negation judgement (a caller testing ``ledger`` itself), so only the stand-in authority
    rule below applies."""

    payload = _dev()
    if block is None:
        payload["correction"].pop("references", None)
    elif not edit_judge:
        payload["correction"]["references"] = block
        if block.get("mode") == "auto":
            with_test_authority(payload)
    else:
        payload["correction"]["references"] = block
        if block.get("mode") == "auto":
            # C11 e1: an ``auto`` block that can never admit a keyword is refused at load, so the
            # fixtures that test something else list the labelled test-only authority stand-in.
            # Decision 706: under ``ledger`` no authority may be listed, so the edit references
            # use the ``vlm`` judge (dev keeps merged_vlm off, so this composition admits for
            # real); ``test_the_ledger_edit_block_is_refused_by_name`` pins the ledger refusal.
            with_test_authority(with_edit_judge(payload))
    if block is not None and block.get("mode") == "auto":
        # Decision 1011: the references judge an ``auto`` block turns on is bound to one backend.
        payload["vlm_role_backends"].setdefault("reference_judge", "local_vlm")
    return payload


def test_the_ledger_edit_block_is_refused_by_name() -> None:
    # Decision 706 (edit C11 stays blocking): the default ``ledger`` judgement with the listed
    # stand-in is refused by name; the stand-in alone lists nothing there, which e1 refuses.
    payload = _dev()
    payload["correction"]["references"] = _references()
    unlisted = with_test_authority(copy.deepcopy(payload))
    assert unlisted["requirement_planner"]["language_fields"]["authority"] == []
    with pytest.raises(ValidationError, match="can never admit a keyword"):
        RuntimeSettings.model_validate(unlisted)
    listed = with_test_authority(with_edit_judge(copy.deepcopy(payload)))
    listed["correction"]["references"]["negation_judgement"] = {
        "mode": "ledger",
        "timeout_seconds": None,
    }
    assert listed["requirement_planner"]["language_fields"]["authority"]
    with pytest.raises(ValidationError, match=EDIT_LEDGER_AUTHORITY_CAUSE):
        RuntimeSettings.model_validate(listed)


def _correction_profiles() -> list[Path]:
    profiles = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("correction"), dict):
            profiles.append(path)
    return profiles


def test_every_tracked_correction_profile_declares_references_off() -> None:
    profiles = _correction_profiles()
    assert len(profiles) >= 10, profiles
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        references = raw["correction"].get("references")
        assert isinstance(references, dict), path
        # The string "off": an unquoted YAML 1.1 off would load as False and fail.
        assert references["mode"] == "off" and references["knowledge"] is None, path
        # Attempt 3 explicitly requires both synthesis switches off in all profiles.
        assert references["synthesize_mismatch_edits"] is False, path
        assert references["mismatch_edit_operation"] == "replace", path
        assert references["synthesize_absent_add"] is False, path
        assert references["frozen_reuse_unproven_negation"] == "refuse", path
        CorrectionReferenceSettings.model_validate(references)


@pytest.mark.parametrize("value", [None, "ALLOW", "true", "unknown", True])
def test_invalid_frozen_reuse_policy_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError, match="frozen_reuse_unproven_negation"):
        RuntimeSettings.model_validate(
            _with_references(_references(frozen_reuse_unproven_negation=value))
        )


def test_frozen_reuse_policy_has_no_source_default() -> None:
    block = _references()
    del block["frozen_reuse_unproven_negation"]
    assert CorrectionReferenceSettings.model_fields["frozen_reuse_unproven_negation"].is_required()
    with pytest.raises(ValidationError, match="correction references must declare every setting"):
        RuntimeSettings.model_validate(_with_references(block))


def test_reference_overlays_and_resolved_profile_require_the_policy() -> None:
    base = _references()
    checked = 0
    for path in tracked_configs(ROOT, "*.yaml", subdir="configs/overlays"):
        overlay = yaml.safe_load(path.read_text("utf-8"))
        # An overlay may disable correction outright (`correction: null`); it overrides no
        # reference policy then.
        correction = overlay.get("correction")
        reference_override = correction.get("references") if isinstance(correction, dict) else None
        if not isinstance(reference_override, dict):
            continue
        checked += 1
        assert reference_override["frozen_reuse_unproven_negation"] == "refuse", path
        assert (
            CorrectionReferenceSettings.model_validate(
                {**base, **reference_override}
            ).frozen_reuse_unproven_negation
            == "refuse"
        )
        with pytest.raises(ValidationError, match="frozen_reuse_unproven_negation"):
            CorrectionReferenceSettings.model_validate(
                {**base, **reference_override, "frozen_reuse_unproven_negation": "unknown"}
            )
    assert checked >= 4


def test_allow_changes_the_active_profile_identity() -> None:
    raw = _with_references(_references())
    denied = RuntimeSettings.model_validate(raw)
    raw["correction"]["references"]["frozen_reuse_unproven_negation"] = "allow"
    allowed = RuntimeSettings.model_validate(raw)
    denied_identity = runtime_settings_identity_payload(denied)
    allowed_identity = runtime_settings_identity_payload(allowed)
    block = allowed_identity["correction"]["references"]
    assert block.pop("frozen_reuse_unproven_negation") == "allow"
    assert allowed_identity == denied_identity
    assert (
        denied.model_dump(mode="json")["correction"]["references"]["frozen_reuse_unproven_negation"]
        == "refuse"
    )


def test_the_commented_client_example_is_a_valid_block() -> None:
    text = (ROOT / "configs/services/correction.example.yaml").read_text(encoding="utf-8")
    lines = text.split("\n")
    start = lines.index("    # BEGIN knowledge client example")
    end = lines.index("    # END knowledge client example")
    block = "\n".join(line.removeprefix("    # ") for line in lines[start + 1 : end])
    example = yaml.safe_load(block)["knowledge"]
    assert set(example) == set(CorrectionReferenceKnowledgeSettings.model_fields)
    CorrectionReferenceKnowledgeSettings.model_validate(example)
    references = CorrectionReferenceSettings.model_validate(_references(knowledge=example))
    assert references.knowledge is not None


def test_runtime_composes_the_stage_only_in_auto_mode_and_inertly() -> None:
    from dataclasses import replace

    from image_correction.auto_reference_stage import AutoReferenceStage
    from image_correction.requirement_runtime import auto_reference_stage_from_settings

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    planner = resolved.settings.requirement_planner
    assert planner is not None

    def no_qwen_client(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("construction must not lease a Qwen client")

    def no_knowledge_client() -> Any:
        raise AssertionError("construction must not open the knowledge client")

    off = auto_reference_stage_from_settings(
        resolved,
        planner_settings=planner,
        client_context=no_qwen_client,
        client_factory=no_knowledge_client,
    )
    assert off is None
    auto = replace(
        resolved, settings=RuntimeSettings.model_validate(_with_references(_references()))
    )
    # Without an injected factory the configured client is built lazily: no key read.
    stage = auto_reference_stage_from_settings(
        auto, planner_settings=planner, client_context=no_qwen_client
    )
    assert isinstance(stage, AutoReferenceStage)
    assert stage._max_source_bytes == auto.settings.require_vision().max_image_bytes
    # Default switches: mismatch synthesis on, ADD synthesis off and no placement path.
    assert stage._synthesis.synthesize_mismatch_edits is True
    assert stage._synthesis.mismatch_edit_operation.value == "replace"
    assert stage._synthesis.synthesize_absent_add is False
    assert stage._placement_limits is None and stage._placement_transport is None
    # Non-default override: every switch reaches the stage, and ADD synthesis composes
    # the configured placement limits and a lazily leasing placement transport.
    overridden = replace(
        resolved,
        settings=RuntimeSettings.model_validate(
            _with_references(
                _references(
                    synthesize_mismatch_edits=False,
                    mismatch_edit_operation="attribute",
                    synthesize_absent_add=True,
                )
            )
        ),
    )
    stage = auto_reference_stage_from_settings(
        overridden, planner_settings=planner, client_context=no_qwen_client
    )
    assert isinstance(stage, AutoReferenceStage)
    assert stage._synthesis.synthesize_mismatch_edits is False
    assert stage._synthesis.mismatch_edit_operation.value == "attribute"
    assert stage._synthesis.synthesize_absent_add is True
    placement = overridden.settings.placement_planning
    assert placement is not None and stage._placement_limits is not None
    assert stage._placement_limits.max_schema_repairs == placement.max_schema_repairs
    assert callable(stage._placement_transport)


def test_unquoted_off_is_refused() -> None:
    unquoted = yaml.safe_load("mode: off\n")
    assert unquoted == {"mode": False}
    with pytest.raises(ValueError, match="mode"):
        CorrectionReferenceSettings.model_validate({**_references(knowledge=None), **unquoted})


def test_off_mode_keeps_the_configuration_dump_unchanged() -> None:
    declared = RuntimeSettings.model_validate(_dev())
    absent = RuntimeSettings.model_validate(_with_references(None))
    loaded = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert loaded.correction is not None and loaded.correction.references is not None
    assert loaded.correction.references.mode == "off"
    # G9b: the profile dump keeps the declared off block (a dump reloads as written); the
    # evidence projection drops it, so every profile digest stays the same.
    assert loaded.correction.model_dump(mode="json")["references"]["mode"] == "off"
    identities = [runtime_settings_identity_payload(item) for item in (declared, absent, loaded)]
    assert "references" not in identities[0]["correction"]
    assert identities[0] == identities[1] == identities[2]
    # Off values never reach the evidence projection, whatever they are.
    other_off = _references(
        mode="off",
        knowledge=None,
        total_reference_limit=9,
        trigger="always",
        synthesize_mismatch_edits=False,
        mismatch_edit_operation="attribute",
        synthesize_absent_add=True,
    )
    assert (
        runtime_settings_identity_payload(
            RuntimeSettings.model_validate(_with_references(other_off))
        )
        == (identities[1])
    )


def test_auto_mode_is_dumped_and_keeps_every_non_default_value() -> None:
    block = _references(
        trigger="always",
        total_reference_limit=5,
        per_keyword_max_references=3,
        max_keywords=4,
        max_audit_reference_images=1,
        max_identity_reference_images=1,
        judge_provider_id="local",
        judge_max_calls_per_job=None,
        synthesize_mismatch_edits=False,
        mismatch_edit_operation="attribute",
        synthesize_absent_add=True,
        knowledge=_client(
            base_url="http://127.0.0.1:18095",
            connect_timeout_seconds=2.5,
            read_timeout_seconds=12.0,
            total_deadline_seconds=40.0,
            max_attempts=2,
            retry_backoff_seconds=1.5,
            max_bundle_bytes=65_536,
            max_blob_bytes=1_000_000,
            max_total_blob_bytes=3_000_000,
            allowed_media_types=["image/png"],
        ),
    )
    settings = RuntimeSettings.model_validate(_with_references(block))
    assert settings.correction is not None
    references = settings.correction.references
    assert references is not None
    dumped = settings.correction.model_dump(mode="json")["references"]
    assert dumped == {**block, "knowledge": {**block["knowledge"]}}
    assert references.knowledge is not None
    assert references.knowledge.allowed_media_types == ("image/png",)
    assert settings.model_dump_json() != RuntimeSettings.model_validate(_dev()).model_dump_json()


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"knowledge": None}, "requires the knowledge client block"),
        ({"max_audit_reference_images": 0}, "at least one audit reference"),
        ({"max_identity_reference_images": 0}, "at least one identity reference"),
        ({"mode": "off"}, "cannot claim a knowledge client"),
        ({"mode": "manual"}, "mode"),
        ({"trigger": "sometimes"}, "trigger"),
        ({"total_reference_limit": -1}, "total_reference_limit"),
        ({"per_keyword_max_references": 0}, "per_keyword_max_references"),
        ({"max_keywords": 0}, "max_keywords"),
        ({"max_keywords": None}, "max_keywords"),
    ],
)
def test_reference_block_validation(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceSettings.model_validate(_references(**updates))


@pytest.mark.parametrize("trigger", ["always", "on_vlm_mismatch"])
def test_both_triggers_need_an_audit_reference_and_every_field_is_required(trigger: str) -> None:
    # Attempt 2 (T2): the audit is also the reference-consistency check, so the always
    # trigger audits too and needs at least one audit reference image.
    with pytest.raises(ValueError, match="at least one audit reference"):
        CorrectionReferenceSettings.model_validate(
            _references(trigger=trigger, max_audit_reference_images=0)
        )
    for name in (
        "max_keywords",
        "synthesize_mismatch_edits",
        "mismatch_edit_operation",
        "synthesize_absent_add",
    ):
        block = _references(trigger=trigger)
        block.pop(name)
        with pytest.raises(ValueError, match="every setting explicitly"):
            CorrectionReferenceSettings.model_validate(block)
    client = _client()
    client.pop("tls_ca_bundle_file")
    with pytest.raises(ValueError, match="every setting explicitly"):
        CorrectionReferenceKnowledgeSettings.model_validate(client)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"synthesize_mismatch_edits": "yes"}, "synthesize_mismatch_edits"),
        ({"synthesize_mismatch_edits": 1}, "synthesize_mismatch_edits"),
        ({"synthesize_absent_add": "false"}, "synthesize_absent_add"),
        ({"synthesize_absent_add": 0}, "synthesize_absent_add"),
        ({"mismatch_edit_operation": "add"}, "mismatch_edit_operation"),
        ({"mismatch_edit_operation": "remove"}, "mismatch_edit_operation"),
        ({"mismatch_edit_operation": "Replace"}, "mismatch_edit_operation"),
    ],
)
def test_synthesis_switches_are_strict(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceSettings.model_validate(_references(**updates))
    # The same values are refused in off mode too: an off block is still validated.
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceSettings.model_validate(
            _references(mode="off", knowledge=None, **updates)
        )


def test_add_synthesis_needs_enabled_observation_first_placement() -> None:
    payload = _with_references(_references(synthesize_absent_add=True))
    RuntimeSettings.model_validate(payload)
    disabled = copy.deepcopy(payload)
    disabled["placement_planning"]["enabled"] = False
    with pytest.raises(ValueError, match="requires enabled placement planning"):
        RuntimeSettings.model_validate(disabled)
    missing = copy.deepcopy(payload)
    missing["placement_planning"] = None
    with pytest.raises(ValueError, match="requires enabled placement planning"):
        RuntimeSettings.model_validate(missing)
    full_plan = copy.deepcopy(payload)
    full_plan["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    with pytest.raises(ValueError, match=r"placement planning|audit"):
        RuntimeSettings.model_validate(full_plan)
    # Mismatch synthesis has its own switch and never needs placement.
    mismatch_only = copy.deepcopy(disabled)
    mismatch_only["correction"]["references"]["synthesize_absent_add"] = False
    mismatch_only["correction"]["review"]["automatic_add"]["enabled"] = False
    RuntimeSettings.model_validate(mismatch_only)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"api_key_file": "keys/correction.key"}, "API key file"),
        ({"api_key_file": ".secrets/nested/correction.key"}, "API key file"),
        ({"total_deadline_seconds": 1.0, "retry_backoff_seconds": 0.5}, "cannot cover its retries"),
        ({"max_total_blob_bytes": 10, "max_blob_bytes": 11}, "below one blob"),
        ({"allowed_media_types": ["image/png", "image/png"]}, "unique"),
        ({"allowed_media_types": ["image/gif"]}, "raster check"),
        ({"connect_timeout_seconds": float("nan")}, "connect_timeout_seconds"),
        ({"read_timeout_seconds": float("inf")}, "read_timeout_seconds"),
        ({"max_attempts": 0}, "max_attempts"),
        ({"max_attempts": None}, "max_attempts"),
        ({"max_bundle_bytes": 1_023}, "max_bundle_bytes"),
    ],
)
def test_client_block_validation(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceKnowledgeSettings.model_validate(_client(**updates))


@pytest.mark.parametrize(
    ("url", "remote", "expected"),
    [
        ("http://127.0.0.1:8095", False, "http://127.0.0.1:8095"),
        ("http://[::1]:8095", False, "http://[::1]:8095"),
        ("HTTP://127.0.0.1:8095/", False, "http://127.0.0.1:8095"),
        ("https://Knowledge.Example:8443", True, "https://knowledge.example:8443"),
    ],
)
def test_client_url_normalization(url: str, remote: bool, expected: str) -> None:
    assert validate_knowledge_client_url(url, allow_remote_endpoint=remote) == expected


@pytest.mark.parametrize(
    ("url", "remote", "message"),
    [
        ("https://knowledge.example:8443", False, "explicit approval"),
        ("http://knowledge.example:8095", True, "must use HTTPS"),
        ("http://localhost:8095", False, "explicit approval"),
        ("file:///srv/knowledge", True, "HTTP or HTTPS"),
        ("\\\\server\\share\\knowledge", True, "HTTP or HTTPS"),
        ("//server/share", True, "HTTP or HTTPS"),
        ("http://127.0.0.1", False, "explicit host and port"),
        ("http://127.0.0.1:8095/knowledge/v1", False, "origin without path"),
        ("http://127.0.0.1:8095?x=1", False, "origin without path"),
        ("http://user:pw@127.0.0.1:8095", False, "credentials"),
        ("http://127.0.0.1:99999", False, "port is invalid"),
        # T10: port 0 is not connectable, in either spelling and on a remote origin too.
        ("http://127.0.0.1:0", False, "between 1 and 65535"),
        ("http://127.0.0.1:00", False, "between 1 and 65535"),
        ("https://knowledge.example:0", True, "between 1 and 65535"),
        ("http://127.0.0.1:8095 ", False, "control or space"),
    ],
)
def test_client_url_refusals(url: str, remote: bool, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_knowledge_client_url(url, allow_remote_endpoint=remote)


def test_a_non_canonical_url_is_refused_in_the_profile() -> None:
    with pytest.raises(ValueError, match="canonical form"):
        CorrectionReferenceKnowledgeSettings.model_validate(
            _client(base_url="http://127.0.0.1:8095/")
        )
    remote = CorrectionReferenceKnowledgeSettings.model_validate(
        _client(base_url="https://knowledge.example:8443", allow_remote_endpoint=True)
    )
    assert remote.base_url == "https://knowledge.example:8443"


def test_auto_mode_needs_the_planner_and_vision_profile() -> None:
    payload = _with_references(_references())
    RuntimeSettings.model_validate(payload)
    disabled = copy.deepcopy(payload)
    disabled["requirement_planner"]["enabled"] = False
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(disabled)


def test_auto_audit_images_must_fit_one_managed_qwen_slot() -> None:
    # dev: a 28672-token context over 2 slots, 8192 output tokens, 1024 tokens per image.
    with pytest.raises(ValueError, match="per-slot context"):
        RuntimeSettings.model_validate(_with_references(_references(max_audit_reference_images=5)))
    with pytest.raises(ValueError, match="per-slot context"):
        RuntimeSettings.model_validate(
            _with_references(_references(max_identity_reference_images=5))
        )


def _with_enabled_auto_bundle(block: dict[str, Any]) -> dict[str, Any]:
    payload = _with_references(block)
    auto = payload["knowledge"]["auto_bundle"]
    auto["enabled"] = True
    # A path string only: no key file is read while validating.
    for principal_id, principal in auto["principals"].items():
        principal["api_key_file"] = f".secrets/knowledge-{principal_id}.key"
    auto["blobs"]["allowed_media_types"] = ("image/png", "image/jpeg")
    return payload


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"per_keyword_max_references": 3}, "exceed the knowledge k"),
        ({"max_keywords": 9}, "keyword bound exceeds"),
        (
            {
                "knowledge": _client(
                    max_blob_bytes=16_777_217, allowed_media_types=["image/png", "image/jpeg"]
                )
            },
            "blob bound exceeds",
        ),
        ({"knowledge": _client()}, "media types exceed"),
    ],
)
def test_auto_mode_cannot_exceed_a_co_declared_knowledge_service(
    updates: dict[str, Any], message: str
) -> None:
    within = _references(knowledge=_client(allowed_media_types=["image/png", "image/jpeg"]))
    RuntimeSettings.model_validate(_with_enabled_auto_bundle(within))
    block = _references(**{"knowledge": within["knowledge"], **updates})
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(_with_enabled_auto_bundle(block))


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), float("nan"), True, "1.0"])
def test_retention_interval_rejects_invalid_values(value: Any) -> None:
    with pytest.raises(ValueError):
        CorrectionReferenceSettings.model_validate(
            _references(retention_sweep_interval_seconds=value)
        )


def test_retention_interval_non_default_override() -> None:
    block = _references(retention_sweep_interval_seconds=0.25)
    config = CorrectionReferenceSettings.model_validate(block)
    assert config.retention_sweep_interval_seconds == 0.25
    assert config.model_dump()["retention_sweep_interval_seconds"] == 0.25


def test_retention_interval_reaches_service_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    import image_correction.correction_jobs_api as api

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    settings = RuntimeSettings.model_validate(
        _with_references(_references(retention_sweep_interval_seconds=0.25))
    )
    seen: dict[str, Any] = {}

    def capture(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(api, "create_correction_jobs_app", capture)
    api.correction_jobs_app_from_runtime(
        resolved=replace(resolved, settings=settings),
        runtime=None,  # type: ignore[arg-type]
        planning_factory=lambda *_: None,  # type: ignore[arg-type]
        review_resolver=lambda *_: None,
        review_importer=lambda *_: None,  # type: ignore[arg-type]
    )
    assert seen["auto_reference_retention_interval_seconds"] == 0.25


@pytest.mark.parametrize("references_present", [True, False])
def test_independent_retention_interval_overrides_retrieval_cadence(
    monkeypatch: pytest.MonkeyPatch,
    references_present: bool,
) -> None:
    from dataclasses import replace

    import image_correction.correction_jobs_api as api

    raw = _with_references(_references(retention_sweep_interval_seconds=0.25))
    if not references_present:
        raw["correction"].pop("references")
    raw["correction"]["service"]["auto_reference_retention_interval_seconds"] = 0.37
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(raw),
    )
    seen: dict[str, Any] = {}

    def capture(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(api, "create_correction_jobs_app", capture)
    api.correction_jobs_app_from_runtime(
        resolved=resolved,
        runtime=None,  # type: ignore[arg-type]
        planning_factory=lambda *_: None,  # type: ignore[arg-type]
        review_resolver=lambda *_: None,
        review_importer=lambda *_: None,  # type: ignore[arg-type]
    )
    assert seen["auto_reference_retention_interval_seconds"] == 0.37


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), float("nan"), True, "1.0"])
def test_independent_retention_interval_refuses_invalid_values(value: Any) -> None:
    raw = _dev()
    raw["correction"]["service"]["auto_reference_retention_interval_seconds"] = value
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), float("nan"), True, "0.1"])
def test_cancel_poll_interval_rejects_invalid_values(value: Any) -> None:
    with pytest.raises(ValueError):
        CorrectionReferenceKnowledgeSettings.model_validate(
            _client(cancel_poll_interval_seconds=value)
        )


# Decision 315: these are deployment choices, so the source holds no ceiling; the floor and the
# type checks above stay.
@pytest.mark.parametrize("keywords", [257, 10**6, 10**18])
def test_the_keyword_cap_has_no_source_ceiling(keywords: int) -> None:
    parsed = CorrectionReferenceSettings.model_validate(_references(max_keywords=keywords))
    assert parsed.max_keywords == keywords


@pytest.mark.parametrize("attempts", [6, 10**6, 10**18])
def test_the_knowledge_client_attempts_have_no_source_ceiling(attempts: int) -> None:
    # The deadline must still cover the retries (a relation, not a ceiling).
    parsed = CorrectionReferenceKnowledgeSettings.model_validate(
        _client(max_attempts=attempts, total_deadline_seconds=1e30)
    )
    assert parsed.max_attempts == attempts


@pytest.mark.parametrize("seconds", [61.0, 3_600.0, 1e18])
def test_retention_and_cancel_poll_intervals_have_no_source_ceiling(seconds: float) -> None:
    sweep = CorrectionReferenceSettings.model_validate(
        _references(retention_sweep_interval_seconds=seconds)
    )
    assert sweep.retention_sweep_interval_seconds == seconds
    poll = CorrectionReferenceKnowledgeSettings.model_validate(
        _client(cancel_poll_interval_seconds=seconds)
    )
    assert poll.cancel_poll_interval_seconds == seconds
    raw = _dev()
    raw["correction"]["service"]["auto_reference_retention_interval_seconds"] = seconds
    service = RuntimeSettings.model_validate(raw).correction.service  # type: ignore[union-attr]
    assert service.auto_reference_retention_interval_seconds == seconds
