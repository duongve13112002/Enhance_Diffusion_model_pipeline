"""R3 GEN-CONFIG: generator registry, per-request generator, product ``n``, migration.

Fail-closed invariants under test (allowlists, not denylists):

* A request reaches a generator only by naming a registered, enabled id exactly or by
  taking the profile default; every other id is refused (``generator_unknown`` /
  ``generator_disabled``) and never rerouted to another generator.
* A product ``n`` is an ``int`` (not ``bool``) of at least 1 with no profile maximum
  (decision 278); only the request parser bound refuses it by name
  (``n_exceeds_request_parser_bound``). The split into per-call ``max_n`` chunks keeps
  consecutive, non-repeating seeds.
* The old root ``generation`` block is refused with a precise migration message.

Doubles are labelled: no transport, no model and no service is started here.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import functools
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_image_generation import settings as text_settings

from image_correction.config import (
    ConfigurationError,
    GenerationPipelineSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.flux2_editor import FLUX2_MODEL_ID
from image_correction.generation_registry import (
    GENERATOR_ID_PATTERN,
    LEGACY_GENERATION_MESSAGE,
    MAX_CANDIDATES_PER_JOB,
    PRODUCT_N_SANITY_BOUND,
    REMOVED_N_MAX_MESSAGE,
    DeadlineInfeasibleError,
    GenerationCall,
    GeneratorSettings,
    RequestParserBoundError,
    batch_measurement_binding,
    check_deadline_feasible,
    plan_generation_calls,
    size_exceeds_measured_capacity,
)
from image_correction.image_generation import GenerationError, normalize_generation
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.qwen21_editor import QWEN21_MODEL_ID
from tests.config_factories import (
    generation_pipeline_payload,
    generator_batch_payload,
    generator_client,
    generator_output_geometry_payload,
    generator_prompt_budget_payload,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import (
    C11_SECOND_WINDOW_OVERLAY,
    C11_THIRD_WINDOW_OVERLAY,
    OPENAI_VISION_OVERLAY,
    is_partial_overlay,
)
from tests.support.vlm_backend_profiles import bind_used_roles

ROOT = Path(__file__).resolve().parents[2]
ROUTE_A_OVERLAY = ROOT / "configs/overlays/route-a-generation.example.yaml"
TURBO = "qwen-image-2.1-turbo"


def profile(name: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs" / name).read_text(encoding="utf-8"))


def pipeline_of(raw: dict[str, Any]) -> GenerationPipelineSettings:
    return GenerationPipelineSettings.model_validate(raw["generation_pipeline"])


def enable(raw: dict[str, Any], generator_id: str) -> None:
    """Switch one generator on; its policy mode is the evidence state, ``qualification``."""

    generator_client(raw, generator_id)["request"]["mode"] = "qualification"


# --- committed profiles -------------------------------------------------------------------


def test_dev_registry_defaults_flux2_klein_and_h200_defaults_qwen() -> None:
    dev, h200 = (pipeline_of(profile(name)) for name in ("dev.yaml", "linux-h200.yaml"))
    # Q-5: "FLUX.2 Klein trên 8 GB" is the dev default; Qwen-Image-2.1 stays selectable.
    assert dev.default_generator == "flux2-klein"
    assert {"flux2-klein", "qwen-image-2.1", TURBO} <= set(dev.generators)
    assert h200.default_generator == "qwen-image-2.1"
    assert {"flux2-klein", "qwen-image-2.1", TURBO} <= set(h200.generators)


def test_committed_profiles_keep_the_pipeline_and_every_generator_off() -> None:
    for name in ("dev.yaml", "linux-h200.yaml"):
        pipeline = pipeline_of(profile(name))
        assert pipeline.enabled is False
        assert not any(generator.enabled for generator in pipeline.generators.values())


def test_n_default_is_two_and_profiles_carry_no_product_maximum() -> None:
    # Q-3 "Mặc định 2"; decision 278 removes the per-profile maximum.
    for name in ("dev.yaml", "linux-h200.yaml", "qwen-image-2-1.example.yaml"):
        pipeline = pipeline_of(profile(name))
        assert pipeline.n.default == 2
        # Decision 929 adds the count-conditional n, still no maximum.
        assert set(type(pipeline.n).model_fields) == {"default", "when_count_requirement"}
        assert pipeline.n.when_count_requirement == 2


def test_committed_profiles_declare_a_provisional_batch_per_defined_client() -> None:
    # Decisions 281a, 282a: every defined client has a batch block, provisional until measured;
    # dev serves one call at a time (one 8 GB GPU), H200 keeps two calls in flight.
    expected = {"dev.yaml": 1, "linux-h200.yaml": 2, "evaluation/r3-gen-8gb.example.yaml": 1}
    for name, width in expected.items():
        for generator in pipeline_of(profile(name)).generators.values():
            if generator.client is None:
                assert generator.batch is None
                continue
            batch = generator.batch
            assert batch is not None and batch.status == "provisional"
            assert batch.measurement_sha256 is None and batch.seconds_per_call is None
            assert batch.parallel_calls == width


def test_turbo_slot_is_vast_only_reserved_and_disabled_outside_vast() -> None:
    for name in ("dev.yaml", "linux-h200.yaml"):
        pipeline = pipeline_of(profile(name))
        slot = pipeline.generators[TURBO]
        assert slot.host_scope == "vast" and slot.client is None and not slot.enabled
        assert pipeline.host_class == "local"
        with pytest.raises(GenerationError, match="generator_disabled"):
            pipeline.select_generator(TURBO)


def test_every_committed_profile_loads_with_the_registry() -> None:
    for name in ("dev.yaml", "linux-h200.yaml", "qwen-image-2-1.example.yaml"):
        resolved = load_runtime_settings("configs/" + name, ROOT)
        assert resolved.settings.generation_pipeline is not None


# --- selection: unknown / disabled / never rerouted -------------------------------------


def test_default_and_named_selection_return_the_requested_generator() -> None:
    raw = profile("dev.yaml")
    enable(raw, "flux2-klein")
    enable(raw, "qwen-image-2.1")
    pipeline = pipeline_of(raw)
    assert pipeline.select_generator()[0] == "flux2-klein"
    assert pipeline.select_generator(None)[0] == "flux2-klein"
    assert pipeline.select_generator("qwen-image-2.1")[0] == "qwen-image-2.1"
    # Override of the profile default: the other generator becomes the default.
    raw["generation_pipeline"]["default_generator"] = "qwen-image-2.1"
    assert pipeline_of(raw).select_generator()[0] == "qwen-image-2.1"


@pytest.mark.parametrize(
    "requested",
    [
        "",
        "unknown",
        "Flux2-Klein",  # case
        " flux2-klein",  # whitespace
        "flux2-klein ",
        "flux2-klein\n",
        "flux2\u2011klein",  # Unicode hyphen look-alike
        "\uff46lux2-klein",  # full-width letter
        "../flux2-klein",
        "flux2-klein/..",
        "a" * 65,
        5,
        True,
        ("flux2-klein",),
        b"flux2-klein",
    ],
)
def test_unknown_generator_id_is_refused_exactly(requested: Any) -> None:
    raw = profile("dev.yaml")
    enable(raw, "flux2-klein")
    with pytest.raises(GenerationError) as error:
        pipeline_of(raw).select_generator(requested)
    assert error.value.code == "generator_unknown" and error.value.status == 400


def test_disabled_generator_is_refused_and_never_rerouted_to_the_default() -> None:
    raw = profile("dev.yaml")
    enable(raw, "flux2-klein")  # the enabled default
    pipeline = pipeline_of(raw)
    for disabled in ("qwen-image-2.1", TURBO):
        with pytest.raises(GenerationError) as error:
            pipeline.select_generator(disabled)
        assert error.value.code == "generator_disabled" and error.value.status == 503


def test_a_disabled_default_is_refused_not_replaced_by_another_generator() -> None:
    raw = profile("dev.yaml")
    enable(raw, "qwen-image-2.1")  # flux2-klein (the default) stays disabled
    pipeline = pipeline_of(raw)
    with pytest.raises(GenerationError, match="generator_disabled"):
        pipeline.select_generator()
    assert pipeline.select_generator("qwen-image-2.1")[0] == "qwen-image-2.1"


@given(st.text(max_size=70))
@example("flux2-klein")
@example("qwen-image-2.1")
@example(TURBO)
def test_property_selection_returns_the_exact_key_or_refuses(requested: str) -> None:
    pipeline = _enabled_dev_pipeline()
    try:
        name, generator = pipeline.select_generator(requested)
    except GenerationError as error:
        assert error.code in {"generator_unknown", "generator_disabled"}
    else:
        assert name == requested and generator is pipeline.generators[requested]


_DEV_ENABLED: list[GenerationPipelineSettings] = []


def _enabled_dev_pipeline() -> GenerationPipelineSettings:
    if not _DEV_ENABLED:
        raw = profile("dev.yaml")
        enable(raw, "flux2-klein")
        _DEV_ENABLED.append(pipeline_of(raw))
    return _DEV_ENABLED[0]


# --- from_resolved resolves per generator id --------------------------------------------


def _resolved_with_enabled(*generator_ids: str) -> Any:
    raw = profile("dev.yaml")
    for generator_id in generator_ids:
        enable(raw, generator_id)
    settings = RuntimeSettings.model_validate(raw)
    resolved = resolve_runtime_settings(settings, ROOT)
    # The enhancer needs the managed VLM pool; this test owns only the generator client.
    return dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"vlm": None})
    )


def test_from_resolved_builds_the_client_of_the_requested_generator() -> None:
    resolved = _resolved_with_enabled("flux2-klein", "qwen-image-2.1")

    async def run() -> tuple[str, str, str]:
        async with AsyncImageGenerationClient.from_resolved(resolved) as default:
            default_model = default.settings.identity["model"]
        async with AsyncImageGenerationClient.from_resolved(
            resolved, generator_id="qwen-image-2.1"
        ) as named:
            named_model = named.settings.identity["model"]
            named_url = named.settings.base_url
        return default_model, named_model, named_url

    default_model, named_model, named_url = asyncio.run(run())
    assert (default_model, named_model) == (FLUX2_MODEL_ID, QWEN21_MODEL_ID)
    assert named_url.endswith(":8102/v1")


def test_from_resolved_refuses_unknown_disabled_and_unconfigured_without_rerouting() -> None:
    resolved = _resolved_with_enabled("flux2-klein")
    with pytest.raises(GenerationError, match="generator_unknown"):
        AsyncImageGenerationClient.from_resolved(resolved, generator_id="nope")
    for disabled in ("qwen-image-2.1", TURBO):
        with pytest.raises(GenerationError, match="generator_disabled"):
            AsyncImageGenerationClient.from_resolved(resolved, generator_id=disabled)
    unconfigured = dataclasses.replace(
        resolved,
        settings=resolved.settings.model_copy(update={"generation_pipeline": None}),
    )
    with pytest.raises(GenerationError, match="generation_not_configured"):
        AsyncImageGenerationClient.from_resolved(unconfigured)
    committed = load_runtime_settings("configs/dev.yaml", ROOT)
    with pytest.raises(GenerationError, match="generator_disabled"):
        AsyncImageGenerationClient.from_resolved(committed)


# --- registry validation ----------------------------------------------------------------


def _client_of(name: str, generator_id: str = "qwen-image-2.1") -> dict[str, Any]:
    return copy.deepcopy(generator_client(profile(name), generator_id))


def test_pipeline_enabled_requires_an_enabled_default_generator() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["enabled"] = True
    with pytest.raises(ValidationError, match="enabled default_generator"):
        pipeline_of(raw)
    enable(raw, "flux2-klein")
    assert pipeline_of(raw).enabled is True


def test_default_generator_must_be_registered_and_well_formed() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["default_generator"] = "missing"
    with pytest.raises(ValidationError, match="not a registered generator"):
        pipeline_of(raw)
    for bad in ("Flux", "", " flux2-klein", "flux2-klein\n", "x" * 65):
        raw["generation_pipeline"]["default_generator"] = bad
        with pytest.raises(ValidationError, match="valid generator id"):
            pipeline_of(raw)


def test_generator_ids_must_match_the_grammar_and_the_registry_is_bounded() -> None:
    import re

    assert re.fullmatch(GENERATOR_ID_PATTERN, "qwen-image-2.1")
    client = _client_of("linux-h200.yaml")
    for bad in ("Qwen", "", "-a", "a b", "a" * 65, "é"):
        raw = generation_pipeline_payload(client, generator_id="ok")
        raw["generators"] = {bad: raw["generators"]["ok"]}
        raw["default_generator"] = bad
        with pytest.raises(ValidationError):
            GenerationPipelineSettings.model_validate(raw)
    many = generation_pipeline_payload(client, generator_id="g0")
    # The registry size is the profile's choice (R3-T93 4E G03): no source count cap.
    many["generators"] = {f"g{i}": many["generators"]["g0"] for i in range(17)}
    # The registry class itself (the config class also demands every later section).
    from image_correction.generation_registry import GenerationPipelineSettings as Registry

    # This switch belongs to orchestration, outside the registry-only schema.
    registry_only = many.copy()
    assert registry_only.pop("dispatch_original_on_planner_schema_rejection") is True
    assert registry_only.pop("dispatch_original_on_local_planner_schema_rejection") is False
    assert registry_only.pop("dispatch_original_on_planner_unavailable") is False
    assert len(Registry.model_validate(registry_only).generators) == 17
    many["generators"] = {}
    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(many)


def test_vast_only_slot_is_enabled_only_on_a_vast_host() -> None:
    # GenerationPipelineSettings.registry_is_consistent refuses an enabled host_scope "vast"
    # slot unless host_class is "vast" (decisions 280, 313(d)).
    raw = profile("linux-h200.yaml")
    slot = raw["generation_pipeline"]["generators"][TURBO]
    assert slot["host_scope"] == "vast"
    # The h200 Qwen route is vLLM-Omni (no traced prompt budget), so the slot borrows FLUX.
    slot["client"] = copy.deepcopy(generator_client(raw, "flux2-klein"))
    slot["prompt_budget"] = copy.deepcopy(
        raw["generation_pipeline"]["generators"]["flux2-klein"]["prompt_budget"]
    )
    slot["batch"] = generator_batch_payload()
    slot["output_geometry"] = generator_output_geometry_payload(slot["client"])
    slot["client"]["request"]["mode"] = "qualification"
    with pytest.raises(ValidationError, match="Vast-only"):
        pipeline_of(raw)
    # A slot declared for any host loads on a local host too.
    slot["host_scope"] = "any"
    assert pipeline_of(raw).select_generator(TURBO)[0] == TURBO
    slot["host_scope"] = "vast"
    raw["generation_pipeline"]["host_class"] = "vast"
    assert pipeline_of(raw).select_generator(TURBO)[0] == TURBO
    # Disabled again (mode disabled) it is allowed anywhere.
    slot["client"]["request"]["mode"] = "disabled"
    raw["generation_pipeline"]["host_class"] = "local"
    assert not pipeline_of(raw).generators[TURBO].enabled


def test_registry_entries_and_the_block_are_strict() -> None:
    raw = profile("dev.yaml")
    base = raw["generation_pipeline"]
    for mutate in (
        lambda b: b.update(unknown_field=1),
        lambda b: b.pop("host_class"),
        lambda b: b.pop("enabled"),
        lambda b: b.pop("n"),
        lambda b: b.update(enabled="false"),
        lambda b: b["generators"]["flux2-klein"].update(kind="gemini"),
        lambda b: b["generators"]["flux2-klein"].update(host_scope="anywhere"),
        lambda b: b["generators"]["flux2-klein"].pop("client"),
        lambda b: b["generators"]["flux2-klein"].update(extra=1),
        lambda b: b.update(host_class="cloud"),
    ):
        changed = copy.deepcopy(base)
        mutate(changed)
        with pytest.raises(ValidationError):
            GenerationPipelineSettings.model_validate(changed)


# --- product n ----------------------------------------------------------------------------


def test_n_default_override_takes_effect_and_large_n_is_admitted() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["n"] = {"default": 3, "when_count_requirement": 3}
    pipeline = pipeline_of(raw)
    assert pipeline.resolve_count() == 3 and pipeline.resolve_count(None) == 3
    # No product maximum (decision 278): the former dev limit 4 no longer refuses.
    assert pipeline.resolve_count(5) == 5 and pipeline.resolve_count(1) == 1
    assert pipeline.resolve_count(MAX_CANDIDATES_PER_JOB) == MAX_CANDIDATES_PER_JOB


def test_n_above_the_former_job_bound_is_admitted() -> None:
    # Decision 278 (review F-1): 65 and every n up to the request parser bound is served.
    pipeline = pipeline_of(profile("dev.yaml"))
    assert pipeline.resolve_count(65) == 65 and pipeline.resolve_count(4_096) == 4_096
    assert MAX_CANDIDATES_PER_JOB == 10_000


def test_n_above_the_request_parser_bound_is_refused_by_name() -> None:
    pipeline = pipeline_of(profile("dev.yaml"))
    with pytest.raises(RequestParserBoundError) as error:
        pipeline.resolve_count(MAX_CANDIDATES_PER_JOB + 1)
    assert error.value.code == "n_exceeds_request_parser_bound" and error.value.status == 400
    assert (error.value.requested, error.value.limit) == (10_001, 10_000)
    assert error.value.detail == "n: 10001 requested, request parser bound 10000"


@pytest.mark.parametrize("n", [0, -1, True, False, 2.0, "2", [2], b"2"])
def test_n_must_be_a_positive_int(n: Any) -> None:
    pipeline = pipeline_of(profile("dev.yaml"))
    with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
        pipeline.resolve_count(n)


def test_n_block_refusals() -> None:
    base = profile("dev.yaml")["generation_pipeline"]
    for n in (
        {"default": 0, "when_count_requirement": 2},
        {"default": PRODUCT_N_SANITY_BOUND + 1, "when_count_requirement": 2},
        {"default": True, "when_count_requirement": 2},
        {"default": 2.0, "when_count_requirement": 2},
        {},
        {"default": 2, "when_count_requirement": 2, "unlimited": True},
        # Decision 929: the count-conditional n is required and validated like the default.
        {"default": 2},
        {"default": 2, "when_count_requirement": 0},
        {"default": 2, "when_count_requirement": True},
        {"default": 2, "when_count_requirement": "3"},
        {"default": 2, "when_count_requirement": None},
        {"default": 2, "when_count_requirement": PRODUCT_N_SANITY_BOUND + 1},
    ):
        changed = copy.deepcopy(base)
        changed["n"] = n
        with pytest.raises(ValidationError):
            GenerationPipelineSettings.model_validate(changed)
    changed = copy.deepcopy(base)
    changed["n"] = {"default": PRODUCT_N_SANITY_BOUND, "when_count_requirement": 1}
    assert GenerationPipelineSettings.model_validate(changed).resolve_count() == 10_000


def test_when_count_requirement_override_raises_only_an_unset_n_on_a_count_ledger() -> None:
    # Decision 929: a non-default profile value (3) takes effect only for an unset n on a
    # count ledger; an explicit n (even 1) is never raised; a no-count ledger keeps the default.
    changed = copy.deepcopy(profile("dev.yaml")["generation_pipeline"])
    changed["n"] = {"default": 1, "when_count_requirement": 3}
    pipeline = GenerationPipelineSettings.model_validate(changed)
    assert pipeline.n.upper_bound() == 3 and pipeline.resolve_count_bound(None) == 3
    assert pipeline.candidate_count(None, count_requirement=True) == (3, "count_requirement")
    assert pipeline.candidate_count(None, count_requirement=False) == (1, "profile_default")
    assert pipeline.candidate_count(1, count_requirement=True) == (1, "explicit_n")
    assert pipeline.resolve_count_bound(1) == 1
    # A value at or below the default never raises (max(default, when_count_requirement)).
    changed["n"] = {"default": 4, "when_count_requirement": 2}
    pipeline = GenerationPipelineSettings.model_validate(changed)
    assert pipeline.candidate_count(None, count_requirement=True) == (4, "profile_default")
    assert pipeline.n.upper_bound() == 4


@pytest.mark.parametrize(
    "n",
    [
        {"default": 2, "when_count_requirement": 2, "max": 4},
        {"default": 2, "when_count_requirement": 2, "max": None},
        {"max": 4},
    ],
)
def test_removed_n_max_is_refused_with_the_migration_message(n: dict[str, Any]) -> None:
    changed = copy.deepcopy(profile("dev.yaml")["generation_pipeline"])
    changed["n"] = n
    with pytest.raises(ValidationError, match=r"n\.max is removed"):
        GenerationPipelineSettings.model_validate(changed)
    assert "decision 278" in REMOVED_N_MAX_MESSAGE


# --- batch: per-generator dispatch window and measured deadline ----------------------------


def _with_batch(**fields: Any) -> dict[str, Any]:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"]["flux2-klein"]["batch"] = generator_batch_payload(
        **fields
    )
    return raw


@functools.cache
def _dev_binding() -> str:
    """The measurement binding of the dev profile's ``flux2-klein`` client."""

    client = pipeline_of(profile("dev.yaml")).generators["flux2-klein"].client
    assert client is not None
    return batch_measurement_binding(client)


