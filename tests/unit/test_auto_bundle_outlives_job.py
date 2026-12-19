"""R3-BUNDLE-TTL: an auto-reference bundle must outlive the job deadline its horizon uses.

Allocation drops the whole set when ``bundle.expires_at <= horizon`` and the horizon is at most the
job start plus the protected job deadline. A profile whose ``knowledge.auto_bundle`` lifetimes
(``max_age_seconds``, ``min_rights_validity_seconds``) do not reach that deadline plus
``deadline_margin_seconds`` therefore loses every matched set although the rights never expire
(diagnosis A of the refpath diag). The rule lives in ``RuntimeSettings``; the runtime horizon
check is untouched and only names its cause (``dropped_bundle_ttl_insufficient`` against
``dropped_rights_expiring``).

Test kinds (review F-06):

* **A. Validator tests** load a resolved profile and fail without the change.
* **B. Tracked-profile sweeps** read the committed YAML and fail without the change.
* **C. Runtime-double regression guards** drive the allocators with labelled doubles; the
  boundary tests pass on the old allocator too and pin the horizon check, and the cause tests
  (``bundle_lapse``, outcome codes) fail without the change. None is live evidence.
"""

from __future__ import annotations

import copy
from datetime import timedelta
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import EditOperationKind
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.knowledge_auto_bundles import bundle_lapse
from image_correction.references import RightsDecision
from tests.config_factories import generation_correction_payload
from tests.support.generation_polarity import with_edit_judge
from tests.support.partial_off import without_partial_results
from tests.unit.auto_reference_doubles import NOW, Ref, build_bundle, plan_double
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    keywords_for,
    material_for,
)
from tests.unit.test_auto_reference_config import _client, _references
from tests.unit.test_auto_references import (
    ENTITIES,
    _covered,
    _evidence,
    _material,
    _outcomes,
)
from tests.unit.test_auto_references import (
    _allocate as correction_allocate,
)
from tests.unit.test_generation_retrieval_config import (
    PROFILES_WITH_KNOWLEDGE,
    ROOT,
    _combined_payload,
)

KEY = ".secrets/generation-retrieval.key"
GENERATION_KEY = "generation_pipeline.deadlines.job_seconds"
CORRECTION_KEY = "correction.service.job_timeout_seconds"
CHAINED_KEY = f"{GENERATION_KEY} + {CORRECTION_KEY}"
LIFETIMES = ("max_age_seconds", "min_rights_validity_seconds")
CAUSE_CODE = {
    "max_age_seconds": "dropped_bundle_ttl_insufficient",
    "min_rights_validity_seconds": "dropped_rights_expiring",
}
EXPIRY_SAFETY_MARGIN = "correction.references.expiry_safety_margin_seconds"


def _payload(*, chained: bool = False) -> dict[str, Any]:
    """A combined profile with the auto bundle enabled, generation and correction present."""

    payload = _combined_payload(generation_key=KEY)
    assert payload["correction"] is not None and payload["generation_pipeline"] is not None
    if chained:
        payload["generation_pipeline"]["correction"] = generation_correction_payload(
            mode="after_generation", provider_profile_id="profile-1"
        )
    return payload


def _deadlines(payload: dict[str, Any]) -> tuple[int, float]:
    return (
        payload["generation_pipeline"]["deadlines"]["job_seconds"],
        payload["correction"]["service"]["job_timeout_seconds"],
    )


def _only_correction(payload: dict[str, Any]) -> dict[str, Any]:
    payload["generation_pipeline"] = None
    return payload


def _only_generation(payload: dict[str, Any]) -> dict[str, Any]:
    payload["correction"] = None
    without_partial_results(payload)
    return payload


def _with(payload: dict[str, Any], **auto: int) -> dict[str, Any]:
    payload = copy.deepcopy(payload)
    payload["knowledge"]["auto_bundle"].update(auto)
    return payload


def _both_lifetimes(payload: dict[str, Any], value: int) -> dict[str, Any]:
    return _with(payload, max_age_seconds=value, min_rights_validity_seconds=value)


