"""Bounds of the services-group fields of ``config.py`` (R3-CONFIG-CLEANUP A3; decisions 315, 462).

Three things are pinned here:

* every float timeout-like field of a ``config.py`` model refuses ``inf`` and ``nan`` (an
  infinite timeout is a hang) and, when it has no upper bound, accepts a very large finite value
  (the source holds no ceiling);
* the retained caps of the services group keep exactly the bound their class gives them, and a
  value above the old ceiling of a dropped cap loads;
* a Hypothesis property over the discovered field table compares the real validators with an
  independent reference of the field's bounds.
"""

from __future__ import annotations

import importlib
import inspect
import math
import pkgutil
import re
import sys
import types
import typing
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Any, Union, get_args, get_origin

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from image_correction import config
from image_correction.automatic_placement import AutomaticPlacementRecord
from image_correction.config import (
    PLANNER_LOCAL_MAX_ATTEMPTS,
    CorrectionReviewSettings,
    CorrectionStoreSettings,
    GenerationConceptSelectionSettings,
    GenerationCountReseedSettings,
    GenerationStoreSettings,
    MergedVlmSettings,
    PlannerChainMember,
    RuntimeSettings,
)
from image_correction.contracts import CONCEPT_SELECTION_REPAIR_CALLS
from image_correction.editor_contracts import EditRequest
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from tests.unit.claude_fixtures import ROOT

TIME_NAME = re.compile(
    r"(seconds|timeout|deadline|window|poll|interval|grace|margin|milliseconds|_ms$)"
)
HUGE_FINITE = 1.0e300
# A union of a bare int and float whose finiteness the residency validator owns for every
# class that declares it (``_validate_warm_residency``: finite and non-negative).
VALIDATED_ELSEWHERE = frozenset({"idle_grace_seconds"})


def _models() -> Iterator[tuple[str, type[BaseModel]]]:
    for name, value in sorted(vars(config).items()):
        if (
            inspect.isclass(value)
            and issubclass(value, BaseModel)
            and value.__module__ == config.__name__
        ):
            yield name, value


def _leaves(annotation: object) -> set[object]:
    """The concrete types of an annotation, through ``Annotated`` and unions."""

    origin = get_origin(annotation)
    if origin is Annotated:
        return _leaves(get_args(annotation)[0])
    if origin in (Union, types.UnionType):
        found: set[object] = set()
        for item in get_args(annotation):
            found |= _leaves(item)
        return found
    return {annotation}


def _adapter(info: FieldInfo) -> TypeAdapter[Any]:
    if not info.metadata:
        return TypeAdapter(info.annotation)
    return TypeAdapter(Annotated[info.annotation, *info.metadata])


def _bounds(info: FieldInfo) -> dict[str, float]:
    found: dict[str, float] = {}
    for item in info.metadata:
        for key in ("gt", "ge", "lt", "le"):
            value = getattr(item, key, None)
            if value is not None:
                found[key] = value
    return found


@dataclass(frozen=True)
class TimeField:
    model: str
    field: str
    info: FieldInfo

    @property
    def nullable(self) -> bool:
        return type(None) in _leaves(self.info.annotation)

    @property
    def label(self) -> str:
        return f"{self.model}.{self.field}"


def _time_fields() -> list[TimeField]:
    found: list[TimeField] = []
    for model_name, model in _models():
        for field, info in model.model_fields.items():
            leaves = _leaves(info.annotation)
            if float in leaves and TIME_NAME.search(field):
                found.append(TimeField(model_name, field, info))
    return found


TIME_FIELDS = _time_fields()
CHECKED = [row for row in TIME_FIELDS if row.field not in VALIDATED_ELSEWHERE]