def test_batch_overrides_take_effect() -> None:
    digest = "a" * 64
    pipeline = pipeline_of(
        _with_batch(
            status="measured",
            measurement_sha256=digest,
            measured_binding_sha256=_dev_binding(),
            parallel_calls=2,
            seconds_per_call=12.5,
        )
    )
    batch = pipeline.generators["flux2-klein"].batch
    assert batch is not None
    assert (batch.status, batch.measurement_sha256) == ("measured", digest)
    assert (batch.parallel_calls, batch.seconds_per_call) == (2, 12.5)


_MEASURED = {"status": "measured", "measurement_sha256": "a" * 64}


def _measured(**fields: Any) -> dict[str, Any]:
    return {**_MEASURED, "measured_binding_sha256": _dev_binding(), **fields}


COMMITTED_GENERATOR_PROFILES = (
    "dev.yaml",
    "linux-h200.yaml",
    "evaluation/r3-gen-8gb.example.yaml",
    "evaluation/r3-gen-8gb-correction.example.yaml",
    "qwen-image-2-1.example.yaml",
    "external-sglang-qwen-image-2-1.example.yaml",
)


@pytest.mark.parametrize("name", COMMITTED_GENERATOR_PROFILES)
def test_committed_output_geometry_defaults_to_the_existing_request_size(name: str) -> None:
    """R3-REQUEST-V2 B2: a request naming no geometry keeps today's size (342(7))."""

    pipeline = pipeline_of(profile(name))
    clients = 0
    for generator in pipeline.generators.values():
        if not isinstance(generator, GeneratorSettings) or generator.client is None:
            continue
        clients += 1
        geometry = generator.output_geometry
        assert geometry is not None and geometry.default_aspect_ratio == "1:1"
        assert geometry.default_size() == generator.client.request.size
        assert len(geometry.aspect_sizes) > 1
    assert clients >= 1