def _required(payload: dict[str, Any]) -> int:
    """The independent expectation: protected deadline plus the profile's margin."""

    generation = payload["generation_pipeline"]
    correction = payload["correction"]
    deadlines: list[float] = []
    if generation is not None:
        chained = correction is not None and generation["correction"]["mode"] == "after_generation"
        deadlines.append(
            generation["deadlines"]["job_seconds"]
            + (correction["service"]["job_timeout_seconds"] if chained else 0)
        )
    if correction is not None:
        deadlines.append(correction["service"]["job_timeout_seconds"])
    assert deadlines
    margin = payload["knowledge"]["auto_bundle"]["deadline_margin_seconds"]
    required = max(deadlines) + margin
    assert float(int(required)) == required  # whole seconds, so the integer boundary is exact
    return int(required)


# A. Validator tests.


def test_the_combined_fixture_has_both_deadlines_apart() -> None:
    generation, correction = _deadlines(_payload())
    assert correction < generation


@pytest.mark.parametrize("field", LIFETIMES)
@pytest.mark.parametrize(
    ("shape", "key"),
    [
        (lambda payload: payload, GENERATION_KEY),
        (_only_generation, GENERATION_KEY),
        (_only_correction, CORRECTION_KEY),
    ],
    ids=["both-sections", "generation-only", "correction-only"],
)
def test_a_lifetime_below_deadline_plus_margin_is_refused_and_exactly_at_it_is_accepted(
    shape: Any, key: str, field: str
) -> None:
    payload = shape(_payload())
    deadline = int(
        payload["generation_pipeline"]["deadlines"]["job_seconds"]
        if key == GENERATION_KEY
        else payload["correction"]["service"]["job_timeout_seconds"]
    )
    margin = payload["knowledge"]["auto_bundle"]["deadline_margin_seconds"]
    required = _required(payload)
    assert required == deadline + margin and margin >= 1
    # The deadline itself is refused too: the runtime drop is ``expires_at <= horizon``.
    for refused in (deadline - 1, deadline, required - 1):
        with pytest.raises(ValidationError) as error:
            RuntimeSettings.model_validate(_with(payload, **{field: refused}))
        text = str(error.value)
        assert f"knowledge.auto_bundle.{field} ({refused})" in text and key in text
        assert f"({deadline:g})" in text and f"deadline_margin_seconds ({margin})" in text
        assert f"= {required}" in text and CAUSE_CODE[field] in text
    accepted = RuntimeSettings.model_validate(_with(payload, **{field: required}))
    assert accepted.knowledge is not None
    assert getattr(accepted.knowledge.auto_bundle, field) == required


def test_the_stricter_of_the_two_deadlines_decides() -> None:
    payload = _payload()
    generation, correction = _deadlines(payload)
    margin = payload["knowledge"]["auto_bundle"]["deadline_margin_seconds"]
    assert correction < generation
    # Above the correction deadline but short of the generation deadline: generation refuses.
    short = _both_lifetimes(payload, int(correction) + margin)
    with pytest.raises(ValidationError, match=r"generation_pipeline\.deadlines\.job_seconds"):
        RuntimeSettings.model_validate(short)
    # Raise the correction deadline above the generation deadline: correction refuses.
    longer = copy.deepcopy(payload)
    longer["correction"]["service"]["job_timeout_seconds"] = float(generation + 100)
    with pytest.raises(ValidationError, match=r"correction\.service\.job_timeout_seconds"):
        RuntimeSettings.model_validate(_both_lifetimes(longer, generation + margin))
    RuntimeSettings.model_validate(_both_lifetimes(longer, generation + 100 + margin))


def test_generate_then_correct_protects_the_sum_of_both_job_deadlines() -> None:
    """F-02: the correction reuses the generation bundle and runs up to its own job deadline
    after the generation job ends, so its horizon reaches generation + correction."""

    generation, correction = _deadlines(_payload())
    margin = _payload()["knowledge"]["auto_bundle"]["deadline_margin_seconds"]
    off = _payload()
    assert off["generation_pipeline"]["correction"]["mode"] == "off"
    assert _required(off) == generation + margin  # stage off: the generation job alone decides
    RuntimeSettings.model_validate(_both_lifetimes(off, generation + margin))
    chained = _payload(chained=True)
    required = _required(chained)
    assert required == int(generation + correction) + margin
    for field in LIFETIMES:
        # The pre-fix bound (the generation job alone) is now refused, naming the sum.
        with pytest.raises(ValidationError) as error:
            RuntimeSettings.model_validate(_with(chained, **{field: generation + margin}))
        assert CHAINED_KEY in str(error.value)
        with pytest.raises(ValidationError, match="must be at least"):
            RuntimeSettings.model_validate(_with(chained, **{field: required - 1}))
    ok = RuntimeSettings.model_validate(_both_lifetimes(chained, required))
    assert ok.knowledge is not None and ok.knowledge.auto_bundle.max_age_seconds == required