def test_the_time_field_table_is_not_empty_and_covers_the_known_service_timeouts() -> None:
    labels = {row.label for row in CHECKED}
    assert len(CHECKED) > 90
    assert {
        "DinoSettings.request_timeout_seconds",
        "OcrSettings.worker_start_timeout_seconds",
        "GpuLeaseSettings.lease_timeout_seconds",
        "CorrectionServiceSettings.graceful_shutdown_seconds",
        "GenerationCountReseedSettings.deadline_share",
    } <= labels


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan], ids=["inf", "-inf", "nan"])
def test_a_timeout_like_float_refuses_a_non_finite_value(row: TimeField, value: float) -> None:
    with pytest.raises(ValidationError):
        _adapter(row.info).validate_python(value)


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
def test_a_timeout_like_float_refuses_bool_text_and_a_number_too_large_for_a_float(
    row: TimeField,
) -> None:
    adapter = _adapter(row.info)
    for value in (True, False, "1", b"1", 10**400):
        with pytest.raises(ValidationError):
            adapter.validate_python(value)


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
def test_an_uncapped_timeout_accepts_a_value_far_above_any_old_ceiling(row: TimeField) -> None:
    bounds = _bounds(row.info)
    if "le" in bounds or "lt" in bounds:
        pytest.skip("a documented upper bound (unit interval); pinned in the rows below")
    assert _adapter(row.info).validate_python(HUGE_FINITE) == HUGE_FINITE


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
def test_a_timeout_like_float_refuses_a_value_below_its_lower_bound(row: TimeField) -> None:
    bounds = _bounds(row.info)
    adapter = _adapter(row.info)
    if "gt" in bounds:
        for value in (bounds["gt"], bounds["gt"] - 1.0):
            with pytest.raises(ValidationError):
                adapter.validate_python(value)
    elif "ge" in bounds:
        adapter.validate_python(bounds["ge"])
        with pytest.raises(ValidationError):
            adapter.validate_python(bounds["ge"] - 1.0)
    else:
        pytest.fail(f"{row.label} has no lower bound")


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
def test_only_a_nullable_timeout_takes_none(row: TimeField) -> None:
    adapter = _adapter(row.info)
    if row.nullable:
        assert adapter.validate_python(None) is None
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(None)


def _reference(row: TimeField, value: object) -> bool:
    """Whether ``value`` is a valid timeout, from the field's declared bounds alone."""

    if value is None:
        return row.nullable
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        number = float(value)
    except OverflowError:
        return False
    if not math.isfinite(number):
        return False
    bounds = _bounds(row.info)
    checks = (
        ("gt", lambda b: number > b),
        ("ge", lambda b: number >= b),
        ("lt", lambda b: number < b),
        ("le", lambda b: number <= b),
    )
    return all(test(bounds[key]) for key, test in checks if key in bounds)


VALUES = st.one_of(
    st.sampled_from([math.inf, -math.inf, math.nan, 0.0, -0.0, HUGE_FINITE]),
    st.floats(allow_nan=True, allow_infinity=True),
    st.floats(min_value=0.0, max_value=1.0e6),
    st.sampled_from([0, 1, -1, 3600, 86_401, 10**9, 10**400, 0.0, 1.0, 1.0000001]),
    st.integers(min_value=-(10**6), max_value=10**12),
    st.booleans(),
    st.none(),
    st.text(max_size=4),
)


@pytest.mark.parametrize("row", CHECKED, ids=lambda row: row.label)
@given(value=VALUES)
def test_the_validators_agree_with_an_independent_reference_over_the_field_table(
    row: TimeField, value: object
) -> None:
    adapter = _adapter(row.info)
    try:
        adapter.validate_python(value)
    except ValidationError:
        accepted = False
    else:
        accepted = True
    assert accepted == _reference(row, value), (row.label, value)


def test_idle_grace_refuses_inf_nan_and_negative_through_the_residency_validator() -> None:
    for value in (math.inf, math.nan, -math.inf, -1.0):
        with pytest.raises(ValueError, match="finite and non-negative"):
            config._validate_warm_residency(
                label="x",
                residency="unload_when_idle",
                idle_grace_seconds=value,
                allow_warm_pool=False,
                warm_pool=None,
            )


@dataclass(frozen=True)
class IntRow:
    """A retained integer cap: ``model.field`` accepts ``low..high`` (``high`` None: no cap)."""

    model: type[BaseModel]
    field: str
    low: int
    high: int | None
    nullable: bool = False

    @property
    def label(self) -> str:
        return f"{self.model.__name__}.{self.field}"