def test_output_geometry_is_required_exactly_with_a_defined_client() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"]["flux2-klein"].pop("output_geometry")
    with pytest.raises(ValidationError, match="output_geometry is required exactly"):
        pipeline_of(raw)
    raw = profile("dev.yaml")
    generators = raw["generation_pipeline"]["generators"]
    generators[TURBO]["output_geometry"] = copy.deepcopy(
        generators["flux2-klein"]["output_geometry"]
    )
    with pytest.raises(ValidationError, match="output_geometry is required exactly"):
        pipeline_of(raw)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"aspect_sizes": {}}, "at least 1 item"),
        ({"default_aspect_ratio": "5:4"}, "must be a key of aspect_sizes"),
        ({"default_aspect_ratio": None}, "valid string"),
        ({"aspect_sizes": {"1:1": "1024x1024", "4:3": "1024x1024"}}, "not exactly 4:3"),
        ({"aspect_sizes": {"1:1": "1024x1024", "16:9": "1024x512"}}, "not exactly 16:9"),
        ({"aspect_sizes": {"1:1": "1024x1024", "2:2": "1024x1024"}}, "not in lowest terms"),
        # AC-20: not a multiple of the generator's 16; AC-23: above max_side / max_pixels.
        ({"aspect_sizes": {"1:1": "1024x1024", "4:3": "1000x750"}}, "request bounds"),
        ({"aspect_sizes": {"1:1": "1024x1024", "4:3": "2048x1536"}}, "request bounds"),
        ({"aspect_sizes": {"1:1": "1536x1536"}}, "request bounds"),
        ({"aspect_sizes": {"1:1": "32x32"}}, "request bounds"),
        # AC-19: no zero, negative or malformed term reaches a generator.
        ({"aspect_sizes": {"1:1": "0x0"}}, "should match pattern"),
        ({"aspect_sizes": {"1:1": "-512x-512"}}, "should match pattern"),
        ({"aspect_sizes": {"0:1": "1024x1024"}}, "should match pattern"),
        ({"aspect_sizes": {"16/9": "1024x576"}}, "should match pattern"),
        ({"aspect_sizes": {"1:1": "1024X1024"}}, "should match pattern"),
        ({"aspect_sizes": {"1:1": "1024x1024 "}}, "should match pattern"),
        ({"aspect_sizes": {"1:1": [1024, 1024]}}, "valid string"),
        ({"surprise": 1}, "Extra inputs"),
    ],
)
def test_an_output_geometry_outside_its_rules_is_refused_at_load(
    change: dict[str, Any], message: str
) -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"]["flux2-klein"]["output_geometry"].update(change)
    with pytest.raises(ValidationError, match=message):
        pipeline_of(raw)