def test_the_stage_cut_off_of_the_correction_does_not_set_the_horizon() -> None:
    """The stage ``timeout_seconds`` only cuts the stage; the horizon follows the correction job
    deadline, so a shorter or longer stage timeout changes nothing."""

    for stage_timeout in (60, 3_600, 86_400):
        payload = _payload(chained=True)
        payload["generation_pipeline"]["correction"]["timeout_seconds"] = stage_timeout
        assert _required(payload) == _required(_payload(chained=True))
        RuntimeSettings.model_validate(_both_lifetimes(payload, _required(payload)))


def test_the_margin_is_a_profile_value_that_moves_the_boundary() -> None:
    payload = _payload()
    generation, _ = _deadlines(payload)
    for margin in (1, 5_000):
        shaped = _with(payload, deadline_margin_seconds=margin)
        assert _required(shaped) == generation + margin
        for field in LIFETIMES:
            with pytest.raises(ValidationError, match=f"deadline_margin_seconds \\({margin}\\)"):
                RuntimeSettings.model_validate(_with(shaped, **{field: generation + margin - 1}))
        RuntimeSettings.model_validate(_both_lifetimes(shaped, generation + margin))


def test_a_margin_below_the_dispatch_safety_margin_is_refused() -> None:
    """Dispatch refuses inside ``expiry_safety_margin_seconds`` before the bundle expires."""

    payload = _payload()
    api = payload["knowledge"]["api"]
    client = _client(base_url=f"http://{api['bind_host']}:{api['port']}")
    payload["correction"]["references"] = _references(
        expiry_safety_margin_seconds=30.0, knowledge=client
    )
    payload["vlm_role_backends"]["reference_judge"] = "local_vlm"
    # Decisions 697, 706: the swapped-in ``ledger`` references may list no authority, so the edit
    # path uses the labelled ``vlm`` judge stand-in (the generation stand-in above stays listed).
    with_edit_judge(payload)
    generation, _ = _deadlines(payload)
    ok = _with(payload, deadline_margin_seconds=30, max_age_seconds=40_000)
    ok["knowledge"]["auto_bundle"]["min_rights_validity_seconds"] = 40_000
    RuntimeSettings.model_validate(ok)
    refused = _with(ok, deadline_margin_seconds=29)
    with pytest.raises(ValidationError, match=EXPIRY_SAFETY_MARGIN.replace(".", r"\.")):
        RuntimeSettings.model_validate(refused)
    # With references off the safety margin is not consulted.
    off = copy.deepcopy(refused)
    off["correction"]["references"]["mode"] = "off"
    off["correction"]["references"]["knowledge"] = None
    # The ``vlm`` judge stand-in above needs mode ``auto``; the off block keeps the ledger default.
    off["correction"]["references"]["negation_judgement"] = {
        "mode": "ledger",
        "timeout_seconds": None,
    }
    assert generation + 29 <= 40_000
    RuntimeSettings.model_validate(off)


def test_a_non_default_lifetime_far_above_both_deadlines_flows_through() -> None:
    ceiling = 31_536_000
    settings_ = RuntimeSettings.model_validate(_both_lifetimes(_payload(), ceiling))
    assert settings_.knowledge is not None
    auto = settings_.knowledge.auto_bundle
    assert (auto.max_age_seconds, auto.min_rights_validity_seconds) == (ceiling, ceiling)


def test_a_disabled_auto_bundle_or_a_profile_without_deadlines_is_not_constrained() -> None:
    disabled = _payload()
    disabled["knowledge"]["auto_bundle"]["enabled"] = False
    disabled["knowledge"]["auto_bundle"]["principals"] = {
        name: {**value, "api_key_file": None}
        for name, value in disabled["knowledge"]["auto_bundle"]["principals"].items()
    }
    disabled["generation_pipeline"] = None
    short = _with(disabled, max_age_seconds=1, min_rights_validity_seconds=0)
    assert RuntimeSettings.model_validate(short).knowledge is not None
    # A standalone knowledge service holds no sibling deadline; the runtime check guards it.
    bare = _payload()
    bare["generation_pipeline"] = None
    bare["correction"] = None
    without_partial_results(bare)
    short = _with(bare, max_age_seconds=1, min_rights_validity_seconds=0)
    assert RuntimeSettings.model_validate(short).correction is None