MAX_SEED_INT32 = 2_147_483_647
SQLITE_INTEGER_MAX = 2**63 - 1
EDITOR_SEED_WIRE_MAX = 0x7FFF_FFFF_FFFF_FFFF

INT_ROWS = [
    # Dropped ceiling (decision 315): a stage deadline and a seed-draw count are profile values.
    IntRow(GenerationConceptSelectionSettings, "stage_seconds", 1, None),
    IntRow(GenerationCountReseedSettings, "max_seed_draws", 1, None),
    IntRow(GenerationCountReseedSettings, "max_rounds", 1, None),
    # Retained, with the class in the source comment.
    IntRow(MergedVlmSettings, "local_attempts", 1, 2, nullable=True),
    IntRow(GenerationCountReseedSettings, "candidates_per_round", 1, 10_000),
    IntRow(CorrectionReviewSettings, "placement_editor_seed", 0, EDITOR_SEED_WIRE_MAX, True),
    IntRow(CorrectionStoreSettings, "max_recovery_jobs", 1, 2**62),
    IntRow(GenerationStoreSettings, "max_recovery_jobs", 1, 2**62),
]


def _int_adapter(row: IntRow) -> TypeAdapter[Any]:
    return _adapter(row.model.model_fields[row.field])


@pytest.mark.parametrize("row", INT_ROWS, ids=lambda row: row.label)
def test_an_integer_row_accepts_its_limits_and_refuses_the_next_value(row: IntRow) -> None:
    adapter = _int_adapter(row)
    assert adapter.validate_python(row.low) == row.low
    with pytest.raises(ValidationError):
        adapter.validate_python(row.low - 1)
    if row.high is None:
        for value in (10**6, 10**9, 2**40, SQLITE_INTEGER_MAX):
            assert adapter.validate_python(value) == value
    else:
        assert adapter.validate_python(row.high) == row.high
        with pytest.raises(ValidationError):
            adapter.validate_python(row.high + 1)


@pytest.mark.parametrize("row", INT_ROWS, ids=lambda row: row.label)
def test_an_integer_row_refuses_bool_float_text_and_non_finite_numbers(row: IntRow) -> None:
    adapter = _int_adapter(row)
    for value in (True, False, 1.5, float(row.low), "1", b"1", math.inf, math.nan, -math.inf):
        with pytest.raises(ValidationError):
            adapter.validate_python(value)
    if row.nullable:
        assert adapter.validate_python(None) is None
    else:
        with pytest.raises(ValidationError):
            adapter.validate_python(None)


def test_the_draw_and_round_counts_have_no_ceiling_but_the_round_size_keeps_one() -> None:
    fields = GenerationCountReseedSettings.model_fields
    assert "le" not in _bounds(fields["max_seed_draws"])
    assert "le" not in _bounds(fields["max_rounds"])
    assert _bounds(fields["candidates_per_round"])["le"] == 10_000


def test_the_placement_editor_seed_follows_the_editor_wire_not_the_vlm_sampler_seed() -> None:
    assert EDITOR_SEED_WIRE_MAX == config.EDITOR_SEED_WIRE_MAX > MAX_SEED_INT32
    for model, field in (
        (CorrectionReviewSettings, "placement_editor_seed"),
        (EditRequest, "seed"),
        (AutomaticPlacementRecord, "editor_seed"),
    ):
        adapter = _adapter(model.model_fields[field])
        assert adapter.validate_python(EDITOR_SEED_WIRE_MAX) == EDITOR_SEED_WIRE_MAX, field
        assert adapter.validate_python(MAX_SEED_INT32 + 1) == MAX_SEED_INT32 + 1, field
        with pytest.raises(ValidationError):
            adapter.validate_python(EDITOR_SEED_WIRE_MAX + 1)


def _dev_profile() -> dict[str, Any]:
    document = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


@pytest.mark.parametrize("seed", [None, 0, 7, MAX_SEED_INT32 + 1, 2**40, EDITOR_SEED_WIRE_MAX])
def test_a_profile_loads_a_placement_editor_seed_up_to_the_editor_wire(seed: int | None) -> None:
    raw = _dev_profile()
    raw["correction"]["review"]["placement_editor_seed"] = seed

    settings = RuntimeSettings.model_validate(raw)

    assert settings.correction is not None
    assert settings.correction.review.placement_editor_seed == seed


