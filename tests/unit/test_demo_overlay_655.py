"""Decision 655 laptop demo overlay: the 649 Haiku store transfer reader over the 8 GB profiles.

CPU only: schema validation of composed dictionaries and file hashes. No provider call, no network.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.claude_call_ledger import claude_window_budget_hash
from image_correction.claude_settings import ClaudeLedgerSettings
from image_correction.config import RuntimeSettings, references_without_store_reader
from image_correction.vast_flow_profile import merge_overlay
from tests.support.generation_polarity import (
    EDIT_JUDGE_STAND_IN,
    EDIT_LEDGER_AUTHORITY_CAUSE,
    configured_local_planner,
    edit_ledger_composition,
    with_generation_admission,
    with_renderer_reuse_stand_in,
)
from tests.support.profile_identity_history import (
    assert_v1g8_profile_pin,
    pre_575_base_profile_bytes,
    pre_672_base_profile_bytes,
    pre_683_base_profile_bytes,
    pre_731_base_profile_bytes,
    pre_735_base_profile_bytes,
    pre_744_base_profile_bytes,
    pre_755_base_profile_bytes,
    pre_760_base_profile_bytes,
    pre_787_base_profile_bytes,
    pre_929_930_base_profile_bytes,
    pre_936_reread_profile_bytes,
    pre_945_second_look_profile_bytes,
    pre_973_mask_dilation_scope_profile_bytes,
    pre_1007_1008_base_profile_bytes,
    pre_1011_base_profile_bytes,
    pre_1048_base_profile_bytes,
    pre_1064_base_profile_bytes,
    pre_1071_base_profile_bytes,
    pre_1083_base_profile_bytes,
    pre_1090_base_profile_bytes,
    pre_aud009_base_profile_bytes,
    pre_b1fix_base_profile_bytes,
    pre_b1reader_base_profile_bytes,
    pre_c13le_concept_repair_profile_bytes,
    pre_coldstart_base_profile_bytes,
    pre_cqual_rate_profile_bytes,
    pre_harness1_base_profile_bytes,
    pre_n5_source_selector_scope_profile_bytes,
    pre_n7gen1_base_profile_bytes,
    pre_optional_budget_base_profile_bytes,
    pre_plretry_fresh_profile_bytes,
    pre_poolfix_selection_bytes,
    pre_reffix_base_profile_bytes,
    pre_retfix_base_profile_bytes,
    pre_t19_base_profile_bytes,
    pre_t22b_store_keys_profile_bytes,
    pre_v1g8_base_profile_bytes,
    pre_vnfix804_base_profile_bytes,
    restore_pre_v1g8_source_marks,
)
from tests.support.tracked_profiles import is_partial_overlay
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import legacy_budget_sha
from tests.unit.test_claude_window_escalation import ESCALATION_LIMITS, NAMED_755_ZERO, SOURCE

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/demo-8gb-store-reader.yaml"
# Artifact-bound: the budget hash stored in the real 649 ledger's meta after its one cutover
# (`.tmp/demo684/probe-ceiling-24.txt:1`, read-only probe). A raise must keep it.
STORED_649 = "8f67411d94d680c3b3df168f1c2a7b92e5987910455a4d48b7413ca2de903e4b"
VAST_OVERLAYS = tuple(
    ROOT / f"configs/overlays/vast-{name}.yaml" for name in ("edit", "generation")
)
# Decision 659 re-pin: each profile moved only by the four added `count_verification.local_vlm`
# lines (old pins f5cf2075... and 702f4239... are the HEAD bytes; `git diff --numstat` is 4 / 0).
BASES = {
    "r3-gen-8gb": "1461731ca95c4934035daea4f5f0401712d5d09ca2a8646f34ed059c376319ba",
    "r3-gen-8gb-correction": "0f4331590427b08f8e659496b53c1c2f1bd2755f8ffbedfb3df31d3d59b26cde",
}


def _load(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _base(name: str) -> dict[str, Any]:
    return _load(ROOT / f"configs/evaluation/{name}.example.yaml")


def _composed(name: str, *, overlay: dict[str, Any] | None = None) -> dict[str, Any]:
    document = _base(name)
    merge_overlay(document, copy.deepcopy(overlay if overlay is not None else _load(OVERLAY)))
    return document


def _with_auto_references(settings: RuntimeSettings) -> RuntimeSettings:
    """An unvalidated copy with every present automatic reference path on (labelled)."""

    update: dict[str, Any] = {}
    if settings.correction is not None and settings.correction.references is not None:
        references = settings.correction.references.model_copy(update={"mode": "auto"})
        update["correction"] = settings.correction.model_copy(update={"references": references})
    if settings.generation_pipeline is not None:
        retrieval = settings.generation_pipeline.retrieval.model_copy(update={"mode": "auto"})
        update["generation_pipeline"] = settings.generation_pipeline.model_copy(
            update={"retrieval": retrieval}
        )
    assert update, "the profile has no reference path to turn on"
    return settings.model_copy(update=update)


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_committed_8gb_profile_bytes_are_unchanged(
    name: str, record_property: Callable[[str, str], None]
) -> None:
    path = ROOT / f"configs/evaluation/{name}.example.yaml"

    # Decisions 1216 and 1217 added only explicit editor transport declarations. T64 slice B
    # (decision 1214) added the two edit planning roles, off, to both Claude role tables.
    previous = path.read_bytes()
    for declaration, count in (
        (b"\n    edit_concept_select: null\n    reference_judge: null\n", 1),
        (b"\n      edit_concept_select: null\n      reference_judge: null\n", 1),
        (b"\n    edit_source_orientation: preserve_bytes\n", 1),
        (b"\n    edit_source_orientation: upright\n", 1),
        (b"\n      edit_source_orientation: upright\n", 9),
        (b"\n      reference_transfer: null\n", 6),
        (
            b"\n    max_input_pixels: 16777216\n"
            b"    reference_transfer:\n"
            b"      max_edge_px: 2048\n"
            b"      min_edge_px: 1\n"
            b"      max_pixels: 4194304\n"
            b"      max_transfer_bytes: 14680064\n"
            b"      max_total_transfer_bytes: 14680064\n"
            b"      max_original_bytes: 67108864\n"
            b"      max_decode_pixels: 16777216\n"
            b"      max_total_decode_pixels: 67108864\n"
            b"      max_aspect_error: 0.02\n",
            1,
        ),
    ):
        assert previous.count(declaration) == count
        previous = previous.replace(declaration, b"\n")

    # c13le fix 1 (ruling S9, PM decision pending user review) deleted the route-A
    # ``repair_attempts: 0`` line, the newest change; re-add it exactly before the older reversals.
    # aud009 (decision 840) added the disabled ``mark_inventory`` lines, the newest change; before
    # it retfix raised the route-A client ``pool_timeout_seconds`` 65.0 -> 105.0 (two comment lines
    # and one leaf). Reverse them newest first.
    # Decisions 929, 930 added three commented leaves, the newest change: removed first. b1fix
    # added two single-line leaves (both off) before them: removed second.
    # Decision 936 added one ``max_unbound_rereads: 1`` line to each reader block. plretry added
    # the comment and ``max_fresh_attempts_after_unusable_reply: 0`` line pair to the Claude
    # ``planner_primary`` block, the newest (an independent line pair: its position in the chain
    # does not matter).
    # Decision 1071 added the ``enhancement.untrusted_ledger: skip`` line, the newest change: an
    # older reversal matches the line before it together with the line after it.
    # poolfix added the caller's retry interval line, newer still and independent of the others.
    # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
    # Decision 1083 added the planner safety re-ask lines and ``rewrite_check_order``: newest.
    # The generation count qualification added the required ``count_verification.generation: null``
    # line, the newest change of all: removed first, exactly once, under its own block header.
    count_header = b"\ncount_verification:\n"
    declared_generation = count_header + b"  generation: null\n"
    # 5933b0f2 added the required Claude wire budget line, newer still and independent.
    current = pre_optional_budget_base_profile_bytes(
        pre_t22b_store_keys_profile_bytes(previous, knowledge=True, batch=True)
    )
    assert current.count(declared_generation) == 1
    current = current.replace(declared_generation, count_header)
    committed = pre_1071_base_profile_bytes(
        pre_poolfix_selection_bytes(
            pre_coldstart_base_profile_bytes(
                # Decision 1090's three prompt_ids lines are the next newest change.
                pre_1083_base_profile_bytes(pre_1090_base_profile_bytes(current))
            )
        )
    )
    data = pre_c13le_concept_repair_profile_bytes(
        pre_retfix_base_profile_bytes(
            pre_aud009_base_profile_bytes(
                pre_b1fix_base_profile_bytes(
                    pre_929_930_base_profile_bytes(
                        pre_936_reread_profile_bytes(
                            # n7gen1 (decision 994) is the newest change: reversed first.
                            pre_plretry_fresh_profile_bytes(
                                pre_n7gen1_base_profile_bytes(
                                    # fix1007b and edf1008 are newer still: reversed before n7gen1.
                                    pre_1007_1008_base_profile_bytes(
                                        # 1011 (T3), then 1048 (T1) with 1065/1066, and 1064.
                                        pre_1011_base_profile_bytes(
                                            pre_1048_base_profile_bytes(
                                                pre_1064_base_profile_bytes(committed)
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
        )
    )
    # cqual-fix added one ``min_attested_positive_rate: 0.8`` line; the reversal is independent of
    # the others (the line occurs once), so its position in the chain does not matter.
    data = pre_cqual_rate_profile_bytes(data)
    # HARNESS-1 added one ``max_consecutive_missed_samples: 0`` line, also independent.
    data = pre_harness1_base_profile_bytes(data)
    # Decision 945 (refsec) added the nine-line ``reference_verification.second_look`` block, off.
    data = pre_945_second_look_profile_bytes(data)
    # T19 added ``count_reader_failure_capture`` and ``automatic_count_removal.tie_break_policy``.
    data = pre_t19_base_profile_bytes(data)
    # Decision 973 added ``mask_dilation_scope: all`` to every preservation route; N5 added the
    # two ``support_preview.source_selector_*`` tolerances.
    data = pre_n5_source_selector_scope_profile_bytes(
        pre_973_mask_dilation_scope_profile_bytes(data)
    )
    # AUD-005 declared the disabled Curator context in the base profiles.
    curator_context = b"\n    curator_context: null\n"
    assert data.count(curator_context) == 1
    data = data.replace(curator_context, b"\n")
    # Post-pin inert declarations (host_contact_base_fraction, off/off candidate_leak_check,
    # Decision 980 glossary: null): each occurs once so any other byte change still moves the pin.
    # Fix B (decision 1132) added the explicit ``predicate_negatives: legacy`` selection.
    for inert_block in (
        b"\n    predicate_negatives: legacy\n",
        b"\n  host_contact_base_fraction: 1.0\n",
        (
            b"\n    candidate_leak_check:\n"
            b'      mode: "off"\n'
            b"      min_span_bytes: null\n"
            b"      check_reference_image_text: false\n"
            b"      check_reference_descriptions: false\n"
            b'      watermark_check: "off"\n'
            b"      timeout_seconds: null\n"
        ),
    ):
        assert data.count(inert_block) == 1
        data = data.replace(inert_block, b"\n")
    glossary_line = b"\nglossary: null\n"
    assert data.endswith(glossary_line)
    data = data[: -len(glossary_line)] + b"\n"

    # Decision 889 added seven declarations to each base while keeping its effective limits.
    for declaration, count in (
        (b"\n  sampling_temperature_max: 2.0\n", 1),
        (b"\n    max_negative_prompt_characters: 1024\n", 1),
        (b"\n      max_negative_prompt_characters: 1024\n", 3),
        (b"\n    max_placement_proposal_bytes: 1048576\n", 1),
        (b"\n    max_stopped_placement_evidence_bytes: 1048576\n", 1),
    ):
        assert data.count(declaration) == count
        data = data.replace(declaration, b"\n")

    # f38208ca made the legacy planner selections explicit. Reverse the exact byte addition.
    planner_header = b"\nrequirement_planner:\n"
    declared = planner_header + b"  wire_revision: v15\n  count_verdict:\n    route: none\n"
    assert data.count(declared) == 1
    pre_v16 = data.replace(declared, planner_header)
    # 0a713f2d (b1reader) added one ``claude.role_response_format_modes`` line; reverse it exactly.
    before_same_intent = pre_787_base_profile_bytes(
        pre_vnfix804_base_profile_bytes(
            pre_reffix_base_profile_bytes(pre_b1reader_base_profile_bytes(pre_v16))
        )
    )
    with_source_marks = pre_672_base_profile_bytes(
        pre_683_base_profile_bytes(
            pre_735_base_profile_bytes(
                pre_731_base_profile_bytes(
                    pre_744_base_profile_bytes(
                        pre_755_base_profile_bytes(
                            pre_760_base_profile_bytes(
                                pre_575_base_profile_bytes(before_same_intent)
                            )
                        )
                    )
                )
            )
        )
    )
    historical = pre_v1g8_base_profile_bytes(with_source_marks)
    assert restore_pre_v1g8_source_marks(yaml.safe_load(with_source_marks)) == yaml.safe_load(
        historical
    )
    assert_v1g8_profile_pin(with_source_marks, historical, BASES[name], record_property)


def test_the_overlay_is_a_labelled_fragment_that_adds_only_the_reader() -> None:
    raw = _load(OVERLAY)
    text = OVERLAY.read_text(encoding="utf-8")

    assert "schema_version" not in raw and "profile" not in raw
    # Decision 1011: the fragment also names the one Claude backend its reader role is bound to.
    assert set(raw) == {
        "requirement_planner",
        "claude",
        "knowledge",
        "vlm_backends",
        "vlm_role_backends",
    }
    assert raw["vlm_role_backends"] == {"model_text_reader": "claude_haiku"}
    assert "decision 655" in text and "decision 649" in text
    assert is_partial_overlay("configs/overlays/demo-8gb-store-reader.yaml")
    # The USD figure is the user's: the committed value refuses every call until it is given.
    assert raw["claude"]["escalation"]["budget"]["usd"]["monthly_credit_usd"] == {"2026-11": 0.0}


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_overlay_composes_on_each_8gb_profile_with_the_649_window(name: str) -> None:
    settings = RuntimeSettings.model_validate(_composed(name))

    claude = settings.claude
    assert claude is not None and claude.enabled and settings.policy.allow_cloud
    assert claude.ledger.reader_window == "store-transfer-649"
    assert claude.ledger.max_successful_calls == 5000
    assert claude.ledger.role_limits.reader == 5000
    assert claude.roles.reader.enabled
    # The committed overlay grants the reader alone; a named window may host more roles (658).
    assert not claude.escalation.enabled
    planner = settings.requirement_planner
    assert planner is not None and planner.language_fields.mode == "required"
    consumer = planner.language_fields.model_text_reader
    assert (consumer.mode, consumer.provider_id) == ("judge", "claude")
    assert settings.knowledge is not None
    index = settings.knowledge.index.transfer_reader
    assert (index.mode, index.provider_id) == ("judge", "claude")
    assert claude.escalation.budget.usd.monthly_credit_usd["2026-11"] == 0.0
    # No second paid role: only the reader is on (the planner escalation is retired, 1011).
    assert not any(role.enabled for role in (claude.roles.audit, claude.roles.verification))


def test_every_named_window_overlay_declares_the_649_target_and_source() -> None:
    recipe = json.loads((ROOT / "configs/vast/flow-profiles.json").read_text(encoding="utf-8"))
    ledgers = [_composed(name)["claude"]["ledger"] for name in sorted(BASES)]
    for name in ("edit-config", "generation-config", "knowledge-service"):
        spec = recipe["documents"][name]
        base = "configs/dev.yaml" if spec["base"] == "rendered" else spec["base"]
        raw = _load(ROOT / base)
        for overlay in spec["overlays"]:
            merge_overlay(raw, _load(ROOT / overlay))
        # AUD-042 (decision 262): a hosted Vast document composes no 649 window and no cloud
        # policy; the decision-649 reader is a local-machine overlay (the demo overlay above).
        assert raw.get("claude", {}).get("ledger", {}).get("reader_window") is None, name
        assert raw["policy"]["allow_cloud"] is False, name

    effective_digests = set()
    for raw_ledger in ledgers:
        ledger = ClaudeLedgerSettings.model_validate(raw_ledger)
        base = raw_ledger["role_ceiling_raise"]["base"]
        assert ledger.max_successful_calls == 5000
        assert (
            raw_ledger["role_limits"]
            == base["role_limits"]
            == {
                "planner": 0,
                "audit": 0,
                "verification": 5,
                "reader": 5000,
            }
        )
        # Decision 687: merged_vlm rises 6 -> 48 inside the window; the base keeps its identity.
        # Decision 755 (C2): the added fields are explicit and hash-neutral (0/false).
        assert raw_ledger[ESCALATION_LIMITS] == {
            "merged_vlm": 48,
            "sam_concept": 4,
            **NAMED_755_ZERO,
        }
        assert base[ESCALATION_LIMITS] == {"merged_vlm": 6, "sam_concept": 4, **NAMED_755_ZERO}
        assert raw_ledger[SOURCE] == legacy_budget_sha(dict(raw_ledger, **base))
        assert raw_ledger["role_ceiling_raise"]["window_budget_sha256"] == STORED_649
        effective_digests.add(claude_window_budget_hash(ledger))
    assert effective_digests == {STORED_649}


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_window_matches_the_vast_overlays_and_the_predicate_follows_the_reader(
    name: str,
) -> None:
    for path in VAST_OVERLAYS:
        # AUD-042: the hosted overlays state no Claude window; the local reader is their consumer.
        hosted = _load(path)
        assert "claude" not in hosted, path
        consumer = hosted["requirement_planner"]["language_fields"]["model_text_reader"]
        assert (consumer["mode"], consumer["provider_id"]) == ("judge", "local"), path

    bare = RuntimeSettings.model_validate(_base(name))
    composed = RuntimeSettings.model_validate(_composed(name))
    # Both committed 8 GB profiles keep every automatic reference path off, so neither trips the
    # predicate; turning the paths on shows the reader is what keeps the composed profile valid.
    assert references_without_store_reader(bare) is False
    assert references_without_store_reader(composed) is False
    assert references_without_store_reader(_with_auto_references(bare)) is True
    assert references_without_store_reader(_with_auto_references(composed)) is False


@pytest.mark.parametrize("name", sorted(BASES))
def test_a_profile_without_the_window_name_or_its_ceiling_is_refused(name: str) -> None:
    for drop in ("reader_window", "role_limits"):
        overlay = _load(OVERLAY)
        ledger = overlay["claude"]["ledger"]
        if drop == "reader_window":
            del ledger[ESCALATION_LIMITS], ledger[SOURCE], ledger["reader_window"]
            del ledger["role_ceiling_raise"]
        else:
            ledger["role_limits"]["reader"] = 0
        with pytest.raises(ValueError, match=r"reader_window|role_limits\.reader"):
            RuntimeSettings.model_validate(_composed(name, overlay=overlay))


@pytest.mark.parametrize("name", sorted(BASES))
def test_the_store_policy_must_match_the_consumer_reader(name: str) -> None:
    overlay = _load(OVERLAY)
    overlay["knowledge"]["index"]["transfer_reader"]["timeout_seconds"] = 31.0

    with pytest.raises(ValueError, match="transfer_reader must match"):
        RuntimeSettings.model_validate(_composed(name, overlay=overlay))


FLOWS = {
    "r3-gen-8gb": ROOT / "configs/overlays/demo-8gb-generation-flow.yaml",
    "r3-gen-8gb-correction": ROOT / "configs/overlays/demo-8gb-edit-flow.yaml",
}


def _flow(name: str, *, flow_overlay: dict[str, Any] | None = None) -> dict[str, Any]:
    """Base 8 GB profile, then the reader overlay, then the flow companion (the recipe order)."""

    document = _composed(name)
    merge_overlay(document, copy.deepcopy(flow_overlay or _load(FLOWS[name])))
    return _admitting(document)


def _admitting(document: dict[str, Any]) -> dict[str, Any]:
    """Labelled test double (C11 e1; decisions 691, 693, 697): the test-only stand-in authority.

    No committed profile lists a polarity authority yet, so the committed composition is refused
    at load (``test_the_committed_flow_is_refused_until_an_authority_is_listed``); the flow tests
    below test the flow companions, so they compose with the stand-in listed. Under the edit
    flow's ``ledger`` judgement the stand-in lists nothing (decision 706), and the ``vlm`` judge
    is refused beside ``merged_vlm.mode on``, so the edit flow has no admitting composition
    (``test_the_edit_flow_with_its_ledger_judgement_admits_no_listed_authority``). The edit-flow
    tests below test its other values, so they load through the labelled renderer reuse stand-in
    (PM ruling R1; it bypasses C11 for that coverage only).
    """

    admitted = with_generation_admission(document)
    if edit_ledger_composition(admitted):
        with_renderer_reuse_stand_in(admitted)
    # Decision 1011: the stand-in's second reader is one more used role; bind it (test-only).
    return bind_used_roles(admitted)


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_the_committed_flow_is_refused_until_an_authority_is_listed(name: str) -> None:
    # Tripwire for the current state, not a goal: it fails (and goes) the day a committed profile
    # lists an approved authority (decision 691 bar).
    with pytest.raises(ValueError, match="can never admit a keyword"):
        RuntimeSettings.model_validate(_flow_unadmitted(name))


def test_the_edit_flow_with_its_ledger_judgement_admits_no_listed_authority() -> None:
    name = "r3-gen-8gb-correction"
    # The shared stand-in lists nothing under ``ledger``, so e1 refuses the composition ...
    unlisted = with_generation_admission(_flow_unadmitted(name))
    assert unlisted["requirement_planner"]["language_fields"]["authority"] == []
    with pytest.raises(ValueError, match="can never admit a keyword"):
        RuntimeSettings.model_validate(unlisted)
    # ... and listing the profile's own local planner identity is refused by decision 706.
    listed = with_generation_admission(_flow_unadmitted(name))
    local = configured_local_planner(listed)
    assert local is not None
    listed["requirement_planner"]["language_fields"]["authority"] = [
        {
            "provider_id": local[0],
            "model": local[1],
            "report_path": "runs/double.json",
            "report_sha256": "0" * 64,
        }
    ]
    with pytest.raises(ValueError, match=EDIT_LEDGER_AUTHORITY_CAUSE):
        RuntimeSettings.model_validate(listed)
    # ... and the ``vlm`` judge, the other admitting edit path, is refused beside the flow's
    # ``merged_vlm.mode on``.
    judged = copy.deepcopy(listed)
    judged["correction"]["references"]["negation_judgement"] = dict(EDIT_JUDGE_STAND_IN)
    with pytest.raises(ValueError, match=r"merged_vlm\.mode on replaces the negation judge"):
        RuntimeSettings.model_validate(judged)


def _flow_unadmitted(name: str) -> dict[str, Any]:
    document = _composed(name)
    merge_overlay(document, copy.deepcopy(_load(FLOWS[name])))
    return document


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_the_flow_companions_are_labelled_registered_fragments(name: str) -> None:
    raw = _load(FLOWS[name])
    text = FLOWS[name].read_text(encoding="utf-8")

    assert "schema_version" not in raw and "profile" not in raw
    assert "decision 655" in text and "R-261" in text
    assert is_partial_overlay(f"configs/overlays/{FLOWS[name].name}")
    # No new paid role, window, budget or model: the companions never touch these blocks.
    assert not {"claude", "vlm", "policy", "requirement_planner", "verification"} & set(raw)


def test_the_generation_flow_turns_generation_enhancement_references_and_merged_vlm_on() -> None:
    bare = RuntimeSettings.model_validate(_base("r3-gen-8gb"))
    settings = RuntimeSettings.model_validate(_flow("r3-gen-8gb"))

    assert bare.generation_pipeline is not None and not bare.generation_pipeline.enabled
    assert bare.merged_vlm is not None and bare.merged_vlm.mode == "off"
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled
    assert pipeline.enhancement.mode == "vlm"
    assert pipeline.retrieval.mode == "auto"
    assert pipeline.retrieval.knowledge is not None
    assert pipeline.retrieval.knowledge.base_url == "http://127.0.0.1:8092"
    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"
    assert settings.knowledge is not None and settings.knowledge.auto_bundle.enabled
    # The reader stays the only paid role and the 8 GB VLM stays the managed local Qwen3.5 2B.
    assert settings.claude is not None and not settings.claude.escalation.enabled
    assert settings.verification.provider_id == "local"
    assert list(settings.verification.attesting_providers) == ["local"]
    assert references_without_store_reader(settings) is False


def test_the_edit_flow_turns_references_and_merged_vlm_on_and_keeps_generation_off() -> None:
    settings = RuntimeSettings.model_validate(_flow("r3-gen-8gb-correction"))

    assert settings.generation_pipeline is not None and not settings.generation_pipeline.enabled
    correction = settings.correction
    assert correction is not None and correction.service.enabled
    assert correction.review.mode == "automatic"
    references = correction.references
    assert references is not None and references.mode == "auto"
    assert references.knowledge is not None
    assert references.knowledge.base_url == "http://127.0.0.1:8092"
    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"
    assert settings.claude is not None and not settings.claude.escalation.enabled
    assert references_without_store_reader(settings) is False


@pytest.mark.parametrize(
    ("name", "drop"),
    [
        ("r3-gen-8gb", ("generation_pipeline", "retrieval", "knowledge")),
        ("r3-gen-8gb-correction", ("correction", "references", "knowledge")),
    ],
)
def test_a_flow_without_its_knowledge_client_is_refused(name: str, drop: tuple[str, ...]) -> None:
    overlay = _load(FLOWS[name])
    node = overlay
    for key in drop[:-1]:
        node = node[key]
    del node[drop[-1]]

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_without_the_service_key_files_is_refused(name: str) -> None:
    overlay = _load(FLOWS[name])
    del overlay["knowledge"]["auto_bundle"]["principals"]

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_the_flow_without_the_reader_overlay_names_the_missing_store_reader(name: str) -> None:
    # Decision 1011: the planner has one backend (no chain with a Claude member), so the merged
    # VLM no longer needs the reader overlay to rewrite a chain. What the companion alone still
    # lacks is the store transfer reader: its references stay without one, which the predicate
    # reports (the reader overlay is what clears it).
    document = _base(name)
    merge_overlay(document, copy.deepcopy(_load(FLOWS[name])))

    settings = RuntimeSettings.model_validate(_admitting(document))

    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"
    assert references_without_store_reader(settings) is True


@pytest.mark.parametrize("name", sorted(FLOWS))
def test_a_flow_value_override_is_carried_through(name: str) -> None:
    overlay = _load(FLOWS[name])
    overlay["merged_vlm"]["mode"] = "off"
    if name == "r3-gen-8gb-correction":
        # The separate planner (180 s) replaces the merged call (155 s) inside the planning gate,
        # which the committed 2595 s holds with nothing to spare.
        with pytest.raises(ValueError, match="needs at least 2620 seconds"):
            RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))
        merge_overlay(
            overlay,
            {
                "correction": {"service": {"planning_timeout_seconds": 2620.0}},
                "scaling": {"drain_deadline_seconds": 2620},
            },
        )

    settings = RuntimeSettings.model_validate(_flow(name, flow_overlay=overlay))

    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "off"