def test_the_margin_field_is_required_and_at_least_one() -> None:
    missing = _payload()
    del missing["knowledge"]["auto_bundle"]["deadline_margin_seconds"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing)
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        RuntimeSettings.model_validate(_with(_payload(), deadline_margin_seconds=0))


def _lifetime_scenarios() -> st.SearchStrategy[dict[str, Any]]:
    """Sections present, mode, deadlines, margin and lifetimes, biased around the boundary."""

    @st.composite
    def draw_scenario(draw: st.DrawFn) -> dict[str, Any]:
        base = _payload()
        stage_floor = sum(
            base["generation_pipeline"]["deadlines"][name]
            for name in (
                "planning_seconds",
                "retrieval_seconds",
                "enhancement_seconds",
                "generation_seconds",
                "verification_seconds",
            )
        )
        service = base["correction"]["service"]
        correction_floor = int(
            max(
                service[name]
                for name in (
                    "request_timeout_seconds",
                    "planning_timeout_seconds",
                    "reference_timeout_seconds",
                    "support_timeout_seconds",
                    "candidate_timeout_seconds",
                    "cleanup_timeout_seconds",
                )
            )
            + 1
        )
        shape = draw(st.sampled_from(["both", "generation", "correction", "bare"]))
        chained = draw(st.booleans())
        payload = copy.deepcopy(base)
        payload["generation_pipeline"]["deadlines"]["job_seconds"] = draw(
            st.integers(stage_floor, 40_000)
        )
        payload["correction"]["service"]["job_timeout_seconds"] = float(
            draw(st.integers(correction_floor, 40_000))
        )
        if shape in ("generation", "bare"):
            payload["correction"] = None
            without_partial_results(payload)
            chained = False
        if shape in ("correction", "bare"):
            payload["generation_pipeline"] = None
        elif chained:
            payload["generation_pipeline"]["correction"] = generation_correction_payload(
                mode="after_generation", provider_profile_id="profile-1"
            )
        margin = draw(st.integers(1, 3_000))
        payload["knowledge"]["auto_bundle"]["deadline_margin_seconds"] = margin
        required = 0 if shape == "bare" else _required(payload)
        lifetimes = {}
        for field in LIFETIMES:
            lifetimes[field] = draw(
                st.one_of(
                    st.integers(1, 100_000),
                    st.integers(max(required - 2, 1), required + 2),
                )
            )
        payload["knowledge"]["auto_bundle"].update(lifetimes)
        return {"payload": payload, "shape": shape, "required": required, "lifetimes": lifetimes}

    return draw_scenario()


@settings(max_examples=60, deadline=None)
@given(scenario=_lifetime_scenarios())
def test_property_no_profile_loads_with_a_lifetime_below_the_protected_deadline_plus_margin(
    scenario: dict[str, Any],
) -> None:
    """Invariant: a profile with local deadlines loads iff each lifetime value reaches the
    largest protected deadline plus the margin (derandomized under the ``ci`` profile)."""

    lifetimes: dict[str, int] = scenario["lifetimes"]
    try:
        RuntimeSettings.model_validate(scenario["payload"])
    except ValidationError:
        loaded = False
    else:
        loaded = True
    if scenario["shape"] == "bare":
        assert loaded  # a standalone service has no local deadline to compare
        return
    sufficient = all(value >= scenario["required"] for value in lifetimes.values())
    assert loaded == sufficient, scenario["required"]


# B. Tracked-profile sweeps.


def _tracked(profile: str) -> RuntimeSettings:
    return load_runtime_settings(profile, ROOT).settings


TRACKED_WITH_DEADLINES = (
    *PROFILES_WITH_KNOWLEDGE,
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/external-vllm-omni-flux2-klein.example.yaml",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml",
    "configs/r1-c06-three-route-evaluation.example.yaml",
    "configs/r1-gemini-planner-e2e.example.yaml",
    "configs/r1-private-flux-evaluation.example.yaml",
    "configs/r1-white-mug-e2e.example.yaml",
)