@pytest.mark.parametrize("seed", [-1, EDITOR_SEED_WIRE_MAX + 1, True, 1.5, "7", math.inf, math.nan])
def test_a_profile_refuses_an_invalid_placement_editor_seed(seed: object) -> None:
    raw = _dev_profile()
    raw["correction"]["review"]["placement_editor_seed"] = seed

    with pytest.raises(ValidationError, match="placement_editor_seed"):
        RuntimeSettings.model_validate(raw)


def test_a_profile_without_the_placement_editor_seed_key_keeps_loading_as_before() -> None:
    raw = _dev_profile()
    del raw["correction"]["review"]["placement_editor_seed"]

    assert RuntimeSettings.model_validate(raw).correction is not None


def test_a_planner_chain_member_keeps_the_ledger_limit_of_two_local_attempts() -> None:
    for attempts in (1, 2):
        assert PlannerChainMember(member="local_vlm", attempts=attempts).attempts == attempts
    for attempts in (0, 3, -1, True, 1.5, None):
        with pytest.raises(ValidationError):
            PlannerChainMember(member="local_vlm", attempts=attempts)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        PlannerChainMember.model_validate({"member": "local_vlm"})


def test_the_repair_pin_of_the_concept_selection_block_is_the_constant_the_stage_checks() -> None:
    bounds = _bounds(GenerationConceptSelectionSettings.model_fields["repair_attempts"])
    assert bounds == {"ge": CONCEPT_SELECTION_REPAIR_CALLS, "le": CONCEPT_SELECTION_REPAIR_CALLS}


def test_the_bounded_share_of_the_job_deadline_is_a_fraction_not_a_ceiling_choice() -> None:
    adapter = _adapter(GenerationCountReseedSettings.model_fields["deadline_share"])
    for value in (1.0, 1, 0.5, 1e-9):
        assert adapter.validate_python(value) == pytest.approx(value)
    for value in (0, 0.0, -0.1, 1.0000001, 2, math.inf, math.nan, True, None, "1"):
        with pytest.raises(ValidationError):
            adapter.validate_python(value)


def test_a_third_local_attempt_cannot_be_recorded_in_the_planner_ledger() -> None:
    """The evidence behind the artifact-bound ``PLANNER_LOCAL_MAX_ATTEMPTS`` of 2."""

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="entity:cat",
        declared_format=PromptFormat.TAGS,
    )
    ledger = build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=64)

    def with_attempts(*kinds: PlannerAttemptKind) -> RequirementLedger:
        attempts = [
            PlannerAttemptEvidence(
                provider_id=LOCAL_PLANNER_PROVIDER_ID,
                model_id="local-test",
                attempt=kind,
                outcome=PlannerAttemptOutcome.SUCCEEDED,
            )
            for kind in kinds
        ]
        return RequirementLedger.model_validate(
            {**ledger.model_dump(mode="python"), "planner_attempts": attempts}
        )

    assert PLANNER_LOCAL_MAX_ATTEMPTS == 2
    assert len(
        with_attempts(PlannerAttemptKind.NORMAL, PlannerAttemptKind.REEVALUATION).planner_attempts
    ) == (PLANNER_LOCAL_MAX_ATTEMPTS)
    with pytest.raises(ValidationError, match="unique per provider and attempt kind"):
        with_attempts(
            PlannerAttemptKind.NORMAL,
            PlannerAttemptKind.REEVALUATION,
            PlannerAttemptKind.REEVALUATION,
        )


def test_the_float_leaf_helper_sees_through_annotated_and_unions() -> None:
    assert float in _leaves(Annotated[typing.Optional[float], "x"])  # noqa: UP045
    assert _leaves(int | None) == {int, type(None)}


