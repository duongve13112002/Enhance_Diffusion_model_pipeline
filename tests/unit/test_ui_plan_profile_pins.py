"""Current CPU profile identities and a two-leaf reversal to batch 458b7a83."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import load_runtime_settings, runtime_settings_identity_payload
from tests.support.profile_identity_history import (
    restore_pre_929_930_count_leaves,
    restore_pre_936_reread_leaves,
    restore_pre_945_second_look,
    restore_pre_1011_planner_backend,
    restore_pre_1071_caller_limit,
    restore_pre_1090_enhancer_prompt_ids,
    restore_pre_3644d8c7_bundle_bound,
    restore_pre_b1fix_capture_leaves,
    restore_pre_c13le_concept_repair,
    restore_pre_coldstart_deadlines,
    restore_pre_cqual_rate,
    restore_pre_harness1_missed_samples,
    restore_pre_n7gen1_prompt_contract,
    restore_pre_plretry_fresh_leaf,
    restore_pre_poolfix_retry_leaves,
    restore_pre_retfix_pool_timeout,
    restore_pre_v16_planner_settings,
)
from tests.unit.test_call_limit_null import STACKS
from tests.unit.test_vlm_provider_neutral import COMPOSITIONS, composition

ROOT = Path(__file__).resolve().parents[2]
PINS = json.loads((ROOT / "tests/fixtures/ui_plan_config_pins.json").read_bytes())


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@pytest.mark.parametrize(
    ("group", "name"),
    [(group, name) for group, pins in PINS.items() for name in pins],
)
def test_two_verdict_caps_move_only_the_current_profile_identity(group: str, name: str) -> None:
    if group == "profiles":
        settings = load_runtime_settings(name, ROOT).settings
    elif group == "stacks":
        settings = STACKS[name]()
    else:
        settings = composition(name)
    # Decision 1011 replaced the planner chain, Gemini fallback and planner switches with the two
    # backend blocks; these pins name the earlier spelling.
    payload = restore_pre_1011_planner_backend(runtime_settings_identity_payload(settings))
    # n7gen1 merged the per-family prompt contract keys; these pins name the earlier spelling.
    payload = restore_pre_n7gen1_prompt_contract(payload)
    # Decision 1090 selected the V04 enhancer templates; these pins carry V02 (values checked).
    restore_pre_1090_enhancer_prompt_ids(payload)
    # This table predates trusted entity-span rows and the explicit planner revision and route.
    assert payload["generation_pipeline"]["retrieval"].pop("entity_span_rows") is True
    restore_pre_v16_planner_settings(payload)
    # It also predates the three required leaves of decisions 929 and 930 (values checked).
    restore_pre_929_930_count_leaves(payload)
    # And the two opt-in leaves b1fix added (both committed off; values checked).
    restore_pre_b1fix_capture_leaves(payload)
    # And decision 945's second-look block (committed off; value checked).
    restore_pre_945_second_look(payload)
    # And the HARNESS-1 limit of missed resource samples (committed 0; value checked).
    restore_pre_harness1_missed_samples(payload)
    # Decision 1071 raised the route-a-generation caller limit 90.0 -> 105.0; both pins predate it.
    # Not for the profiles group, whose 8 GB bases carried 105.0 before.
    if group != "profiles":
        restore_pre_1071_caller_limit(payload)
    # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
    restore_pre_coldstart_deadlines(payload)
    # poolfix added the caller's retry interval to every route-A block (committed value checked).
    restore_pre_poolfix_retry_leaves(payload)
    # The pinned profiles predate decision 1200's explicit generation mask delivery policy.
    images = payload["generation_pipeline"].get("request_images")
    if images is not None:
        assert images.pop("outside_user_mask_change") == "deliver_unverified"
    prior, current = PINS[group][name]
    assert _digest(payload) == current
    # ``current`` carries the cqual-fix rate and the decision-936 reader re-read counts, both
    # required leaves ``prior`` predates (committed values checked).
    restore_pre_cqual_rate(payload)
    restore_pre_936_reread_leaves(payload)
    # plretry added the required ``max_fresh_attempts_after_unusable_reply`` (committed 0) to every
    # profile with a Claude planner role; ``current`` carries it and ``prior`` predates it.
    restore_pre_plretry_fresh_leaf(payload)
    # retfix raised the route-A client ``pool_timeout_seconds`` 65.0 -> 105.0 in the two 8 GB
    # profiles (the knowledge pool deadline rose 60.0 -> 100.0); ``current`` carries it and
    # ``prior`` predates it.
    restore_pre_retfix_pool_timeout(payload)
    # 3644d8c7 (STATUS.md 2026-12-08, PM decision pending user review) raised the auto-bundle
    # client bound of the route-a-generation overlay 1 MiB -> 8 MiB; ``current`` carries it and
    # ``prior`` (batch 458b7a83) predates it. The six entries that include that overlay move.
    restore_pre_3644d8c7_bundle_bound(payload)
    # c13le fix 1 (ruling S9, PM decision pending user review) deleted the concept-selection
    # ``repair_attempts`` pin (always 0); ``current`` lacks it, ``prior`` carries it. Only the
    # entries with a route-A block move.
    restore_pre_c13le_concept_repair(payload)
    admission = payload["generation_pipeline"]["admission"]
    assert admission.pop("verdict_reason_characters") == 1024
    assert admission.pop("verdict_rows_bytes") == 131_072
    assert _digest(payload) == prior != current


def test_the_pins_cover_the_current_stacks_and_compositions() -> None:
    assert set(PINS["stacks"]) == set(STACKS)
    assert set(PINS["compositions"]) == set(COMPOSITIONS)