def _margin(settings_: RuntimeSettings) -> float:
    return settings_.knowledge.auto_bundle.deadline_margin_seconds  # type: ignore[union-attr]


def _protected(settings_: RuntimeSettings) -> list[float]:
    deadlines: list[float] = []
    pipeline = settings_.generation_pipeline
    if pipeline is not None:
        chained = (
            pipeline.correction is not None
            and pipeline.correction.mode == "after_generation"
            and settings_.correction is not None
        )
        deadlines.append(
            pipeline.deadlines.job_seconds
            + (
                settings_.correction.service.job_timeout_seconds
                if chained and settings_.correction
                else 0
            )
        )
    if settings_.correction is not None:
        deadlines.append(settings_.correction.service.job_timeout_seconds)
    return deadlines


def test_every_tracked_profile_lifetime_reaches_its_protected_deadline_plus_its_margin() -> None:
    """Disabled blocks too: an operator who enables one must not meet the refusal."""

    checked = 0
    for profile in TRACKED_WITH_DEADLINES:
        settings_ = _tracked(profile)
        assert settings_.knowledge is not None, profile
        auto = settings_.knowledge.auto_bundle
        assert auto.deadline_margin_seconds >= 600, profile
        for deadline in _protected(settings_):
            for field in LIFETIMES:
                value = getattr(auto, field)
                assert value >= deadline + auto.deadline_margin_seconds, (profile, field, value)
            checked += 1
    assert checked >= 14


def test_the_generate_then_correct_example_protects_the_sum() -> None:
    settings_ = _tracked("configs/evaluation/r3-gen-8gb-correction.example.yaml")
    pipeline = settings_.generation_pipeline
    assert pipeline is not None and pipeline.correction is not None
    assert pipeline.correction.mode == "after_generation"
    assert settings_.correction is not None and settings_.knowledge is not None
    auto = settings_.knowledge.auto_bundle
    both = pipeline.deadlines.job_seconds + settings_.correction.service.job_timeout_seconds
    assert auto.max_age_seconds >= both + auto.deadline_margin_seconds
    assert auto.min_rights_validity_seconds >= both + auto.deadline_margin_seconds


def test_a_standalone_knowledge_example_covers_the_longest_tracked_consumer() -> None:
    longest = max(
        deadline + _margin(_tracked(profile))
        for profile in TRACKED_WITH_DEADLINES
        if _tracked(profile).generation_pipeline is not None
        or _tracked(profile).correction is not None
        for deadline in _protected(_tracked(profile))
    )
    for profile in (
        "configs/services/knowledge.example.yaml",
        "configs/external-knowledge.example.yaml",
    ):
        knowledge = _tracked(profile).knowledge
        assert knowledge is not None
        for field in LIFETIMES:
            assert getattr(knowledge.auto_bundle, field) >= longest, (profile, field)


# C. Runtime-double regression guards (labelled doubles, not live evidence).

JOB_SECONDS = 7200
MARGIN_SECONDS = 600
AO_TU_THAN = [("req-ao", "áo tứ thân", [Ref("ao-1", raw=0.9, expires_at=None)])]


def _generation_sent(max_age: int, *, frozen_after_start: int = 0) -> int:
    built = built_bundle(
        AO_TU_THAN, frozen_at=NOW + timedelta(seconds=frozen_after_start), max_age_seconds=max_age
    )
    entry = built.bundle.keywords[0].entries[0]
    assert entry.rights.expires_at is None
    result = allocate(
        material_for(built, keywords_for(AO_TU_THAN)),
        horizon=NOW + timedelta(seconds=JOB_SECONDS),
    )
    if not result.references:
        # Cause test: no entry's rights expire, so the age limit is named, not the rights.
        assert result.cap_reasons == ("bundle_ttl_insufficient",)
        assert {item.outcome for item in result.allocations} == {"dropped_bundle_ttl_insufficient"}
    return len(result.references)


def test_generation_sends_references_only_when_the_ttl_exceeds_the_job_deadline() -> None:
    assert _generation_sent(3600) == 0  # the failing window profile
    assert _generation_sent(JOB_SECONDS - 1) == 0
    # Frozen exactly at the job start with ttl == deadline: expires_at == horizon, dropped.
    assert _generation_sent(JOB_SECONDS) == 0
    assert _generation_sent(JOB_SECONDS + 1) == 1
    assert _generation_sent(JOB_SECONDS + MARGIN_SECONDS) == 1
    # A bundle frozen after the job start has slack equal to the delay.
    assert _generation_sent(JOB_SECONDS, frozen_after_start=1) == 1