# Type-based sweep (A3 review P3): the name regex above cannot see ``lease_ttl``,
# ``retry_delay_s``, ``cooldown`` or a field of another module. Every float of every pydantic
# model of the package, scalar or inside a container, must refuse ``inf``, ``nan`` and a bool
# under the model's own config, or carry a finite upper bound (unit-interval domains).
PACKAGE = "image_correction"
# Worker-only module that needs the preloaded ``ocr_worker_wire``; it declares no model.
NOT_IMPORTABLE_IN_PROCESS = frozenset({"image_correction.ocr_worker_core"})
NON_FINITE_AND_BOOL: tuple[object, ...] = (math.inf, -math.inf, math.nan, True)

# Qualified field -> why a field-level check cannot see its guard. Each entry names a
# ``mode="before"`` validator that refuses a bool and a non-finite number; a test below runs it.
VALIDATED_BY_A_BEFORE_VALIDATOR = {
    "image_correction.claude_settings.ClaudeUsdTier": (
        "input",
        "cache_write_5m",
        "cache_write_1h",
        "cache_read",
        "output",
    ),
    "image_correction.claude_settings.ClaudeUsdLongPromptTier": (
        "input",
        "cache_write_5m",
        "cache_write_1h",
        "cache_read",
        "output",
    ),
    "image_correction.claude_settings.ClaudeUsdModelPrice": ("us_inference_multiplier",),
    "image_correction.claude_settings.ClaudeUsdBudget": ("monthly_credit_usd",),
    "image_correction.gemini_vlm_settings.GeminiUsdTier": ("input", "cached_input", "output"),
    "image_correction.gemini_vlm_settings.GeminiUsdLongPromptTier": (
        "input",
        "cached_input",
        "output",
    ),
    "image_correction.gemini_vlm_settings.GeminiUsdBudget": ("monthly_credit_usd",),
    "image_correction.wp8_grounding.KeptObject": ("box",),
    "image_correction.wp8_grounding.GroundingAnnotation": (
        "anchor_host_box",
        "admissible_regions",
        "protected_boxes",
    ),
    "image_correction.wp8_grounding.PlacementProposal": ("host_box", "instance_boxes"),
}


def _is_float_scalar(annotation: object) -> bool:
    origin = get_origin(annotation)
    if origin is Annotated:
        return _is_float_scalar(get_args(annotation)[0])
    if origin in (Union, types.UnionType):
        return any(_is_float_scalar(item) for item in get_args(annotation))
    return annotation is float


def _float_elements(info: FieldInfo) -> Iterator[object]:
    """Annotations whose value is one float: the field itself or an element of a container."""

    def walk(annotation: object) -> Iterator[object]:
        origin = get_origin(annotation)
        if origin is Annotated:
            base = get_args(annotation)[0]
            if _is_float_scalar(base):
                yield annotation
            else:
                yield from walk(base)
        elif _is_float_scalar(annotation):
            yield annotation
        elif origin is not None:
            for item in get_args(annotation):
                if item is not Ellipsis:
                    yield from walk(item)

    if _is_float_scalar(info.annotation):
        yield Annotated[info.annotation, *info.metadata] if info.metadata else info.annotation
    else:
        yield from walk(info.annotation)


def _has_finite_upper_bound(annotation: object) -> bool:
    for item in FieldInfo.from_annotation(annotation).metadata:
        for key in ("le", "lt"):
            value = getattr(item, key, None)
            if value is not None and math.isfinite(value):
                return True
    return False


def _accepts_non_finite_or_bool(annotation: object, config: Any) -> bool:
    adapter: TypeAdapter[Any] = TypeAdapter(annotation, config=config)
    for value in NON_FINITE_AND_BOOL:
        try:
            adapter.validate_python(value)
        except ValidationError:
            continue
        return True
    return False


def _unsafe_float_fields(models: dict[str, type[BaseModel]]) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for label, model in models.items():
        for field, info in model.model_fields.items():
            for element in _float_elements(info):
                if _has_finite_upper_bound(element):
                    continue
                if _accepts_non_finite_or_bool(element, model.model_config):
                    found.add((label, field))
    return found