def test_an_output_geometry_entry_may_differ_from_the_profile_size_inside_the_bounds() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"]["flux2-klein"]["output_geometry"] = {
        "default_aspect_ratio": "16:9",
        "aspect_sizes": {"16:9": "1536x864", "5:4": "1280x1024"},
    }
    generators = pipeline_of(raw).generators
    geometry = generators["flux2-klein"].output_geometry  # type: ignore[union-attr]
    assert geometry is not None and geometry.default_size() == "1536x864"


def test_a_measured_batch_refuses_a_served_size_above_the_measured_pixels() -> None:
    """The measured call time bounds only sizes up to the measured ``request.size``."""

    raw = _with_batch(**_measured())
    geometry = raw["generation_pipeline"]["generators"]["flux2-klein"]["output_geometry"]
    geometry["aspect_sizes"]["16:9"] = "1536x864"  # 1,327,104 pixels > 1024x1024
    with pytest.raises(ValidationError, match="more pixels than the measured"):
        pipeline_of(raw)
    geometry["aspect_sizes"]["16:9"] = "1280x720"
    generator = pipeline_of(raw).generators["flux2-klein"]
    assert isinstance(generator, GeneratorSettings)
    assert size_exceeds_measured_capacity(generator, "1040x1040")
    assert not size_exceeds_measured_capacity(generator, "1024x1024")
    provisional = pipeline_of(profile("dev.yaml")).generators["flux2-klein"]
    assert isinstance(provisional, GeneratorSettings)
    assert not size_exceeds_measured_capacity(provisional, "1536x1024")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"status": "measured"}, "measurement_sha256 is required"),
        ({"measurement_sha256": "a" * 64}, "measurement_sha256 is required"),
        (_MEASURED, "measured_binding_sha256 is required"),
        ({"measured_binding_sha256": "b" * 64}, "measured_binding_sha256 is required"),
        ({**_MEASURED, "measured_binding_sha256": "b" * 64}, "measure it again"),
        ({"seconds_per_call": 3.0}, "needs status measured"),
        ({"parallel_calls": 3}, "cannot exceed client.max_concurrent_requests"),
        ({"parallel_calls": 0}, "greater than or equal to 1"),
        ({"parallel_calls": True}, "valid integer"),
        ({"status": "guessed"}, "provisional"),
        ({**_MEASURED, "measurement_sha256": "A" * 64}, "pattern"),
        ({**_MEASURED, "measured_binding_sha256": "B" * 64}, "pattern"),
        ({**_MEASURED, "seconds_per_call": 0.0}, "greater than 0"),
        ({**_MEASURED, "seconds_per_call": float("inf")}, "finite"),
    ],
)
def test_batch_block_refusals(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        pipeline_of(_with_batch(**fields))


def test_only_a_measured_status_admits_a_call_time() -> None:
    """``GeneratorBatchSettings.measurement_binds_the_values`` gates on ``status`` (decision 369).

    The runtime reads ``seconds_per_call`` (the deadline refusal); ``status`` is the gate that
    admits it only from a live measurement and requires the record digests with it.
    """

    for fields, message in (
        ({"status": "provisional", "seconds_per_call": 3.0}, "needs status measured"),
        ({"status": "measured"}, "measurement_sha256 is required"),
        ({**_measured(), "status": "provisional"}, "required exactly when status"),
    ):
        with pytest.raises(ValidationError, match=message):
            pipeline_of(_with_batch(**fields))
    batch = (
        pipeline_of(_with_batch(**_measured(seconds_per_call=4.0))).generators["flux2-klein"].batch
    )
    assert batch is not None and (batch.status, batch.seconds_per_call) == ("measured", 4.0)


def test_the_flux_batch_binding_keeps_the_bytes_of_the_guidance_mode_profile_key() -> None:
    """Removing the single-value ``guidance_mode`` key leaves measured bindings valid.

    The digest is the one the code before decision 369 computed for the dev profile's
    ``flux2-klein`` client, when the request still carried ``guidance_mode: distilled``.
    """

    assert _dev_binding() == "fb712cb04346c997071b00613b24f26c5da484b28f1b5f0946b564f26d8963b3"


def test_a_stale_measured_binding_sha256_is_refused_by_batch_binds_the_client() -> None:
    """``GeneratorSettings.batch_binds_the_client`` refuses a binding of another backend."""

    with pytest.raises(ValidationError, match="measure it again"):
        pipeline_of(_with_batch(**_measured(measured_binding_sha256="b" * 64)))


def test_batch_is_required_exactly_with_a_defined_client() -> None:
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"]["flux2-klein"].pop("batch")
    with pytest.raises(ValidationError, match="required exactly when client"):
        pipeline_of(raw)
    raw = profile("dev.yaml")
    raw["generation_pipeline"]["generators"][TURBO]["batch"] = generator_batch_payload()
    with pytest.raises(ValidationError, match="required exactly when client"):
        pipeline_of(raw)
    raw = profile("dev.yaml")
    del raw["generation_pipeline"]["generators"]["flux2-klein"]["batch"]["seconds_per_call"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        pipeline_of(raw)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("identity", "model_revision"), "another-revision"),
        (("identity", "runtime_revision"), "another-runtime-build"),
        (("base_url",), "http://127.0.0.1:9999/v1"),
        (("request", "max_n"), 1),
    ],
)
def test_a_measurement_goes_stale_with_the_backend_it_timed(
    path: tuple[str, ...], value: Any
) -> None:
    # Review P3-e: a measured call time binds the runtime, endpoint, identity and request.
    raw = _with_batch(**_measured(seconds_per_call=5.0))
    target = raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError, match="measure it again"):
        pipeline_of(raw)