def test_correction_allocation_follows_the_same_boundary_and_names_its_cause() -> None:
    edits = [("edit-hat", EditOperationKind.ATTRIBUTE, ["req-hat"])]
    specs = [("req-hat", "áo tứ thân", [Ref("hat-1", raw=0.9)])]

    def sent(max_age: int) -> tuple[int, set[str]]:
        built = build_bundle(specs, max_age_seconds=max_age)
        plan = plan_double(ENTITIES, edits)
        evidence = _evidence(_covered(edits, ["req-hat"], built=built), built=built)
        prepared = correction_allocate(
            _material(evidence, built), plan, horizon=NOW + timedelta(seconds=JOB_SECONDS)
        )
        values = _outcomes(prepared)
        return sum(1 for value in values.values() if value == "sent"), set(values.values())

    assert sent(3600) == (0, {"dropped_bundle_ttl_insufficient"})
    assert sent(JOB_SECONDS) == (0, {"dropped_bundle_ttl_insufficient"})
    assert sent(JOB_SECONDS + 1) == (1, {"sent"})


def test_a_rights_expiry_inside_the_horizon_keeps_its_own_outcome_in_both_allocators() -> None:
    soon = NOW + timedelta(seconds=JOB_SECONDS - 1)
    specs = [("req-ao", "áo tứ thân", [Ref("ao-1", raw=0.9, expires_at=soon)])]
    built = built_bundle(specs, max_age_seconds=JOB_SECONDS * 2)
    result = allocate(
        material_for(built, keywords_for(specs)), horizon=NOW + timedelta(seconds=JOB_SECONDS)
    )
    assert result.cap_reasons == ("reference_rights_expiring",)
    assert {item.outcome for item in result.allocations} == {"dropped_rights_expiring"}
    edits = [("edit-hat", EditOperationKind.ATTRIBUTE, ["req-hat"])]
    corr_specs = [("req-hat", "áo tứ thân", [Ref("hat-1", raw=0.9, expires_at=soon)])]
    corr_built = build_bundle(corr_specs, max_age_seconds=JOB_SECONDS * 2)
    evidence = _evidence(_covered(edits, ["req-hat"], built=corr_built), built=corr_built)
    prepared = correction_allocate(
        _material(evidence, corr_built),
        plan_double(ENTITIES, edits),
        horizon=NOW + timedelta(seconds=JOB_SECONDS),
    )
    assert set(_outcomes(prepared).values()) == {"dropped_rights_expiring"}


@pytest.mark.parametrize(
    ("max_age", "rights_in", "horizon_in", "expected"),
    [
        (3600, None, 7200, "ttl"),
        (3600, 9000, 7200, "ttl"),  # the entry outlives the horizon: only the age limit ends it
        (3600, 3000, 7200, "rights"),  # an entry's own rights end first
        (3600, 3600, 3600, "rights"),  # tie between rights and age limit: rights is the cause
        (9000, None, 7200, None),
        (7200, None, 7200, "ttl"),  # equality drops the set
        (7201, None, 7200, None),
    ],
)
def test_bundle_lapse_names_the_cause(
    max_age: int, rights_in: int | None, horizon_in: int, expected: str | None
) -> None:
    ref = Ref(
        "k1", raw=0.9, expires_at=None if rights_in is None else NOW + timedelta(seconds=rights_in)
    )
    built = built_bundle([("req-1", "hat", [ref])], max_age_seconds=max_age)
    assert bundle_lapse(built.bundle, NOW + timedelta(seconds=horizon_in)) == expected


def test_denied_editor_rights_still_yield_nothing_whatever_the_ttl() -> None:
    """The TTL rule does not widen rights: a denied reference is never sent."""

    specs = [("req-ao", "áo tứ thân", [Ref("ao-1", raw=0.9, editor=RightsDecision.DENIED)])]
    built = built_bundle(specs, max_age_seconds=JOB_SECONDS + MARGIN_SECONDS)
    result = allocate(
        material_for(built, keywords_for(specs)), horizon=NOW + timedelta(seconds=JOB_SECONDS)
    )
    assert result.references == ()
