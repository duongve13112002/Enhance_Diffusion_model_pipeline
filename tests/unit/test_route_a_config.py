"""R3-ROUTE-A-W2 configuration (decision 315, the configuration-audit gate).

Every ``retrieval.concept_selection`` value is a profile value: a missing field is refused, each
has an override and a refusal row, the cross-field rules (window, model, budget, merged step,
cloud policy, SDK retries, deadlines) are refused with their own message, and every committed
profile keeps the block absent so nothing runs. No key is read and no socket is opened.

Invariant under test: the block is valid only when it equals the arm it books into and fits the
job; absent means off; it is never filled by a source default.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_settings import LEGACY_ARM_GRANTS
from image_correction.concept_selection_prompts import (
    CONTEXT_REGISTRY,
    JUDGED_USE_PROMPT_ID,
    SINGLE_NAME_PROMPT_ID,
)
from image_correction.config import (
    GenerationConceptSelectionSettings,
    GenerationRetrievalSettings,
    RuntimeSettings,
)
from image_correction.vlm_provider_ids import PINNED_LEGACY_WINDOWS
from tests.support.cloud_verifier_stack import relative_unverified
from tests.support.generation_polarity import with_generation_admission
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import (
    bind_used_roles,
    move_reference_check_off_cloud_stage,
)
from tests.unit.claude_fixtures import ROOT
from tests.unit.route_a_doubles import OVERLAY, overlay_values
from tests.unit.test_claude_escalation import merged

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAYS = (
    "merged-concepts",
    "claude-haiku-primary-arm",
    "claude-haiku-primary-verifier",
    "route-a-generation",
)
V01 = "concept_select_harness_v01"
V01_SHA = "3b697673f589f55470ea6aa71751fe710b87a0361ef774884a8a65a42cf400ec"
PA = "concept_select_guard_pa_r1"
PA_SHA = "11b3a3061174d70709c34df9eaf457cf6c65b838409a15e6caae658a4fa064c4"
PB = "concept_select_guard_pb_r1"
PB_SHA = "d6ec5644a07e0f9e61b76700da98a83f2569e0fb9424e7fe06f76d6419d722be"
# Unmeasured (decision 446): project-side prompt of the context-aware overlay.
R2 = "concept_select_guard_pc_r2"
R2_SHA = "8a687c30a86298eae4222545b3a79547c42937217aa992862b4f86d5d1ed0fc2"
# The roles a window's profile grants for route A to book into it.
ARM_ROLES = ("merged_vlm_primary", "verification_primary", "concept_select_primary")


def stack(names: tuple[str, ...] = OVERLAYS) -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    for name in names:
        overlay = yaml.safe_load(
            (ROOT / f"configs/overlays/{name}.example.yaml").read_text(encoding="utf-8")
        )
        raw = merged(raw, overlay)
    if "claude-haiku-primary-verifier" in names:
        # The byte-pinned 439 overlay cannot grant sam_concept: the stack runs method B off (G2k).
        raw = relative_unverified(raw)
    # The loader enables the pipeline and picks a generator mode; the overlays leave both alone.
    raw["generation_pipeline"]["enabled"] = True
    raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
        "qualification"
    )
    if raw["generation_pipeline"]["retrieval"]["mode"] == "auto":
        # C11 e1: the byte-frozen route-A overlay selects ``auto`` retrieval and carries no
        # admission settings; this labelled test-only stand-in lets the stack load.
        with_generation_admission(raw)
    # Decision 1011: the byte-frozen overlays move roles to Claude; each used role binds the one
    # backend its fields name (test-only fixture step).
    move_reference_check_off_cloud_stage(raw)
    return bind_used_roles(raw)


def block(raw: dict[str, Any]) -> dict[str, Any]:
    selection = raw["generation_pipeline"]["retrieval"]["concept_selection"]
    assert isinstance(selection, dict)
    return selection


def edited(path: str, value: Any, base: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = copy.deepcopy(base if base is not None else stack())
    node = raw
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    node[leaf] = value
    return raw


def test_the_overlay_stack_loads_with_the_block_the_overlay_declares() -> None:
    settings = RuntimeSettings.model_validate(stack())

    selection = settings.generation_pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    assert selection is not None
    assert selection.model_dump(mode="json") == overlay_values()
    assert (selection.label, selection.window_key, selection.arm_role) == (
        "experimental_claude_route_a",
        "439",
        "concept_select_primary",
    )
    assert (selection.prompt_id, selection.pick_relations) == (
        "concept_select_guard_pc_r1",
        ("same",),
    )
    assert selection.max_calls_per_job == 3


def test_without_the_route_a_overlay_the_stack_has_no_block() -> None:
    raw = stack(OVERLAYS[:-1])
    assert "concept_selection" not in raw["generation_pipeline"]["retrieval"]

    settings = RuntimeSettings.model_validate(raw)

    retrieval = settings.generation_pipeline.retrieval  # type: ignore[union-attr]
    assert retrieval.concept_selection is None
    assert "concept_selection" not in retrieval.model_dump(mode="json")


# --- every leaf: declared, overridable, refused when invalid -----------------------------------

ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    # The label is the evidence class of the provider (one valid value per provider; the
    # provider rows below pair the local one), so the "override" is the overlay value itself and
    # the label-specific refusals are in the tests after this table.
    "label": (
        "experimental_claude_route_a",
        (
            "",
            "Upper",
            "1abc",
            "has space",
            "x" * 65,
            7,
            None,
            "qwen_2b_route_a",  # the label always says experimental
            "experimental_",
            "experimental_Upper",
        ),
    ),
    # Decisions 450, 456: a closed vocabulary of current ids; the ``local`` override also nulls the
    # arm values and names a VLM role (PAIRED). A retired spelling and ``gemini`` (no adapter in
    # this build) are refused.
    "provider_id": (
        "local",
        (
            "",
            "Claude",
            "1claude",
            "claude api",
            "claude-api\uff41",
            7,
            None,
            "claude-other",
            "gpt",
            "claude-api",
            "vlm-role",
            "qwen",
            "gemini",
        ),
    ),
    "model_id": (
        "claude-haiku-5-6",
        ("", "gpt-4", "claude-", "CLAUDE-haiku", "claude-\uff48aiku-5", 7, None),
    ),
    "arm_role": (
        "concept_select_other",
        ("", "Concept", "1role", "a b", "concept_select_primar\uff59", 7, None),
    ),
    "window_key": ("440", ("", "abc", "٣٩", "1234567", "-1", 439, None)),
    # A claude block has no VLM role; the local switch (PAIRED) takes one of the two
    # selection stages; verification and the enhancer are no selection stage.
    "vlm_stage": (
        "planner",
        (
            "",
            "Planner",
            "1planner",
            "a b",
            7,
            "verification",
            "prompt_enhancer",
            "base",
            "planner" + chr(0xFF41),
        ),
    ),
    "prompt_id": (PB, ("", "-x", "has space", "x" * 129, 7, None)),
    "prompt_sha256": (PB_SHA, ("", "0" * 63, "0" * 65, "G" * 64, "A" * 64, 7, None)),
    "pick_relations": (
        ("same", "narrower"),
        (("same", "narrower", "same"), ("narrower",), ("same", "same"), (), "same", 7, None),
    ),
    # ``None`` is no per-job cap (decisions 315, 457): see the null test below, not a refusal.
    "max_calls_per_job": (7, (0, -1, 1.5, "3", True, 2**63)),
    # No source ceiling (decision 315, A4): see the above-the-old-cap test below.
    "max_reason_characters": (50, (0, -1, 1.5, "200", None)),
    "max_pool_candidates": (64, (0, -1, 257, 1.5, "32", None)),
    "call_timeout_seconds": (30.0, (0.0, -1.0, float("inf"), float("nan"), "60", None)),
    "pool_timeout_seconds": (45.0, (0.0, -1.0, float("inf"), float("nan"), "90", None)),
    # The overlay's ``pool_timeout_seconds`` is 105.0: an interval that long never asks again.
    "pool_retry_interval_seconds": (
        2.5,
        (0.0, -1.0, 105.0, 200.0, float("inf"), float("nan"), "5", None),
    ),
    # Decision 1075: a wait no longer than one pool request (105.0) never waits for a build.
    "catalogue_wait_seconds": (
        300.0,
        (0.0, -1.0, 105.0, float("inf"), float("nan"), "900", True, None),
    ),
    # No source ceiling (decision 315): the job deadline is the only upper bound, see
    # ``test_the_stage_deadline_has_no_source_ceiling_only_the_job_deadline``.
    "stage_seconds": (900, (0, -1, 1.5, "600", None, True, float("inf"), float("nan"))),
    # No source ceiling (4E G01, decision 315): above the old 268_435_456 is valid, see
    # ``tests/unit/test_4e_g01_config_limits.py``.
    "max_pool_response_bytes": (2_048, (0, 1_023, 1.5, "1", None)),
    # Decision 446: closed vocabularies (what the stage implements) and bounded numbers.
    "order_policy": ("score_desc", ("", "random", "SCORE_DESC", "score-desc", 7, None)),
    "context_mode": ("keyword_sentence", ("", "sentence", "NONE", "keyword", 7, None)),
    "context_max_characters": (80, (0, -1, 1.5, "400", True, None)),
    "missing_context": ("skip", ("", "drop", "Skip", "keyword", 7, None)),
    "pool_concurrency": (4, (0, -1, 1.5, "1", True, None)),
    "reply_excerpt_bytes": (64, (-1, 1.5, "512", True, None)),
}


LOCAL = {"arm_role": None, "window_key": None, "label": "experimental_local_route_a"}
PAIRED: dict[str, dict[str, Any]] = {
    "provider_id": {**LOCAL, "vlm_stage": "planner"},
    "vlm_stage": {**LOCAL, "provider_id": "local"},
    "prompt_id": {"prompt_sha256": PB_SHA},
    "prompt_sha256": {"prompt_id": PB},
    # A sentence is sent only to a prompt that defines it.
    "context_mode": {"prompt_id": R2, "prompt_sha256": R2_SHA},
}


def test_every_active_field_has_an_override_and_refusal_row() -> None:
    assert set(ROWS) | {"batch"} == set(GenerationConceptSelectionSettings.model_fields)
    assert overlay_values()["batch"] is None


@pytest.mark.parametrize("field", sorted(GenerationConceptSelectionSettings.model_fields))
def test_a_missing_field_is_refused_never_defaulted(field: str) -> None:
    values = overlay_values()
    del values[field]

    message = (
        "missing required setting: batch" if field == "batch" else "must declare every setting"
    )
    with pytest.raises(ValidationError, match=message):
        GenerationConceptSelectionSettings.model_validate(values)


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        GenerationConceptSelectionSettings.model_validate({**overlay_values(), "extra": 1})


@pytest.mark.parametrize("value", [0, 1])
def test_a_stale_repair_count_is_refused_since_the_stage_has_no_repair_call(value: int) -> None:
    # c13le fix 1 (ruling S9): the stage implements no repair call, so the block declares no
    # repair count; a profile still carrying the retired key fails to load, even with 0.
    assert "repair_attempts" not in GenerationConceptSelectionSettings.model_fields
    with pytest.raises(ValidationError, match="repair_attempts"):
        GenerationConceptSelectionSettings.model_validate(
            {**overlay_values(), "repair_attempts": value}
        )


@pytest.mark.parametrize("field", sorted(ROWS))
def test_a_value_overrides_the_overlay_and_an_invalid_one_is_refused(field: str) -> None:
    override, invalid = ROWS[field]
    values = overlay_values()

    # The id and its digest are one unit: the other half is held at the coherent pb_r1 value.
    extra = PAIRED.get(field, {})
    configured = GenerationConceptSelectionSettings.model_validate(
        {**values, field: override, **extra}
    )
    assert getattr(configured, field) == override
    for value in invalid:
        with pytest.raises(ValidationError):
            GenerationConceptSelectionSettings.model_validate({**values, field: value, **extra})


def test_a_null_job_cap_is_unlimited_and_the_stage_deadline_holds_one_call_per_keyword() -> None:
    values = {**overlay_values(), "max_calls_per_job": None}

    configured = GenerationConceptSelectionSettings.model_validate(values)

    assert configured.max_calls_per_job is None
    # In the runtime profile an unlimited stage cap needs an unlimited job budget (null fits only
    # under null) and a stage deadline for ``max_keywords`` one-call keywords.
    raw = edited("generation_pipeline.retrieval.concept_selection.max_calls_per_job", None)
    # 4 keywords: the 900 s catalogue wait, 4 pool requests of 105 s and 4 one-call keywords of 60 s
    # are 1560 s.
    raw = edited("generation_pipeline.retrieval.concept_selection.stage_seconds", 1560, raw)
    with pytest.raises(ValidationError, match="cannot hold the merged call"):
        RuntimeSettings.model_validate(raw)
    raw = edited("claude.escalation.budget.max_calls_per_job", None, raw)
    raw = edited("claude.escalation.budget.max_calls_per_day", None, raw)
    raw = edited("claude.escalation.budget.max_calls_per_key_per_day", None, raw)
    assert RuntimeSettings.model_validate(raw).generation_pipeline is not None
    short = edited("generation_pipeline.retrieval.concept_selection.stage_seconds", 1559, raw)
    with pytest.raises(ValidationError, match="stage_seconds"):
        RuntimeSettings.model_validate(short)


LOCAL_VALUES = {**LOCAL, "provider_id": "local", "vlm_stage": "planner"}


@pytest.mark.parametrize(
    ("values", "match"),
    [
        pytest.param(
            {"label": "experimental_local_route_a"},
            "experimental_claude_route_a for provider claude",
            id="claude-with-the-local-label",
        ),
        pytest.param(
            {"label": "experimental_arm_two"}, "label must be", id="claude-with-another-label"
        ),
        pytest.param(
            {**LOCAL_VALUES, "label": "experimental_claude_route_a"},
            "experimental_local_route_a for provider local",
            id="local-with-the-claude-label",
        ),
        pytest.param(
            {**LOCAL_VALUES, "label": "experimental_arm_two"}, "label must be", id="local-other"
        ),
    ],
)
def test_the_label_must_be_the_evidence_class_of_the_provider(
    values: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValidationError, match=match):
        GenerationConceptSelectionSettings.model_validate({**overlay_values(), **values})

    local = GenerationConceptSelectionSettings.model_validate({**overlay_values(), **LOCAL_VALUES})
    assert local.label == "experimental_local_route_a"


@pytest.mark.parametrize(
    ("prompt_id", "digest", "relations"),
    [
        pytest.param(V01, V01_SHA, (), id="v01"),
        pytest.param(PA, PA_SHA, (), id="pa"),
        pytest.param(PB, PB_SHA, ("same",), id="pb-same"),
        pytest.param(PB, PB_SHA, ("same", "narrower"), id="pb-both"),
    ],
)
def test_prompt_v01_and_the_other_registered_prompts_stay_switchable_by_profile(
    prompt_id: str, digest: str, relations: tuple[str, ...]
) -> None:
    configured = GenerationConceptSelectionSettings.model_validate(
        {
            **overlay_values(),
            "prompt_id": prompt_id,
            "prompt_sha256": digest,
            "pick_relations": relations,
        }
    )

    assert (configured.prompt_id, configured.prompt_sha256) == (prompt_id, digest)
    assert configured.pick_relations == relations


@pytest.mark.parametrize(
    ("prompt_id", "digest", "relations"),
    [
        pytest.param("concept_select_guard_pc_r1", V01_SHA, ("same",), id="sha-of-another-prompt"),
        pytest.param(V01, "0" * 64, ("same",), id="unregistered-sha"),
        pytest.param("concept_select_unknown", V01_SHA, ("same",), id="unregistered-id"),
        pytest.param(V01, V01_SHA, ("same",), id="picks-prompt-with-relations"),
        pytest.param("concept_select_guard_pc_r1", None, ("narrower",), id="narrower-alone"),
        pytest.param("concept_select_guard_pc_r1", None, (), id="no-relation"),
        pytest.param("concept_select_guard_pc_r1", None, ("same", "same"), id="duplicate"),
    ],
)
def test_a_prompt_the_registry_does_not_hold_with_that_digest_and_relations_is_refused(
    prompt_id: str, digest: str | None, relations: tuple[str, ...]
) -> None:
    values = {**overlay_values(), "prompt_id": prompt_id, "pick_relations": relations}
    if digest is not None:
        values["prompt_sha256"] = digest

    with pytest.raises(ValidationError, match="concept_selection"):
        GenerationConceptSelectionSettings.model_validate(values)


def test_a_sentence_is_refused_for_a_prompt_that_does_not_define_it() -> None:
    with pytest.raises(ValidationError, match="defines it"):
        GenerationConceptSelectionSettings.model_validate(
            {**overlay_values(), "context_mode": "keyword_sentence"}
        )
    # The unchanged pc_r1 prompt with no sentence is run 439's behaviour and stays valid.
    assert (
        GenerationConceptSelectionSettings.model_validate(overlay_values()).context_mode == "none"
    )


@pytest.mark.parametrize("prompt_id", [SINGLE_NAME_PROMPT_ID, JUDGED_USE_PROMPT_ID])
def test_single_name_prompt_is_an_opt_in_context_profile_choice(prompt_id: str) -> None:
    prompt = CONTEXT_REGISTRY[prompt_id]
    values = {
        **overlay_values(),
        "prompt_id": prompt.prompt_id,
        "prompt_sha256": prompt.sha256,
        "pick_relations": ("same",),
        "context_mode": "keyword_sentence",
    }
    settings = GenerationConceptSelectionSettings.model_validate(values)
    assert settings.prompt_id == prompt.prompt_id
    assert settings.context_mode == "keyword_sentence"
    assert prompt.marks_occurrence == (prompt_id == JUDGED_USE_PROMPT_ID)
    for key in ("prompt_id", "prompt_sha256", "pick_relations"):
        with pytest.raises(ValidationError):
            GenerationConceptSelectionSettings.model_validate(
                {name: value for name, value in values.items() if name != key}
            )
    with pytest.raises(ValidationError, match="pinned digest"):
        GenerationConceptSelectionSettings.model_validate({**values, "prompt_sha256": R2_SHA})
    with pytest.raises(ValidationError, match="pick relations"):
        GenerationConceptSelectionSettings.model_validate(
            {**values, "pick_relations": ("broader",)}
        )


def test_the_context_overlay_changes_only_the_context_values_of_the_main_overlay() -> None:
    base = block(stack())
    context = block(stack((*OVERLAYS, "route-a-generation-context")))

    changed = {key for key in base if base[key] != context[key]}
    assert changed == {
        "prompt_id",
        "prompt_sha256",
        "order_policy",
        "context_mode",
        "reply_excerpt_bytes",
    }
    # Decision 452: the rerun overlay reads up to 16 KiB of an invalid reply; run 439 kept 512.
    assert (base["reply_excerpt_bytes"], context["reply_excerpt_bytes"]) == (512, 16384)
    assert (context["order_policy"], context["context_mode"]) == ("score_desc", "keyword_sentence")
    assert (context["missing_context"], context["pool_concurrency"]) == ("keyword_only", 1)
    assert (context["prompt_id"], context["prompt_sha256"]) == (R2, R2_SHA)
    # The window, the model and the cap are the main overlay's (no new grant).
    assert all(context[key] == base[key] for key in ("window_key", "model_id", "max_calls_per_job"))
    settings = RuntimeSettings.model_validate(stack((*OVERLAYS, "route-a-generation-context")))
    selection = settings.generation_pipeline.retrieval.concept_selection  # type: ignore[union-attr]
    assert selection is not None and selection.context_mode == "keyword_sentence"


def test_the_main_overlay_keeps_run_439s_behaviour() -> None:
    values = block(stack())

    assert (values["order_policy"], values["context_mode"]) == ("planner_order", "none")
    assert values["prompt_id"] == "concept_select_guard_pc_r1"


@pytest.mark.parametrize(
    ("concurrency", "stage_seconds", "valid"),
    [
        # Each holds the 900 s catalogue wait once, whatever the number of rounds.
        pytest.param(1, 1500, True, id="sequential-exact"),
        pytest.param(1, 1499, False, id="sequential-short"),
        pytest.param(2, 1290, True, id="two-rounds-of-two"),
        pytest.param(2, 1289, False, id="two-rounds-short"),
        pytest.param(4, 1185, True, id="one-round"),
        pytest.param(4, 1184, False, id="one-round-short"),
    ],
)
def test_the_stage_deadline_holds_the_pool_rounds_of_the_profile_concurrency(
    concurrency: int, stage_seconds: int, valid: bool
) -> None:
    raw = stack()
    raw["generation_pipeline"]["retrieval"]["max_keywords"] = 4
    selection = block(raw)
    selection["pool_concurrency"] = concurrency
    selection["stage_seconds"] = stage_seconds

    if valid:
        RuntimeSettings.model_validate(raw)
    else:
        with pytest.raises(ValidationError, match="stage_seconds"):
            RuntimeSettings.model_validate(raw)


# --- the cross-field rules ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        pytest.param(
            "generation_pipeline.retrieval.concept_selection.window_key",
            "440",
            "must equal the Claude arm",
            id="window",
        ),
        pytest.param(
            "generation_pipeline.retrieval.concept_selection.model_id",
            "claude-haiku-5-6",
            "must equal the Claude arm",
            id="model",
        ),
        pytest.param(
            "generation_pipeline.retrieval.concept_selection.arm_role",
            "merged_vlm_primary",
            "must equal the Claude arm",
            id="role",
        ),
        pytest.param(
            "generation_pipeline.retrieval.concept_selection.provider_id",
            "claude-other",
            "provider_id must be one of",
            id="provider",
        ),
        pytest.param("claude.sdk_max_retries", 1, "sdk_max_retries must be 0", id="sdk-retries"),
        pytest.param("policy.allow_cloud", False, "allow_cloud", id="cloud-policy"),
        pytest.param("merged_vlm.mode", "off", "merged_vlm", id="merged-step-off"),
        pytest.param("claude.enabled", False, "claude", id="claude-off"),
        pytest.param(
            "claude.escalation.budget.max_calls_per_job",
            4,
            "cannot hold the merged call",
            id="job-budget",
        ),
    ],
)
def test_a_block_that_does_not_match_the_arm_it_books_into_is_refused(
    path: str, value: Any, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(edited(path, value))


@pytest.mark.parametrize("decision", ["439", "451", "999"])
def test_route_a_books_into_the_window_the_profile_declares(decision: str) -> None:
    # Decisions 315, 457: no source table says which decision may host route A; the profile
    # declares one window and the stage must name that same window.
    raw = edited("claude.escalation.primary_vlm_arm.authorizing_decision", decision)
    raw = edited("claude.escalation.primary_vlm_arm.max_window_calls", 60, raw)
    # A pre-registered window's grants are fixed (439 also grants the reference verifier's role).
    roles = list(LEGACY_ARM_GRANTS.get(decision, ARM_ROLES))
    raw = edited("claude.escalation.primary_vlm_arm.granted_roles", roles, raw)
    raw = edited("generation_pipeline.retrieval.concept_selection.window_key", decision, raw)
    if decision not in PINNED_LEGACY_WINDOWS:
        # The frozen overlays spell ``claude-api``; only a pinned window may carry it (decision
        # 456), so a new window writes the current id (MERGE-VLMN).
        raw = edited("verification.provider_id", "claude", raw)
        raw = edited("generation_pipeline.retrieval.concept_selection.provider_id", "claude", raw)
        # A new window places with the arm model, so the listed placement verifier must be another
        # one (decisions 502, 526); only the four pinned windows keep the shipped Haiku listing.
        raw = edited(
            "correction.review.automatic_add.post_edit_verification.verifiers",
            [{"provider_id": "local", "model_id": "qwen35-2b"}],
            raw,
        )

    configured = RuntimeSettings.model_validate(raw)

    assert configured.claude is not None
    arm = configured.claude.escalation.primary_vlm_arm
    assert (arm.authorizing_decision, arm.max_window_calls) == (decision, 60)
    assert arm.grants("concept_select_primary")


@pytest.mark.parametrize("decision", ["412", "429"])
def test_route_a_is_refused_in_a_window_whose_profile_does_not_grant_it(decision: str) -> None:
    # The legacy grants of windows 412 and 429 are the merged call and the verification (item 4 of
    # the fix round): route A needs ``concept_select_primary`` in the profile's ``granted_roles``.
    raw = edited("claude.escalation.primary_vlm_arm.authorizing_decision", decision)
    raw = edited("claude.escalation.primary_vlm_arm.max_window_calls", 60, raw)
    raw = edited("claude.escalation.primary_vlm_arm.granted_roles", None, raw)
    raw = edited("generation_pipeline.retrieval.concept_selection.window_key", decision, raw)

    with pytest.raises(ValidationError, match="primary Haiku VLM arm"):
        RuntimeSettings.model_validate(raw)


def test_route_a_in_another_window_than_the_declared_one_is_refused() -> None:
    raw = edited("generation_pipeline.retrieval.concept_selection.window_key", "999")

    with pytest.raises(ValidationError, match="window_key"):
        RuntimeSettings.model_validate(raw)


def test_the_arm_role_switch_off_refuses_the_block() -> None:
    raw = stack()
    raw["claude"]["escalation"]["roles"]["merged_vlm_primary"] = {"enabled": False}

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_job_budget_may_be_exactly_the_calls_the_job_can_make() -> None:
    # merged call + its repair + the three route-A calls = 5 (the verifier calls are the
    # verifier overlay's own rows and are counted by its own rule).
    raw = stack()
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 8

    RuntimeSettings.model_validate(raw)

    with pytest.raises(ValidationError, match="cannot hold the merged call"):
        RuntimeSettings.model_validate(edited("claude.escalation.budget.max_calls_per_job", 4, raw))


def test_the_stage_must_hold_its_worst_case_inside_stage_seconds() -> None:
    raw = stack()
    base = block(raw)
    worst = (
        base["catalogue_wait_seconds"]
        + 4 * base["pool_timeout_seconds"]
        + 3 * base["call_timeout_seconds"]
    )
    assert base["stage_seconds"] >= worst

    # The frozen overlay still spells ``claude-api``; this builds the lower-level settings class
    # directly (no loader), which takes the current id.
    edited_block = {**base, "provider_id": "claude", "stage_seconds": int(worst) - 1}
    with pytest.raises(ValidationError, match="stage_seconds cannot hold"):
        GenerationRetrievalSettings.model_validate(
            {
                **raw["generation_pipeline"]["retrieval"],
                "concept_selection": edited_block,
            }
        )


def test_the_stage_counts_against_the_job_deadline() -> None:
    raw = stack()
    deadlines = raw["generation_pipeline"]["deadlines"]
    used = sum(
        deadlines[key]
        for key in (
            "planning_seconds",
            "retrieval_seconds",
            "enhancement_seconds",
            "generation_seconds",
            "verification_seconds",
        )
    )
    verification = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    if verification["mode"] != "off":
        used += verification["timeout_seconds"]
    total = used + block(raw)["stage_seconds"]
    assert total <= deadlines["job_seconds"]

    RuntimeSettings.model_validate(edited("generation_pipeline.deadlines.job_seconds", total, raw))
    with pytest.raises(ValidationError, match="job_seconds"):
        RuntimeSettings.model_validate(
            edited("generation_pipeline.deadlines.job_seconds", total - 1, raw)
        )


def test_the_reason_length_has_no_source_ceiling() -> None:
    above_the_old_ceiling = 65_537
    assert (
        GenerationConceptSelectionSettings.model_validate(
            {**overlay_values(), "max_reason_characters": above_the_old_ceiling}
        ).max_reason_characters
        == above_the_old_ceiling
    )


def test_the_stage_deadline_has_no_source_ceiling_only_the_job_deadline() -> None:
    above_the_old_ceiling = 86_401 * 3
    assert GenerationConceptSelectionSettings.model_validate(
        {**overlay_values(), "stage_seconds": above_the_old_ceiling}
    ).stage_seconds == (above_the_old_ceiling)

    raw = stack()
    deadlines = raw["generation_pipeline"]["deadlines"]
    verification = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    others = sum(
        deadlines[key]
        for key in (
            "planning_seconds",
            "retrieval_seconds",
            "enhancement_seconds",
            "generation_seconds",
            "verification_seconds",
        )
    ) + (0 if verification["mode"] == "off" else verification["timeout_seconds"])
    raw = edited(
        "generation_pipeline.retrieval.concept_selection.stage_seconds", above_the_old_ceiling, raw
    )
    with pytest.raises(ValidationError, match="cannot exceed generation_pipeline job_seconds"):
        RuntimeSettings.model_validate(raw)
    fits = edited("generation_pipeline.deadlines.job_seconds", others + above_the_old_ceiling, raw)
    assert RuntimeSettings.model_validate(fits).generation_pipeline is not None


def test_retrieval_off_cannot_claim_the_block() -> None:
    raw = stack()
    retrieval = raw["generation_pipeline"]["retrieval"]
    retrieval["mode"] = "off"
    retrieval["knowledge"] = None

    with pytest.raises(ValidationError, match="mode off cannot claim concept_selection"):
        RuntimeSettings.model_validate(raw)


def test_retrieval_auto_without_the_knowledge_client_is_refused() -> None:
    raw = stack()
    raw["generation_pipeline"]["retrieval"]["knowledge"] = None

    with pytest.raises(ValidationError, match="knowledge client"):
        RuntimeSettings.model_validate(raw)


# --- the committed profiles ---------------------------------------------------------------------


def test_only_the_reviewed_profiles_and_overlays_declare_the_block() -> None:
    declared: list[str] = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        text = path.read_text(encoding="utf-8")
        if "concept_selection" in text:
            declared.append(path.relative_to(ROOT).as_posix())
            continue
        raw = yaml.safe_load(text)
        pipeline = raw.get("generation_pipeline") if isinstance(raw, dict) else None
        if isinstance(pipeline, dict) and isinstance(pipeline.get("retrieval"), dict):
            assert "concept_selection" not in pipeline["retrieval"], path

    assert declared == [
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/overlays/openai-vlm.example.yaml",
        "configs/overlays/route-a-generation-context.example.yaml",
        "configs/overlays/route-a-generation.example.yaml",
        "configs/overlays/route-a-local-vlm.example.yaml",
        "configs/overlays/route-a-measurement.example.yaml",
        # The Vast flow's route A on the local 27B VLM (T-F4, decisions 446, 455, 489).
        "configs/overlays/vast-route-a-local.yaml",
    ]
    assert OVERLAY.relative_to(ROOT).as_posix() == declared[4]
    for relative in declared[:2]:
        raw = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
        settings = RuntimeSettings.model_validate(raw)
        assert settings.generation_pipeline is not None
        retrieval = settings.generation_pipeline.retrieval
        assert retrieval.catalogue_required and retrieval.concept_selection is not None


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_a_committed_profile_validates_with_the_block_absent(name: str) -> None:
    raw = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))

    settings = RuntimeSettings.model_validate(raw)

    pipeline = settings.generation_pipeline
    assert pipeline is None or pipeline.retrieval.concept_selection is None


def test_the_worst_case_call_table_fits_the_job_cap_and_thirteen_jobs_fit_the_window() -> None:
    settings = RuntimeSettings.model_validate(stack())
    claude, pipeline = settings.claude, settings.generation_pipeline
    assert claude is not None and pipeline is not None
    selection = pipeline.retrieval.concept_selection
    assert selection is not None
    assert selection.max_calls_per_job is not None
    arm = claude.escalation.primary_vlm_arm
    per_job = (
        selection.max_calls_per_job  # route A picks
        + 1
        + (arm.repair_attempts or 0)  # the merged call and its repair
        + pipeline.n.default  # one verification per candidate
    )

    cap = claude.escalation.budget.max_calls_per_job
    assert cap is not None and per_job <= cap
    assert 13 * cap <= 104 <= (arm.max_window_calls or 0)