def test_transport_limits_leave_the_measurement_bound() -> None:
    raw = _with_batch(**_measured(seconds_per_call=5.0))
    client = raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    client["request_timeout_seconds"] = float(client["request_timeout_seconds"]) + 1.0
    batch = pipeline_of(raw).generators["flux2-klein"].batch
    assert batch is not None and batch.measured_binding_sha256 == _dev_binding()


def _measured_generator(parallel_calls: int, seconds: float) -> Any:
    raw = _with_batch(**_measured(parallel_calls=parallel_calls, seconds_per_call=seconds))
    return pipeline_of(raw).generators["flux2-klein"]


@functools.cache
def _base_measured_generator() -> Any:
    return _measured_generator(1, 1.0)


def test_deadline_feasibility_refuses_only_on_a_measured_time() -> None:
    provisional = pipeline_of(profile("dev.yaml")).generators["flux2-klein"]
    # Provisional: never refused by a guess, whatever n.
    check_deadline_feasible(provisional, 64, 32, 1)
    measured = _measured_generator(2, 100.0)
    # 5 calls, 2 in flight: 3 waves of 100 s.
    check_deadline_feasible(measured, 10, 5, 300)
    with pytest.raises(DeadlineInfeasibleError) as error:
        check_deadline_feasible(measured, 10, 5, 299)
    assert error.value.code == "generation_deadline_infeasible" and error.value.status == 400
    assert (error.value.n, error.value.estimate_seconds, error.value.limit_seconds) == (
        10,
        300,
        299,
    )
    assert error.value.detail is not None and "299" in error.value.detail