def _package_models() -> dict[str, type[BaseModel]]:
    package = importlib.import_module(PACKAGE)
    for module in pkgutil.walk_packages(package.__path__, f"{PACKAGE}."):
        if module.name.endswith("__main__") or module.name in NOT_IMPORTABLE_IN_PROCESS:
            continue
        importlib.import_module(module.name)
    models: dict[str, type[BaseModel]] = {}
    for name, module in sorted(sys.modules.items()):
        if not name.startswith(PACKAGE) or module is None:
            continue
        for value in vars(module).values():
            if inspect.isclass(value) and issubclass(value, BaseModel) and value.__module__ == name:
                models[f"{name}.{value.__qualname__}"] = value
    return models


PACKAGE_MODELS = _package_models()
ALLOWED = {
    (label, field) for label, fields in VALIDATED_BY_A_BEFORE_VALIDATOR.items() for field in fields
}


def test_the_sweep_covers_every_model_of_the_package() -> None:
    assert len(PACKAGE_MODELS) > 700
    assert "image_correction.config.GpuLeaseSettings" in PACKAGE_MODELS
    assert "image_correction.reranker.RerankerServiceSettings" in PACKAGE_MODELS


def test_every_float_field_of_the_package_refuses_non_finite_numbers_and_bool() -> None:
    unsafe = _unsafe_float_fields(PACKAGE_MODELS) - ALLOWED
    assert not unsafe, (
        "float field(s) that accept inf, nan or a bool (an infinite timeout is a hang): give the "
        "field StrictFloat and allow_inf_nan=False, set allow_inf_nan=False on the model config, "
        f"or bound it with a finite le/lt: {sorted(unsafe)[:8]}"
    )


def test_an_allowlisted_field_is_still_flagged_by_the_field_level_check() -> None:
    flagged = _unsafe_float_fields(PACKAGE_MODELS)
    assert flagged >= ALLOWED, f"stale allowlist entries: {sorted(ALLOWED - flagged)}"


def test_the_before_validators_behind_the_allowlist_refuse_bool_and_non_finite_numbers() -> None:
    from image_correction import claude_settings, gemini_vlm_settings, wp8_grounding

    for value in (True, False, math.inf, -math.inf, math.nan, "1", None):
        with pytest.raises(ValueError):
            claude_settings._usd_amount(value)
        with pytest.raises(ValueError):
            gemini_vlm_settings._usd_amount(value)
        with pytest.raises(ValueError):
            wp8_grounding._box((value, 0.0, 0.5, 0.5))
    assert claude_settings._usd_amount(1) == 1.0
    assert gemini_vlm_settings._usd_amount(1) == 1.0


def test_the_sweep_catches_float_fields_that_the_timeout_name_regex_misses() -> None:
    class Loose(BaseModel):
        lease_ttl: float
        retry_delay_s: float = Field(gt=0)
        cooldown: float | None = None
        idle_window: float = Field(ge=0)
        waits: tuple[float, ...] = ()
        by_name: dict[str, float] = {}

    class FiniteButLax(BaseModel):
        # ``allow_inf_nan=False`` alone still lets a bool through as 1.0.
        model_config = ConfigDict(allow_inf_nan=False)
        lease_ttl: float

    class Safe(BaseModel):
        model_config = ConfigDict(allow_inf_nan=False)
        lease_ttl: StrictFloat
        waits: tuple[StrictFloat, ...] = ()

    class Strict(BaseModel):
        retry_delay_s: Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
        share: float = Field(gt=0, le=1)

    models: dict[str, type[BaseModel]] = {
        "Loose": Loose,
        "FiniteButLax": FiniteButLax,
        "Safe": Safe,
        "Strict": Strict,
    }
    # ``lease_ttl`` and friends have no timeout word: only a type-based sweep reaches them.
    assert not any(TIME_NAME.search(field) for field in ("lease_ttl", "retry_delay_s", "cooldown"))
    assert _unsafe_float_fields(models) == {
        ("Loose", "lease_ttl"),
        ("Loose", "retry_delay_s"),
        ("Loose", "cooldown"),
        ("Loose", "idle_window"),
        ("Loose", "waits"),
        ("Loose", "by_name"),
        ("FiniteButLax", "lease_ttl"),
    }