@given(
    calls=st.integers(min_value=1, max_value=64),
    width=st.integers(min_value=1, max_value=2),
    seconds=st.floats(min_value=0.5, max_value=500.0, allow_nan=False),
    limit=st.integers(min_value=1, max_value=86_400),
)
def test_deadline_feasibility_matches_waves_times_seconds(
    calls: int, width: int, seconds: float, limit: int
) -> None:
    # One validated profile, re-bound per example (model_copy skips re-parsing the YAML).
    base = _base_measured_generator()
    batch = base.batch.model_copy(update={"parallel_calls": width, "seconds_per_call": seconds})
    generator = base.model_copy(update={"batch": batch})
    waves = -(-calls // width)
    if waves * seconds > limit:
        with pytest.raises(DeadlineInfeasibleError):
            check_deadline_feasible(generator, calls, calls, limit)
    else:
        check_deadline_feasible(generator, calls, calls, limit)


# --- chunking: per-call max_n and consecutive seeds -----------------------------------


def test_n5_with_per_call_2_is_three_calls_with_consecutive_seeds() -> None:
    config = text_settings(max_n=2, max_seed=1000)
    calls = plan_generation_calls(config, 5, 100)
    assert calls == (GenerationCall(100, 2), GenerationCall(102, 2), GenerationCall(104, 1))
    seeds = [call.seed + i for call in calls for i in range(call.n)]
    assert seeds == [100, 101, 102, 103, 104] and len(set(seeds)) == 5


def test_chunking_boundaries_and_default_seed() -> None:
    config = text_settings(max_n=2, max_seed=1000, seed=7)
    assert plan_generation_calls(config, 1) == (GenerationCall(7, 1),)
    assert plan_generation_calls(config, 2) == (GenerationCall(7, 2),)
    assert plan_generation_calls(config, 4) == (GenerationCall(7, 2), GenerationCall(9, 2))
    # A per-call limit of the protocol maximum 8 keeps one call for n up to 8.
    wide = text_settings(max_n=8, max_seed=1000)
    assert plan_generation_calls(wide, 8, 0) == (GenerationCall(0, 8),)
    assert plan_generation_calls(wide, 9, 0) == (GenerationCall(0, 8), GenerationCall(8, 1))


@pytest.mark.parametrize(
    ("n", "seed"),
    [(0, 5), (-1, 5), (True, 5), (2.0, 5), (3, -1), (3, True), (3, 99), (1, 100), (3, 98)],
)
def test_chunking_refuses_invalid_n_and_seed_ranges(n: Any, seed: Any) -> None:
    config = text_settings(max_n=2, max_seed=99)
    with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
        plan_generation_calls(config, n, seed)
    # The last seed that still fits is accepted.
    assert plan_generation_calls(config, 3, 97)[-1] == GenerationCall(99, 1)


@given(
    n=st.integers(min_value=1, max_value=PRODUCT_N_SANITY_BOUND),
    per_call=st.integers(min_value=1, max_value=8),
    seed=st.integers(min_value=0, max_value=1_000_000),
)
def test_property_chunks_cover_the_range_once_in_order_within_the_per_call_limit(
    n: int, per_call: int, seed: int
) -> None:
    config = text_settings(max_n=per_call, max_seed=2_000_000, seed=5)
    calls = plan_generation_calls(config, n, seed)
    assert len(calls) == -(-n // per_call)
    assert all(1 <= call.n <= per_call for call in calls)
    seeds = [call.seed + i for call in calls for i in range(call.n)]
    assert seeds == list(range(seed, seed + n))
    # Each call is a request the generator's own normalizer accepts.
    for call in calls:
        normalize_generation({"prompt": "p", "n": call.n, "seed": call.seed}, config)


def test_chunking_respects_the_flux_seed_floor() -> None:
    from test_flux2_generation import policy

    flux = policy(min_seed=10, max_seed=99, seed=10, max_n=2)
    assert plan_generation_calls(flux, 3)[0] == GenerationCall(10, 2)
    with pytest.raises(GenerationError, match="inference_setting_out_of_bounds"):
        plan_generation_calls(flux, 1, 9)


# --- migration of the old root block ------------------------------------------------------


def test_root_generation_block_is_refused_with_a_migration_message(project_tmp: Path) -> None:
    raw = profile("dev.yaml")
    old = generator_client(raw, "qwen-image-2.1")
    del raw["generation_pipeline"]
    raw["generation"] = old
    config_dir = project_tmp / "configs"
    config_dir.mkdir()
    (config_dir / "candidate.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError) as error:
        load_runtime_settings("configs/candidate.yaml", project_tmp)
    assert str(error.value) == LEGACY_GENERATION_MESSAGE
    assert "generation_pipeline.generators" in str(error.value)
    # A direct model validation refuses it as well, never as a silent alias.
    with pytest.raises(ValueError, match=r"generation_pipeline\.generators"):
        RuntimeSettings.model_validate(raw)
    # Declaring both blocks is refused too.
    both = profile("dev.yaml")
    both["generation"] = old
    (config_dir / "candidate.yaml").write_text(yaml.safe_dump(both), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="legacy root generation"):
        load_runtime_settings("configs/candidate.yaml", project_tmp)


def test_a_null_root_generation_key_is_still_the_legacy_block(project_tmp: Path) -> None:
    raw = profile("dev.yaml")
    raw["generation"] = None
    config_dir = project_tmp / "configs"
    config_dir.mkdir()
    (config_dir / "candidate.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="legacy root generation"):
        load_runtime_settings("configs/candidate.yaml", project_tmp)


MODEL_MEMORY_OVERLAY = "configs/overlays/model-memory-pass.example.yaml"


def test_no_committed_profile_or_example_still_declares_the_root_block() -> None:
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if "evaluation" in path.parts:
            continue  # WP8 evaluation settings own a different, unrelated ``generation`` section.
        text = path.read_text(encoding="utf-8")
        assert not any(line.startswith("generation:") for line in text.splitlines()), path
        loaded = yaml.safe_load(text)
        if isinstance(loaded, dict) and "generation_pipeline" in loaded:
            if path.parent == ROUTE_A_OVERLAY.parent and path.name.startswith("route-a-"):
                # The stacked route-A fragments (R3-ROUTE-A-W2, the context, local-VLM and
                # measurement overlays), not profiles: none switches the pipeline on or off, so
                # none may carry the key at all.
                assert "enabled" not in loaded["generation_pipeline"], path
                continue
            if path.relative_to(ROOT).as_posix() == MODEL_MEMORY_OVERLAY:
                # T-E2f: a fragment with only the ``model_memory_pass`` block; it never switches
                # the pipeline on or off, so it may not carry the key.
                assert "enabled" not in loaded["generation_pipeline"], path
                continue
            if path.parent == ROUTE_A_OVERLAY.parent and path.name in {
                C11_SECOND_WINDOW_OVERLAY,
                C11_THIRD_WINDOW_OVERLAY,
            }:
                assert "enabled" not in loaded["generation_pipeline"], path
            if is_partial_overlay(path.relative_to(ROOT).as_posix()):
                continue  # The base profile supplies the pipeline flag.
            assert loaded["generation_pipeline"]["enabled"] is False, path


def test_partial_overlays_are_exempt_from_the_full_pipeline_flag_check() -> None:
    gemini = "configs/overlays/gemini-generator.example.yaml"
    assert not is_partial_overlay(gemini)
    assert is_partial_overlay("configs/overlays/vast-generation.yaml")
    assert is_partial_overlay("D:\\repo\\configs\\overlays\\vast-edit.yaml")
    assert is_partial_overlay(f"configs/overlays/{C11_SECOND_WINDOW_OVERLAY}")
    assert is_partial_overlay(f"configs/overlays/{C11_THIRD_WINDOW_OVERLAY}")
    openai = f"configs/overlays/{OPENAI_VISION_OVERLAY}"
    assert is_partial_overlay(openai)
    fragment = yaml.safe_load((ROOT / openai).read_text(encoding="utf-8"))
    assert "enabled" not in fragment["generation_pipeline"]
    laptop_3 = yaml.safe_load(
        (ROOT / f"configs/overlays/{C11_THIRD_WINDOW_OVERLAY}").read_text(encoding="utf-8")
    )
    assert set(laptop_3["generation_pipeline"]) == {
        "named_claude_verification",
        "named_claude_verification_max_n",
        "part_instruction",
    }
    assert laptop_3["generation_pipeline"]["part_instruction"] is None
    for other in (
        "configs/overlays/route-a-generation.example.yaml",
        "configs/overlays/vast-notes.txt",
        "configs/vast-generation.yaml",
        "configs/overlays/sub/vast-generation.yaml",
        "overlays/vast-generation.yaml",
    ):
        assert not is_partial_overlay(other), other
    # The sweep above reaches this file, so its pipeline stays off like every committed profile.
    loaded = yaml.safe_load((ROOT / gemini).read_text(encoding="utf-8"))
    assert loaded["generation_pipeline"]["enabled"] is False


def test_profile_without_the_block_omits_it_from_dumps() -> None:
    resolved = load_runtime_settings("configs/services/correction.example.yaml", ROOT)
    assert resolved.settings.generation_pipeline is None
    assert "generation_pipeline" not in resolved.settings.model_dump(mode="json")


# --- registry-driven binding of enabled generators ----------------------------------------


def test_each_enabled_generator_is_bound_to_its_own_listener_and_identity() -> None:
    raw = profile("dev.yaml")
    enable(raw, "flux2-klein")
    enable(raw, "qwen-image-2.1")
    settings = RuntimeSettings.model_validate(raw)
    assert [c.identity["model"] for c in settings.enabled_generation_clients()] == [
        FLUX2_MODEL_ID,
        QWEN21_MODEL_ID,
    ]
    # A wrong identity on the second generator is refused although the first is correct.
    generator_client(raw, "qwen-image-2.1")["identity"]["model"] = "wrong"
    with pytest.raises(ValueError, match="identity differs"):
        RuntimeSettings.model_validate(raw)
    # A disabled generator is not bound, so the same edit is accepted while it is off.
    generator_client(raw, "qwen-image-2.1")["request"]["mode"] = "disabled"
    assert len(RuntimeSettings.model_validate(raw).enabled_generation_clients()) == 1


def test_loopback_inventory_lists_every_enabled_generator_once() -> None:
    from image_correction.config import _loopback_outbound_destinations

    raw = profile("dev.yaml")
    enable(raw, "flux2-klein")
    enable(raw, "qwen-image-2.1")
    settings = RuntimeSettings.model_validate(raw)
    inventory = _loopback_outbound_destinations(settings)
    for client in settings.enabled_generation_clients():
        assert sum(item is client for item in inventory) == 1


def test_enhancement_evidence_is_required_for_every_enabled_managed_generator(
    tmp_path: Path,
) -> None:
    from test_vlm_selection_a2 import generation_root

    root, raw = generation_root(tmp_path, ["prompt", "enhanced_prompt"])
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    bind_used_roles(raw)
    resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    # A second enabled managed generator on the same listener, without qualification
    # evidence, is refused even though the first one lists enhanced_prompt.
    second = copy.deepcopy(generator_client(raw))
    second["request"].update(mode="qualification", evidence_path=None, evidence_sha256=None)
    raw["generation_pipeline"]["generators"]["qwen-second"] = {
        "kind": "openai_images",
        "host_scope": "any",
        "client": second,
        "prompt_budget": generator_prompt_budget_payload(second),
        "batch": generator_batch_payload(),
        "output_geometry": generator_output_geometry_payload(second),
    }
    settings = RuntimeSettings.model_validate(raw)
    assert len(settings.enabled_generation_clients()) == 2
    with pytest.raises(ConfigurationError, match="enhanced_prompt"):
        resolve_runtime_settings(settings, root)
    # Disabling the second generator again removes the requirement.
    second["request"]["mode"] = "disabled"
    resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)


def test_c01_an_external_generator_registered_first_does_not_skip_a_later_managed_one(
    tmp_path: Path,
) -> None:
    """The h200 order: an enabled external generator precedes the managed one. The evidence
    loop must ``continue`` past the external entry, not stop at it."""

    from test_vlm_selection_a2 import generation_root

    root, raw = generation_root(tmp_path, ["prompt"])
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    bind_used_roles(raw)
    external = _client_of("external-sglang-qwen-image-2-1.example.yaml")
    external["request"].update(mode="qualification", evidence_path=None, evidence_sha256=None)
    generators = raw["generation_pipeline"]["generators"]
    raw["generation_pipeline"]["generators"] = {
        "qwen-external": {
            "kind": "openai_images",
            "host_scope": "any",
            "client": external,
            "prompt_budget": generator_prompt_budget_payload(external),
            "batch": generator_batch_payload(),
            "output_geometry": generator_output_geometry_payload(external),
        },
        **generators,
    }
    settings = RuntimeSettings.model_validate(raw)
    runtimes = [item.runtime for item in settings.enabled_generation_clients()]
    assert runtimes[0] != "managed_weellm" and "managed_weellm" in runtimes
    with pytest.raises(ConfigurationError, match="enhanced_prompt"):
        resolve_runtime_settings(settings, root)
