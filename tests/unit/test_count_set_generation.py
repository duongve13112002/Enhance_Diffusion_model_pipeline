"""Tests for the count-verifier set generation tooling (R-073, R-253, R-252; R3-COUNT-SET-GEN).

CPU only: tiny synthetic PNGs from a labelled test double replace the FLUX.2 listener; nothing
here loads a model, opens a network connection to a generator or calls a paid service.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import html
import importlib.util
import io
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.count_qualification import (
    ClaimLabel,
    load_set,
    noun_binding_problem,
    registered_label,
    set_digest,
)
from image_correction.image_generation import GenerationError
from image_correction.paths import ProjectPaths
from tests.support.tracked_configs import copy_tracked_tree

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def registered(item: Any, spec: Any, source: int) -> tuple[str, int]:
    """The kind and total a ladder item registers as a /3 label (structure only, no grammar),
    with the case's plan-authored noun quote (decision 637)."""

    return registered_label(
        ClaimLabel(
            text=item.text,
            kind=item.kind,
            expected_total=item.expected_total,
            noun_quote=spec.noun_quote,
        ),
        spec.entity,
        source,
    )


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gen = _load("generate_count_sets_under_test", _SCRIPTS / "r3_e2e" / "generate_count_sets.py")
qualification = _load(
    "count_verifier_qualification_under_test", _SCRIPTS / "count_verifier_qualification.py"
)

EXAMPLE_PLAN = Path(__file__).resolve().parents[2] / "configs/evaluation"
EXAMPLE_PLAN = EXAMPLE_PLAN / "count-verifier-generation-plan.example.json"
TEST_SIZE = "64x64"
GENERATOR = gen.GeneratorBinding(
    "flux2-klein",
    {
        "provider_id": "test-provider",
        "model": "test-model",
        "model_revision": "r1",
        "runtime_revision": "rt1",
    },
)
PLAN_PATH = "configs/evaluation/plan.json"
RESOURCE_PATH = "scripts/r3_e2e/count_resources.example.json"


def example_document() -> dict[str, Any]:
    return {
        **json.loads(EXAMPLE_PLAN.read_text(encoding="utf-8")),
        "resources": resource_settings().model_dump(),
    }


def resource_settings():
    return gen.GeneratorResources.model_validate_json(
        (_SCRIPTS.parent / RESOURCE_PATH).read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("key", ["max_image_bytes", "max_seed", "max_validation_errors"])
def test_every_generator_resource_value_is_required_and_overridable(key):
    raw = resource_settings().model_dump()
    raw[key] = 5_000_000_000
    assert getattr(gen.GeneratorResources.model_validate(raw), key) == raw[key]
    del raw[key]
    with pytest.raises(ValueError):
        gen.GeneratorResources.model_validate(raw)


@pytest.mark.parametrize(
    "key,value",
    [
        ("max_image_bytes", 0),
        ("max_image_bytes", True),
        ("max_seed", -1),
        ("max_seed", False),
        ("max_validation_errors", 0),
    ],
)
def test_invalid_generator_resource_values_refuse(key, value):
    with pytest.raises(ValueError):
        gen.GeneratorResources.model_validate({**resource_settings().model_dump(), key: value})


def test_generator_cli_requires_resource_profile_before_any_action(monkeypatch):
    monkeypatch.setattr(
        gen, "run", lambda *_: pytest.fail("missing resource profile must refuse first")
    )
    with pytest.raises(SystemExit) as caught:
        gen.main(["--project-root", ".", "--plan", "not-read.json", "--dry-run"])
    assert caught.value.code == 2


def test_validation_report_limit_is_effective():
    args = gen._parser().parse_args(
        [
            "--project-root",
            ".",
            "--plan",
            "unused.json",
            "--resource-config",
            "unused.json",
            "--size",
            "invalid-size",
            "--chunk-size",
            "0",
        ]
    )
    messages = []
    for limit in (1, 3):
        resources = gen.GeneratorResources.model_validate(
            {**resource_settings().model_dump(), "max_validation_errors": limit}
        )
        with pytest.raises(gen.PlanError) as error:
            gen._override(
                gen.Defaults.model_validate(example_document()["defaults"]),
                args,
                resources=resources,
            )
        messages.append(str(error.value))
    assert len(messages[1]) > len(messages[0])


def test_resource_file_is_required_contained_and_bound_to_the_plan(project):
    paths = ProjectPaths(project)
    assert gen.load_resources(paths, RESOURCE_PATH) == resource_settings()
    with pytest.raises(gen.PlanError):
        gen.load_resources(paths, "../outside.json")
    changed = gen.GeneratorResources.model_validate(
        {**resource_settings().model_dump(), "max_image_bytes": 1}
    )
    with pytest.raises(gen.PlanError, match="generator_resources_mismatch"):
        gen.load_plan(paths, PLAN_PATH, resources=changed)


def make_png(seed: int, size: str = TEST_SIZE) -> bytes:
    """A tiny PNG whose pixels encode the seed, so every image has its own digest."""

    width, height = (int(part) for part in size.split("x"))
    colour = (seed % 256, (seed // 256) % 256, (seed // 65536) % 256)
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buffer, format="PNG")
    return buffer.getvalue()


async def fake_generate(prompt: str, seed: int, size: str) -> Any:
    """Labelled test double of the FLUX.2 listener (never reported as live inference)."""

    return gen.GeneratedImage(make_png(seed, size), True)


async def no_cool() -> float:
    return 0.0


@pytest.fixture
def project(tmp_path: Path) -> Path:
    document = example_document()
    document["defaults"]["size"] = TEST_SIZE
    target = tmp_path / PLAN_PATH
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    resource_path = tmp_path / RESOURCE_PATH
    resource_path.parent.mkdir(parents=True, exist_ok=True)
    resource_path.write_text(resource_settings().model_dump_json(), encoding="utf-8")
    # A project root holds its language tables; the scripts read them from there.
    copy_tracked_tree(_SCRIPTS.parent, tmp_path, "configs/languages")
    return tmp_path


def load_plan(project: Path) -> Any:
    return gen.load_plan(ProjectPaths(project), PLAN_PATH, resources=resource_settings())


def generate_everything(project: Path, *, include_edit: tuple[str, ...] = ()) -> Any:
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    jobs = gen.classify_jobs(
        plan, layout, paths, gen.jobs_of(plan, layout, include_edit=include_edit), size=TEST_SIZE
    )
    result = asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            fake_generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=no_cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    assert result.failure is None
    return result


def planned_counts(plan: Any) -> dict[str, int]:
    return {image.image_id: image.planned_count for cycle in plan.cycles for image in cycle.images}


def write_filled_csv(
    project: Path, plan: Any, counts: dict[str, int], name: str = "filled.csv"
) -> str:
    """The user's job: take the review CSV and type a count for every image."""

    path = project / "runs" / "count-verifier" / plan.set_id / "review.csv"
    rows = gen.read_csv_rows(path, gen.COUNT_COLUMNS, "review CSV")
    for row in rows:
        row["source_count"] = str(counts[Path(row["source_image"]).stem])
        row["candidate_count"] = str(counts[Path(row["candidate_image"]).stem])
    target = project / "runs" / "count-verifier" / plan.set_id / name
    target.write_bytes(gen.write_csv(rows, gen.COUNT_COLUMNS))
    return f"runs/count-verifier/{plan.set_id}/{name}"


@pytest.fixture
def reviewed(project: Path) -> tuple[Path, Any]:
    generate_everything(project)
    plan = load_plan(project)
    gen.command_review(plan, ProjectPaths(project), None)
    return project, plan


# Plan layout -------------------------------------------------------------------------------


def test_example_plan_layout() -> None:
    plan = gen.Plan.model_validate(example_document())
    sizes = sorted(len(cycle.images) for cycle in plan.cycles)
    assert sum(sizes) == 60
    assert sizes == [6, 6, 6, 7, 7, 7, 7, 7, 7]
    assert {cycle.entity_kind for cycle in plan.cycles} == {
        "cups",
        "apples",
        "birds",
        "books",
        "chairs",
        "candles",
        "eggs",
        "people",
        "cars",
    }
    counts = [image.planned_count for cycle in plan.cycles for image in cycle.images]
    assert set(counts) == set(range(9))
    assert (
        max(counts.count(value) for value in range(9))
        - min(counts.count(value) for value in range(9))
        <= 1
    )
    tags = {image.tag for cycle in plan.cycles for image in cycle.images}
    assert {"distractor", "occlusion"} <= tags


def test_every_image_is_the_candidate_of_exactly_one_case_with_a_different_source() -> None:
    plan = gen.Plan.model_validate(example_document())
    cases = gen.plan_cases(plan)
    assert len(cases) == 60
    candidates = [case.candidate.image_id for case in cases]
    assert sorted(candidates) == sorted(
        image.image_id for cycle in plan.cycles for image in cycle.images
    )
    assert len(set(candidates)) == 60
    for case in cases:
        assert case.source.image_id != case.candidate.image_id
        assert case.source.planned_count != case.candidate.planned_count
    for cycle in plan.cycles:
        by_candidate = {case.candidate.image_id: case.source.image_id for case in cases}
        ids = [image.image_id for image in cycle.images]
        for index, image_id in enumerate(ids):
            assert by_candidate[image_id] == ids[index - 1]
        assert by_candidate[ids[0]] == ids[-1]  # the wrap-around


def test_languages_and_claim_kinds_are_covered_and_every_claim_reads() -> None:
    plan = gen.Plan.model_validate(example_document())
    cases = gen.plan_cases(plan)
    assert {case.spec.language for case in cases} == {"en", "vi", "de", "fr", "es", "ja"}
    kinds: set[str] = set()
    for case in cases:
        ladder = gen.claim_ladder(
            case.spec, plan.claim_forms, case.source.planned_count, case.candidate.planned_count
        )
        assert [item.text for item in ladder] == list(case.spec.claims)
        for item in ladder:
            kind, _ = registered(item, case.spec, case.source.planned_count)
            kinds.add(kind)
    assert kinds == {"total", "relative"}
    gen.check_claims_readable(plan)


def test_the_example_has_a_hand_authored_noun_unlike_its_entity() -> None:
    # Decision 644 (P3-2): no equality between ``noun_quote`` and ``entity``. The example data
    # carries one case whose noun differs from its entity; both stay plan-authored values and the
    # noun is one exact NFC span of every claim (the load-time ``ClaimLabel`` check).
    plan = gen.Plan.model_validate(example_document())
    unlike = [case for case in gen.plan_cases(plan) if case.spec.noun_quote != case.spec.entity]
    assert [case.candidate.image_id for case in unlike] == ["cups-07"]
    spec = unlike[0].spec
    assert (spec.entity, spec.noun_quote) == ("red cups", "cups")
    assert all(noun_binding_problem(claim, spec.noun_quote) is None for claim in spec.claims)
    gen.check_claims_readable(plan)


def test_the_eleven_edit_entries_and_their_reuse() -> None:
    plan = gen.Plan.model_validate(example_document())
    assert len(plan.edit_sources) == 11
    generated = [edit.case_id for edit in plan.edit_sources if edit.reuse is None]
    assert generated == ["edit-rel-007", "edit-batch-011"]
    jobs = gen.jobs_of(plan, gen.layout_of(plan))
    assert len(jobs) == 62
    assert sum(job.kind == "edit" for job in jobs) == 2


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda d: d["cycles"][0]["images"][1].update(
                image_id=d["cycles"][0]["images"][0]["image_id"]
            ),
            "unique",
        ),
        (
            lambda d: d["cycles"][0]["images"][1].update(seed=d["cycles"][0]["images"][0]["seed"]),
            "own seed",
        ),
        (lambda d: d["cycles"][0]["images"].pop(), "below min_candidate_images"),
        (lambda d: d["cycles"][0]["images"][1].update(planned_count=3), "consecutive counts"),
        (lambda d: d["cycles"][0]["images"][2]["case"]["claims"].append("9 cups"), "claims differ"),
        (lambda d: d["cycles"][0]["images"][2]["case"].update(language="xx"), "no claim forms"),
        (
            lambda d: d["cycles"][0]["images"][2]["case"].update(entity=""),
            "String should have at least",
        ),
        (lambda d: d["defaults"].update(reseed_stride=5), "reseed_stride"),
        (lambda d: d["defaults"].update(size="big"), "WIDTHxHEIGHT"),
        (lambda d: d["defaults"].update(chunk_size=0), "greater than or equal"),
        (lambda d: d["edit_sources"][0].update(start_count=8), "no planned count image serves"),
        (lambda d: d["edit_sources"][0]["reuse"].update(entity_kind="trains"), "unknown entity"),
        (lambda d: d["edit_sources"][0].update(start_count=None), "without a start count"),
        (lambda d: d["claim_forms"]["en"].update(total="{n} things"), "{noun}"),
        (lambda d: d.update(extra=1), "Extra inputs"),
    ],
)
def test_plan_refusals(mutate: Any, message: str) -> None:
    document = example_document()
    mutate(document)
    with pytest.raises(Exception, match=message):
        gen.Plan.model_validate(document)


RUN_VALUES_WITHOUT_CEILING = {
    "chunk_size": 5000,
    "image_timeout_seconds": 200000.0,
    "image_retries": 50,
    "cool_max_wait_seconds": 200000.0,
    "cool_poll_seconds": 7200.0,
    "gpu_index": 200,
    "listener_start_timeout_seconds": 7200.0,
    "listener_poll_seconds": 300.0,
    "listener_stop_seconds": 3600.0,
    "max_regenerations": 12,
    "min_candidate_images": 1,
}


@pytest.mark.parametrize(("field", "value"), RUN_VALUES_WITHOUT_CEILING.items())
def test_run_values_have_no_source_ceiling(field: str, value: Any) -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): the former 1000/86400/10/3600/63/8 ceilings are gone."""

    defaults = example_document()["defaults"]
    defaults[field] = value
    if field == "max_regenerations":
        defaults["reseed_stride"] = 1_000_000
    assert getattr(gen.Defaults.model_validate(defaults), field) == value


@pytest.mark.parametrize("field", RUN_VALUES_WITHOUT_CEILING)
def test_run_values_refuse_invalid_numbers_and_a_missing_value(field: str) -> None:
    defaults = example_document()["defaults"]
    invalid_values: list[Any] = [-1, None, float("nan"), float("inf")]
    if isinstance(RUN_VALUES_WITHOUT_CEILING[field], int):  # the integer fields are strict
        invalid_values += ["1", True]
    for invalid in invalid_values:
        with pytest.raises(ValidationError):
            gen.Defaults.model_validate({**defaults, field: invalid})
    del defaults[field]
    with pytest.raises(ValidationError, match=field):
        gen.Defaults.model_validate(defaults)


def test_seed_budget_comes_from_the_explicit_resource_profile() -> None:
    document = example_document()
    original = gen.Plan.model_validate(document)
    document["resources"]["max_seed"] = max(
        image.seed for cycle in original.cycles for image in cycle.images
    )
    with pytest.raises(ValueError, match="seed range"):
        gen.Plan.model_validate(document)
    document["resources"]["max_seed"] = 5_000_000_000
    assert gen.Plan.model_validate(document).resources.max_seed == 5_000_000_000


def test_two_reusers_need_two_distinct_images() -> None:
    document = example_document()
    cups = next(cycle for cycle in document["cycles"] if cycle["entity_kind"] == "cups")
    # Turning the second count-3 cups image into another count removes the second reuse target.
    second = [image for image in cups["images"] if image["planned_count"] == 3][1]
    second["tag"] = "plain"
    with pytest.raises(Exception, match="no planned count image serves"):
        gen.Plan.model_validate(document)


def test_a_total_claim_needs_a_language_with_a_total_form() -> None:
    document = example_document()
    case = next(
        image["case"]
        for cycle in document["cycles"]
        for image in cycle["images"]
        if image["case"]["language"] == "ja"
    )
    case["claim_kinds"] = ["total", "relative"]
    with pytest.raises(Exception, match="no total claim form"):
        gen.Plan.model_validate(document)


def test_a_claim_that_does_not_quote_its_entity_is_caught_by_the_label_check() -> None:
    document = example_document()
    # A combining mark glued to the noun composes under NFC ("cups" + U+0301 reads "cupś"), so
    # the entity is no exact-NFC quote of the claim (binding has no word-edge rule, so a plain
    # suffix such as "cupsish" still quotes "cups").
    document["claim_forms"]["en"]["total"] = "{n} {noun}́"
    new_forms = {
        name: gen.ClaimForm.model_validate(form) for name, form in document["claim_forms"].items()
    }
    for cycle in document["cycles"]:
        images = cycle["images"]
        for index, image in enumerate(images):
            spec = gen.CaseSpec.model_validate({**image["case"], "claims": ["x"]})
            ladder = gen.claim_ladder(
                spec, new_forms, images[index - 1]["planned_count"], image["planned_count"]
            )
            image["case"]["claims"] = [item.text for item in ladder]
    plan = gen.Plan.model_validate(document)
    with pytest.raises(gen.PlanError, match="does not quote the entity"):
        gen.check_claims_readable(plan)


def test_plan_loader_refuses_a_path_outside_the_project(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    (tmp_path / "plan.json").write_text("{}", encoding="utf-8")
    with pytest.raises(gen.PlanError, match="refused"):
        gen.load_plan(
            ProjectPaths(tmp_path / "root"), "../plan.json", resources=resource_settings()
        )


def test_plan_json_duplicate_keys_and_non_finite_numbers_are_refused(project: Path) -> None:
    target = project / PLAN_PATH
    target.write_text('{"set_id": "a", "set_id": "b"}', encoding="utf-8")
    with pytest.raises(gen.PlanError, match="duplicate JSON key"):
        load_plan(project)
    target.write_text('{"set_id": NaN}', encoding="utf-8")
    with pytest.raises(gen.PlanError, match="non-finite"):
        load_plan(project)


# Claim ladder ------------------------------------------------------------------------------


def _spec(**changes: Any) -> Any:
    values: dict[str, Any] = {
        "language": "en",
        "entity": "cups",
        # Test-only plan data: the author's noun quote (a caller changing entity states its own).
        "noun_quote": "cups",
        "numerals": "digits",
        "claim_kinds": ["total", "relative"],
        "claims": ["x"],
    }
    values.update(changes)
    return gen.CaseSpec.model_validate(values)


def forms() -> dict[str, Any]:
    return {
        name: gen.ClaimForm.model_validate(form)
        for name, form in example_document()["claim_forms"].items()
    }


def test_ladder_matches_the_documented_example() -> None:
    ladder = gen.claim_ladder(_spec(), forms(), 2, 3)
    assert [item.text for item in ladder] == [
        "2 cups",
        "3 cups",
        "4 cups",
        "add 1 more cups",
        "add 2 more cups",
    ]


def test_word_numerals_are_explicit_case_records_in_any_language() -> None:
    spec = _spec(
        numerals="words",
        claim_kinds=["total"],
        claim_numerals=[
            {"value": 2, "quote": "duo"},
            {"value": 3, "quote": "три"},
            {"value": 4, "quote": "四"},
        ],
    )
    ladder = gen.claim_ladder(spec, forms(), 2, 3)
    assert [item.text for item in ladder] == ["duo cups", "три cups", "四 cups"]
    assert [item.expected_total for item in ladder] == [2, 3, 4]


def test_a_words_case_needs_exact_numeric_records_instead_of_a_dictionary() -> None:
    document = example_document()
    case = next(
        image["case"]
        for cycle in document["cycles"]
        for image in cycle["images"]
        if image["case"]["numerals"] == "words"
    )
    del case["claim_numerals"]
    with pytest.raises(ValueError, match="explicit claim_numerals"):
        gen.Plan.model_validate(document)
    form = {**example_document()["claim_forms"]["en"], "number_words": ["zero", "one"]}
    with pytest.raises(ValueError, match="Extra inputs"):
        gen.ClaimForm.model_validate(form)


@pytest.mark.parametrize("quote", ["", " one", "one ", "{n}", "a}"])
def test_a_claim_numeral_quote_is_exact_and_not_a_template(quote: str) -> None:
    with pytest.raises(ValueError):
        gen.ClaimNumeral(value=2, quote=quote)


@pytest.mark.parametrize(
    "records",
    [
        [],
        [{"value": 9, "quote": "two"}],
        [{"value": 2, "quote": "two"}, {"value": 3, "quote": "three"}],
        [
            {"value": 2, "quote": "two"},
            {"value": 3, "quote": "three"},
            {"value": 4, "quote": "four"},
            {"value": 5, "quote": "five"},
        ],
    ],
)
def test_claim_numeral_bindings_refuse_missing_wrong_or_unused_records(records: list[Any]) -> None:
    spec = _spec(numerals="words", claim_kinds=["total"], claim_numerals=records)
    with pytest.raises(ValueError, match="claim_numerals"):
        gen.claim_ladder(spec, forms(), 2, 3)


@given(index=st.integers(0, 2), delta=st.integers(1, 100))
def test_property_each_authored_span_binds_its_own_numeric_value(index: int, delta: int) -> None:
    records = [
        {"value": value, "quote": quote}
        for value, quote in zip((2, 3, 4), ("甲", "β", "Ж"), strict=True)
    ]
    records[index]["value"] = (2, 3, 4)[index] + delta
    spec = _spec(numerals="words", claim_kinds=["total"], claim_numerals=records)
    with pytest.raises(ValueError, match="bind each claim"):
        gen.claim_ladder(spec, forms(), 2, 3)


def _model_numerals(spec: Any, source: int, target: int) -> Any:
    if spec.numerals != "words":
        return spec
    digits = spec.model_copy(update={"numerals": "digits", "claim_numerals": None})
    records = []
    for item in gen.claim_ladder(digits, forms(), source, target):
        value = item.expected_total if item.kind == "total" else abs(item.expected_total - source)
        records.append(gen.ClaimNumeral(value=value, quote=f"spoken-{value}"))
    return spec.model_copy(update={"claim_numerals": tuple(records)})


def test_ladder_edges() -> None:
    zero_target = gen.claim_ladder(_spec(), forms(), 3, 0)
    assert [item.text for item in zero_target] == ["1 cups", "remove 2 cups"]
    zero_source = gen.claim_ladder(_spec(), forms(), 0, 4)
    assert all(item.kind == "total" for item in zero_source)
    assert gen.claim_ladder(_spec(claim_kinds=["relative"]), forms(), 0, 4) == ()
    words = gen.claim_ladder(
        _spec(
            numerals="words",
            claim_kinds=["total"],
            claim_numerals=[
                {"value": 1, "quote": "one"},
                {"value": 2, "quote": "two"},
                {"value": 3, "quote": "three"},
            ],
        ),
        forms(),
        1,
        2,
    )
    assert [item.text for item in words] == ["one cups", "two cups", "three cups"]
    top = gen.claim_ladder(_spec(claim_kinds=["total"]), forms(), 1, 999)
    assert [item.expected_total for item in top] == [998, 999, 1000]


_NOUNS = {
    "en": "cups",
    "de": "Tassen",
    "fr": "tasses",
    "es": "tazas",
    "vi": "ly",
}


@given(
    language=st.sampled_from(sorted(_NOUNS)),
    source=st.integers(0, 12),
    candidate=st.integers(0, 12),
    words=st.booleans(),
)
def test_every_ladder_claim_reads_back_as_the_ladder_intends(
    language: str, source: int, candidate: int, words: bool
) -> None:
    spec = _spec(
        language=language,
        entity=_NOUNS[language],
        noun_quote=_NOUNS[language],
        numerals="words" if words and language == "en" else "digits",
    )
    for item in gen.claim_ladder(
        _model_numerals(spec, source, candidate), forms(), source, candidate
    ):
        assert registered(item, spec, source) == (item.kind, item.expected_total)
        if item.kind == "relative":
            assert item.expected_total != source


@given(candidate=st.integers(0, 40), source=st.integers(1, 40))
def test_japanese_ladder_is_relative_only_and_readable(candidate: int, source: int) -> None:
    spec = _spec(language="ja", entity="コップ", noun_quote="コップ", claim_kinds=["relative"])
    for item in gen.claim_ladder(
        _model_numerals(spec, source, candidate), forms(), source, candidate
    ):
        assert item.kind == "relative"
        assert registered(item, spec, source) == ("relative", item.expected_total)


# Counts typed by the user ---------------------------------------------------------------------


@given(st.text(max_size=8))
def test_parse_count_accepts_exactly_ascii_digits_up_to_999(text: str) -> None:
    accepted = text.isascii() and text.isdigit() and 1 <= len(text) <= 3
    if accepted:
        assert gen.parse_count(text, "x") == int(text)
    else:
        with pytest.raises(gen.PlanError):
            gen.parse_count(text, "x")


@pytest.mark.parametrize(
    "text",
    ["", " ", "-1", "+3", "3.0", "1e1", "1,000", "\u0663", "\uff11", "three", "0x3", "3 "],
)
def test_parse_count_refusals(text: str) -> None:
    with pytest.raises(gen.PlanError):
        gen.parse_count(text, "x")


# Generation, resume and chunks ----------------------------------------------------------------


def test_generation_writes_every_image_and_a_manifest(project: Path) -> None:
    result = generate_everything(project)
    plan = load_plan(project)
    assert len(result.written) == 62
    layout = gen.layout_of(plan)
    manifest = json.loads((project / layout.manifest).read_text(encoding="utf-8"))
    assert manifest["schema"] == gen.GENERATION_MANIFEST_SCHEMA
    assert len(manifest["images"]) == 60
    first = next(iter(manifest["images"].values()))
    data = (project / first["file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == first["sha256"]
    assert Image.open(io.BytesIO(data)).size == (64, 64)
    assert (project / layout.edit_image("edit-batch-011")).is_file()
    assert (project / layout.edit_image("edit-rel-007")).is_file()
    assert not (project / layout.edit_image("edit-rel-001")).exists()
    assert not list(project.rglob(".*.partial"))


def test_configured_image_read_limit_has_an_effect(project: Path):
    generate_everything(project)
    plan = load_plan(project)
    constrained = plan.model_copy(
        update={
            "resources": gen.GeneratorResources(
                max_image_bytes=1, max_seed=plan.resources.max_seed, max_validation_errors=3
            )
        }
    )
    with pytest.raises(gen.PlanError):
        gen.classify_jobs(
            constrained,
            gen.layout_of(constrained),
            ProjectPaths(project),
            gen.jobs_of(constrained, gen.layout_of(constrained)),
            size=TEST_SIZE,
        )


def test_resume_skips_done_images_and_continues_after_an_interruption(project: Path) -> None:
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    calls: list[int] = []

    async def counting(prompt: str, seed: int, size: str) -> Any:
        calls.append(seed)
        return await fake_generate(prompt, seed, size)

    def run(limit: int | None) -> Any:
        jobs = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
        return asyncio.run(
            gen.run_generation(
                plan,
                layout,
                paths,
                jobs,
                counting,
                size=TEST_SIZE,
                chunk_size=10,
                timeout=30,
                retries=0,
                cool=no_cool,
                limit=limit,
                generator=GENERATOR,
                log=lambda record: None,
            )
        )

    first = run(25)
    assert len(first.written) == 25 and len(calls) == 25
    second = run(None)
    assert len(second.skipped) == 25 and len(second.written) == 37
    assert len(calls) == 62 and len(set(calls)) == 62
    third = run(None)
    assert third.written == [] and len(calls) == 62


def test_a_modified_image_is_a_conflict_and_is_never_overwritten(project: Path) -> None:
    generate_everything(project)
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    target = project / layout.image("cups-02")
    target.write_bytes(make_png(7))
    jobs = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
    assert [job.key for job in jobs if job.state == "conflict"] == ["cups-02"]
    before = target.read_bytes()
    result = asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            fake_generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=no_cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    assert result.written == [] and target.read_bytes() == before


def test_regenerate_replaces_one_image_with_a_new_seed(project: Path) -> None:
    generate_everything(project)
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    old = (project / layout.image("cups-02")).read_bytes()
    jobs = gen.classify_jobs(
        plan,
        layout,
        paths,
        gen.jobs_of(plan, layout),
        size=TEST_SIZE,
        regenerate=frozenset({"cups-02"}),
    )
    pending = [job for job in jobs if job.state == "pending"]
    assert [job.key for job in pending] == ["cups-02"] and pending[0].attempt == 1
    result = asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            fake_generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=no_cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    assert result.written == ["cups-02"]
    new = (project / layout.image("cups-02")).read_bytes()
    assert new != old
    again = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
    assert all(job.state == "done" for job in again)
    record = json.loads((project / layout.manifest).read_text(encoding="utf-8"))["images"][
        "cups-02"
    ]
    assert record["attempt"] == 1
    assert record["seed"] == pending[0].base_seed + plan.defaults.reseed_stride


def test_regenerate_is_bounded_by_max_regenerations(project: Path) -> None:
    generate_everything(project)
    plan = load_plan(project)
    layout = gen.layout_of(plan)
    table = json.loads((project / layout.manifest).read_text(encoding="utf-8"))
    table["images"]["cups-02"]["attempt"] = plan.defaults.max_regenerations
    (project / layout.manifest).write_text(json.dumps(table), encoding="utf-8")
    with pytest.raises(gen.PlanError, match="max_regenerations"):
        gen.classify_jobs(
            plan,
            layout,
            ProjectPaths(project),
            gen.jobs_of(plan, layout),
            size=TEST_SIZE,
            regenerate=frozenset({"cups-02"}),
        )


def test_chunks_cool_down_before_each_chunk_and_a_failure_stops_resumably(project: Path) -> None:
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    jobs = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
    events: list[str] = []

    async def cool() -> float:
        events.append("cool")
        return 0.0

    async def generate(prompt: str, seed: int, size: str) -> Any:
        events.append("image")
        if events.count("image") == 14:
            raise GenerationError("boom", 400)
        return await fake_generate(prompt, seed, size)

    result = asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            generate,
            size=TEST_SIZE,
            chunk_size=5,
            timeout=30,
            retries=2,
            cool=cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    assert result.failure is not None and "boom" in result.failure
    assert len(result.written) == 13
    assert events[0] == "cool" and events[6] == "cool" and events[12] == "cool"
    assert events.count("cool") == 3  # no cool-down for chunks that never started
    # A non-retryable refusal is not retried; the next run continues with the 14th image.
    assert events.count("image") == 14
    resumed = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
    assert sum(job.state == "done" for job in resumed) == 13


def test_a_hot_gpu_stops_the_run_before_the_chunk(project: Path) -> None:
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    jobs = gen.classify_jobs(plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE)
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    async def cool() -> float:
        return await gen.cool_down(lambda: 80, sleep, below=60, max_wait=30, poll=10)

    result = asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            fake_generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    assert result.written == [] and "stayed at or above 60" in (result.failure or "")
    assert slept == [10, 10, 10]


def test_cool_down_waits_until_below_the_threshold_and_can_be_disabled() -> None:
    readings = iter([75, 66, 61, 59])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    waited = asyncio.run(
        gen.cool_down(lambda: next(readings), sleep, below=60, max_wait=100, poll=5)
    )
    assert waited == 15 and slept == [5, 5, 5]
    assert asyncio.run(gen.cool_down(lambda: 99, sleep, below=None, max_wait=1, poll=1)) == 0.0


def test_nvidia_temperature_reads_the_selected_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> Any:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="47\n", stderr="")

    monkeypatch.setattr(gen.subprocess, "run", fake_run)
    assert gen.nvidia_temperature(3)() == 47
    assert seen[0][:3] == ["nvidia-smi", "-i", "3"]

    def broken(argv: list[str], **kwargs: Any) -> Any:
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(gen.subprocess, "run", broken)
    with pytest.raises(gen.PlanError, match="temperature could not be read"):
        gen.nvidia_temperature(0)()


def test_timeouts_and_retries() -> None:
    job = gen.ImageJob("x", "count", "prompt", 1, "runs/x.png")
    attempts: list[int] = []

    async def slow(prompt: str, seed: int, size: str) -> Any:
        attempts.append(seed)
        await asyncio.sleep(5)

    with pytest.raises(gen.PlanError, match=r"2 attempt.*timeout"):
        asyncio.run(gen.generate_one(job, 1, TEST_SIZE, slow, timeout=0.05, retries=1))
    assert len(attempts) == 2

    flaky_calls: list[int] = []

    async def flaky(prompt: str, seed: int, size: str) -> Any:
        flaky_calls.append(seed)
        if len(flaky_calls) < 3:
            raise GenerationError("overloaded", 429)
        return await fake_generate(prompt, seed, size)

    reply = asyncio.run(gen.generate_one(job, 5, TEST_SIZE, flaky, timeout=5, retries=2))
    assert reply.data == make_png(5) and flaky_calls == [5, 5, 5]

    async def refused(prompt: str, seed: int, size: str) -> Any:
        raise GenerationError("unsupported_size", 400)

    with pytest.raises(gen.PlanError, match="refused the request: unsupported_size"):
        asyncio.run(gen.generate_one(job, 1, TEST_SIZE, refused, timeout=5, retries=3))


def test_a_huge_image_timeout_is_capped_before_it_reaches_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the `le=` caps gone, the sink caps the wait (R3-CONFIG-CLEANUP A4)."""

    from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS

    seen: list[float] = []
    real = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda delay: (seen.append(delay), real(delay))[1])
    job = gen.ImageJob("x", "count", "prompt", 1, "runs/x.png")
    reply = asyncio.run(
        gen.generate_one(job, 5, TEST_SIZE, fake_generate, timeout=1e300, retries=0)
    )
    assert reply.data == make_png(5)
    assert seen == [WAIT_PLATFORM_MAX_SECONDS]


def test_a_huge_listener_stop_timeout_is_capped_at_construction(tmp_path: Path) -> None:
    from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS

    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", "pass"],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url="http://127.0.0.1:9/health",
        start_timeout=1,
        poll=0.1,
        stop_timeout=1e300,
    )
    assert listener._stop_timeout == WAIT_PLATFORM_MAX_SECONDS


@pytest.mark.parametrize(
    "data",
    [b"not an image", make_png(1, "32x32"), b""],
)
def test_a_wrong_reply_is_refused(data: bytes) -> None:
    with pytest.raises(gen.PlanError):
        gen.validate_png(data, TEST_SIZE)


def test_a_jpeg_reply_is_refused() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64)).save(buffer, format="JPEG")
    with pytest.raises(gen.PlanError, match="not PNG"):
        gen.validate_png(buffer.getvalue(), TEST_SIZE)


def test_edit_fallback_generates_a_reuse_entry_on_demand(project: Path) -> None:
    generate_everything(project)
    result = generate_everything(project, include_edit=("edit-rel-001",))
    assert result.written == ["edit-rel-001"]
    layout = gen.layout_of(load_plan(project))
    assert (project / layout.edit_image("edit-rel-001")).is_file()


def test_defaults_can_be_overridden_from_the_command_line(project: Path) -> None:
    parser = gen._parser()
    args = parser.parse_args(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--size",
            "512x768",
            "--chunk-size",
            "4",
            "--image-timeout-seconds",
            "12.5",
            "--image-retries",
            "0",
            "--cool-below-celsius",
            "off",
            "--cool-max-wait-seconds",
            "9",
            "--cool-poll-seconds",
            "3",
            "--gpu-index",
            "1",
            "--listener-start-timeout-seconds",
            "45",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    defaults = gen._override(load_plan(project).defaults, args, resources=resource_settings())
    assert defaults.size == "512x768" and defaults.chunk_size == 4
    assert defaults.image_timeout_seconds == 12.5 and defaults.image_retries == 0
    assert defaults.cool_below_celsius is None and defaults.cool_max_wait_seconds == 9
    assert defaults.cool_poll_seconds == 3 and defaults.gpu_index == 1
    assert defaults.listener_start_timeout_seconds == 45
    bad = parser.parse_args(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--chunk-size",
            "0",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    with pytest.raises(gen.PlanError, match="option is invalid"):
        gen._override(load_plan(project).defaults, bad, resources=resource_settings())


# Review CSV and page --------------------------------------------------------------------------


def test_review_csv_has_the_required_columns_and_empty_counts(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    layout = gen.layout_of(plan)
    raw = (project / layout.review_csv).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    header = text.splitlines()[0].split(",")
    assert header[:7] == [
        "case_id",
        "language",
        "entity",
        "source_image",
        "candidate_image",
        "source_count",
        "candidate_count",
    ]
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 60
    assert all(row["source_count"] == "" and row["candidate_count"] == "" for row in rows)
    cases = {case.case_id: case for case in gen.plan_cases(plan)}
    for row in rows:
        case = cases[row["case_id"]]
        assert row["language"] == case.spec.language and row["entity"] == case.spec.entity
        assert row["source_image"] == layout.image(case.source.image_id)
        assert row["candidate_image"] == layout.image(case.candidate.image_id)
        assert len(row["source_sha256"]) == 64 and row["unusable_images"] == ""


def test_review_page_is_static_and_self_contained(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    layout = gen.layout_of(plan)
    page = (project / layout.review_html).read_text(encoding="utf-8")
    assert "http://" not in page and "https://" not in page
    assert "<script src" not in page and "<link" not in page and "@import" not in page
    assert 'src="images/cups-01.png"' in page
    assert page.count('type="number"') == 120
    assert 'id="export"' in page and "Export CSV" in page
    for case in gen.plan_cases(plan):
        assert html.escape(case.spec.entity) in page
    assert "コップ" in page and "Tassen" in page
    assert 'id="export-edit"' in page
    assert "edit-rel-007" in page and "edit-batch-011" in page
    assert 'src="../../r3-e2e-edit/sources/edit-rel-007.png"' in page
    assert "Stated start count: 2" in page
    data = json.loads(
        page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
    )
    assert len(data["images"]) == 60 and len(data["cases"]) == 60
    assert data["columns"] == list(gen.COUNT_COLUMNS)


def test_review_page_escapes_text_and_script_breakers() -> None:
    assert "</script>" not in gen._json_in_script({"x": "</script><!--"})
    assert json.loads(gen._json_in_script({"x": "</script>"})) == {"x": "</script>"}


def test_review_carries_counts_by_image_hash(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    layout = gen.layout_of(plan)
    # Regenerate one image: only its own count disappears from the next review.
    jobs = gen.classify_jobs(
        plan,
        layout,
        ProjectPaths(project),
        gen.jobs_of(plan, layout),
        size=TEST_SIZE,
        regenerate=frozenset({"cups-02"}),
    )
    asyncio.run(
        gen.run_generation(
            plan,
            layout,
            ProjectPaths(project),
            jobs,
            fake_generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=no_cool,
            limit=None,
            generator=GENERATOR,
            log=lambda record: None,
        )
    )
    summary = gen.command_review(plan, ProjectPaths(project), project / filled)
    rows = gen.read_csv_rows(project / layout.review_csv, gen.COUNT_COLUMNS, "review")
    empty = [
        (row["case_id"], side)
        for row in rows
        for side in ("source", "candidate")
        if row[f"{side}_count"] == ""
    ]
    assert sorted(empty) == [("cups-02", "candidate"), ("cups-03", "source")]
    assert summary["carried_counts"] == 118


def test_review_refuses_before_every_image_exists(project: Path) -> None:
    with pytest.raises(gen.PlanError, match="not generated yet"):
        gen.command_review(load_plan(project), ProjectPaths(project), None)


# Build the set --------------------------------------------------------------------------------


def test_build_set_round_trips_through_load_set_and_the_digest_command(
    reviewed: tuple[Path, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    summary = gen.build_set(plan, ProjectPaths(project), project / filled, None)
    assert summary["cases"] == 60 and summary["status"] == "written"
    loaded = load_set(ProjectPaths(project), summary["set"])
    assert len(loaded.cases) == 60
    assert set_digest(loaded) == summary["set_sha256"]
    # With matching counts the claims equal the planned claims.
    cases = {case.case_id: case for case in gen.plan_cases(plan)}
    for case in loaded.cases:
        assert [claim.text for claim in case.claims] == list(cases[case.case_id].spec.claims)
    capsys.readouterr()
    code = qualification.main(["digest", "--project-root", str(project), "--set", summary["set"]])
    out = capsys.readouterr().out
    assert code == 0 and json.loads(out)["set_sha256"] == summary["set_sha256"]
    with pytest.raises(gen.PlanError, match="already exists"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)


def test_the_true_counts_come_only_from_the_csv(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    counts["cups-05"] = 1  # FLUX drew 1 cup where 8 were planned; the user's count rules
    filled = write_filled_csv(project, plan, counts)
    summary = gen.build_set(plan, ProjectPaths(project), project / filled, None)
    loaded = load_set(ProjectPaths(project), summary["set"])
    case = next(case for case in loaded.cases if case.case_id == "cups-05")
    assert case.candidate_count == 1
    assert case.claims[0].text == "1 tazas"  # totals 1 and 2: 0 is not a claimable total
    planned = next(item for item in gen.plan_cases(plan) if item.case_id == "cups-05")
    assert [claim.text for claim in case.claims] != list(planned.spec.claims)


def _rewrite(project: Path, plan: Any, name: str, edit: Any) -> str:
    base = write_filled_csv(project, plan, planned_counts(plan), name)
    path = project / base
    rows = gen.read_csv_rows(path, gen.COUNT_COLUMNS, "csv")
    edit(rows)
    path.write_bytes(gen.write_csv(rows, gen.COUNT_COLUMNS))
    return base


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda rows: rows[3].update(source_count=""), "not a whole number"),
        (lambda rows: rows[3].update(candidate_count=""), "not a whole number"),
        (lambda rows: rows[3].update(candidate_count="-1"), "not a whole number"),
        (lambda rows: rows[3].update(candidate_count="2.5"), "not a whole number"),
        (lambda rows: rows[3].update(candidate_count="three"), "not a whole number"),
        (lambda rows: rows[3].update(candidate_count="1e3"), "not a whole number"),
        (lambda rows: rows.pop(), "exactly the plan's cases"),
        (lambda rows: rows.reverse(), "exactly the plan's cases"),
        (lambda rows: rows[0].update(entity="Tassen"), "differs from the plan"),
        (lambda rows: rows[0].update(candidate_image="runs/x.png"), "differs from the plan"),
        (lambda rows: rows[2].update(candidate_sha256="0" * 64), "changed since the review page"),
        (lambda rows: rows[2].update(unusable_images="cups-03"), "unusable image"),
    ],
)
def test_build_set_refusals(reviewed: tuple[Path, Any], edit: Any, message: str) -> None:
    project, plan = reviewed
    filled = _rewrite(project, plan, "bad.csv", edit)
    with pytest.raises(gen.PlanError, match=message):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)
    assert not (project / gen.layout_of(plan).set_file).exists()


def test_build_set_refuses_an_image_given_two_counts(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    # cups-02 is the candidate of one case and the source of the next; the two must agree.
    filled = _rewrite(project, plan, "twice.csv", lambda rows: rows[2].update(source_count="8"))
    with pytest.raises(gen.PlanError, match="two different counts"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)


def test_build_set_refuses_a_wrong_header(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    path = project / gen.layout_of(plan).set_dir / "header.csv"
    path.write_text("case_id,language\r\nx,en\r\n", encoding="utf-8")
    with pytest.raises(gen.PlanError, match="exactly these columns"):
        gen.build_set(plan, ProjectPaths(project), path, None)


def _with_alternatives(project: Path, plan: Any, name: str, edit: Any) -> tuple[str, str, str]:
    """A filled CSV with the decision-325 columns; ``edit(rows, first, second)`` fills them for
    a case whose CANDIDATE image is the SOURCE image of the next case."""

    base = write_filled_csv(project, plan, planned_counts(plan), name)
    path = project / base
    rows = gen.read_csv_rows(path, gen.COUNT_COLUMNS, "csv", gen.ALTERNATIVE_COLUMNS)
    first, second = next(
        (one, two) for one in rows for two in rows if two["source_image"] == one["candidate_image"]
    )
    edit(rows, first, second)
    path.write_bytes(gen.write_csv(rows, (*gen.COUNT_COLUMNS, *gen.ALTERNATIVE_COLUMNS)))
    return base, first["case_id"], second["case_id"]


def _accept_one_less(rows: list[dict[str, str]], first: dict[str, str], second: Any) -> None:
    accepted = str(int(first["candidate_count"]) - 1)
    first["candidate_alternatives"] = accepted
    second["source_alternatives"] = accepted


def test_build_set_writes_accepted_alternatives_per_image(reviewed: tuple[Path, Any]) -> None:
    """Decision 325: the CSV's accepted counts of one image reach every case that shows it."""

    project, plan = reviewed
    plain = write_filled_csv(project, plan, planned_counts(plan), "plain.csv")
    plain_set = gen.build_set(plan, ProjectPaths(project), project / plain, "runs/plain.json")
    filled, first, second = _with_alternatives(project, plan, "accepted.csv", _accept_one_less)
    summary = gen.build_set(plan, ProjectPaths(project), project / filled, None)
    loaded = load_set(ProjectPaths(project), summary["set"])
    assert loaded.schema_version == "count-verifier-set/3"
    cases = {case.case_id: case for case in loaded.cases}
    accepted = (cases[first].candidate_count - 1,)
    assert cases[first].candidate_alternatives == accepted
    assert cases[second].source_alternatives == accepted
    assert cases[first].source_alternatives is None
    assert cases[second].candidate_alternatives is None
    others = [case for case in loaded.cases if case.case_id not in {first, second}]
    assert all(c.source_alternatives is c.candidate_alternatives is None for c in others)
    # The claims and the plain set are unchanged; only the alternatives differ (one /3 form).
    plain_loaded = load_set(ProjectPaths(project), plain_set["set"])
    assert plain_loaded.schema_version == "count-verifier-set/3"
    assert [c.claims for c in plain_loaded.cases] == [c.claims for c in loaded.cases]
    assert summary["set_sha256"] != plain_set["set_sha256"]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        # One image, one decision: the next case's SOURCE must list the same alternatives.
        (
            lambda rows, first, second: first.update(candidate_alternatives="1"),
            "two different alternative counts",
        ),
        (
            lambda rows, first, second: (
                first.update(candidate_alternatives="1;"),
                second.update(source_alternatives="1;"),
            ),
            "not a whole number",
        ),
        (
            lambda rows, first, second: (
                first.update(candidate_alternatives="-1"),
                second.update(source_alternatives="-1"),
            ),
            "not a whole number",
        ),
        (
            lambda rows, first, second: (
                first.update(candidate_alternatives=first["candidate_count"]),
                second.update(source_alternatives=first["candidate_count"]),
            ),
            "the registered count is always accepted",
        ),
        (
            lambda rows, first, second: (
                first.update(candidate_alternatives="3;1"),
                second.update(source_alternatives="3;1"),
            ),
            "distinct and ascending",
        ),
    ],
)
def test_build_set_refuses_invalid_alternatives(
    reviewed: tuple[Path, Any], edit: Any, message: str
) -> None:
    project, plan = reviewed
    filled, _first, _second = _with_alternatives(project, plan, "bad-accepted.csv", edit)
    with pytest.raises(gen.PlanError, match=message):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)
    assert not (project / gen.layout_of(plan).set_file).exists()


def test_build_set_needs_both_alternative_columns(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    base = write_filled_csv(project, plan, planned_counts(plan), "one-column.csv")
    path = project / base
    rows = gen.read_csv_rows(path, gen.COUNT_COLUMNS, "csv")
    columns = (*gen.COUNT_COLUMNS, "candidate_alternatives")
    path.write_bytes(
        gen.write_csv([{**row, "candidate_alternatives": ""} for row in rows], columns)
    )
    with pytest.raises(gen.PlanError, match="optionally followed by source_alternatives"):
        gen.build_set(plan, ProjectPaths(project), path, None)


def test_the_entry_points_build_the_set_and_print_its_digest(
    reviewed: tuple[Path, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """``--build-set`` and ``digest`` load no profile and need no language data."""

    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    arguments = [
        "--project-root",
        str(project),
        "--plan",
        PLAN_PATH,
        "--build-set",
        "--csv",
        filled,
        "--resource-config",
        RESOURCE_PATH,
    ]
    assert gen.main(arguments) == 0
    set_file = gen.layout_of(plan).set_file
    capsys.readouterr()
    assert qualification.main(["digest", "--project-root", str(project), "--set", set_file]) == 0
    assert json.loads(capsys.readouterr().out)["cases"] == 60


def test_build_set_refuses_a_missing_or_changed_image(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    layout = gen.layout_of(plan)
    victim = project / layout.image("cars-03")
    original = victim.read_bytes()
    victim.write_bytes(make_png(99))
    with pytest.raises(gen.PlanError, match="differs from its generation record"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)
    victim.unlink()
    with pytest.raises(gen.PlanError, match="not generated yet"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)
    victim.write_bytes(original)
    assert gen.build_set(plan, ProjectPaths(project), project / filled, None)["cases"] == 60


def test_build_set_refuses_two_candidates_with_the_same_digest(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    layout = gen.layout_of(plan)
    manifest_path = project / layout.manifest
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    other = (project / layout.image("cups-04")).read_bytes()
    (project / layout.image("cups-03")).write_bytes(other)  # byte-identical copy
    manifest["images"]["cups-03"]["sha256"] = hashlib.sha256(other).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    gen.command_review(plan, ProjectPaths(project), None)
    filled = write_filled_csv(project, plan, planned_counts(plan))
    with pytest.raises(gen.PlanError, match="invalid"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)


def test_build_set_refuses_a_confirmation_that_leaves_no_claim(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    # A relative-only case whose source is really empty has nothing to claim.
    case = next(
        item
        for item in gen.plan_cases(plan)
        if item.spec.claim_kinds == ("relative",) and item.source.planned_count > 0
    )
    counts[case.source.image_id] = 0
    filled = write_filled_csv(project, plan, counts)
    with pytest.raises(gen.PlanError, match="no claim can be made"):
        gen.build_set(plan, ProjectPaths(project), project / filled, None)


def test_build_set_output_stays_inside_the_project(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    with pytest.raises(gen.PlanError, match="refused"):
        gen.build_set(plan, ProjectPaths(project), project / filled, "../escape.json")
    with pytest.raises(gen.PlanError, match="refused"):
        gen.build_set(plan, ProjectPaths(project), project / filled, "configs/set.json")


# Edit sources ---------------------------------------------------------------------------------


def test_edit_reuse_resolves_only_to_confirmed_counts(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    report, done = gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, None)
    statuses = {item["case_id"]: item["status"] for item in report["edit_sources"]}
    reused = [item for item in report["edit_sources"] if item.get("origin") == "reused"]
    assert len(reused) == 9
    # The two generated sources still need the user's confirmation, so the run is not done.
    assert statuses["edit-rel-007"] == "needs_confirmation" and not done
    layout = gen.layout_of(plan)
    by_id = {item["case_id"]: item for item in reused}
    sources = {item["from_image"] for item in reused}
    assert len(sources) == 9  # two cup edits use two different images
    for case_id, item in by_id.items():
        data = (project / layout.edit_image(case_id)).read_bytes()
        assert data == (project / layout.image(item["from_image"])).read_bytes()
        edit = next(e for e in plan.edit_sources if e.case_id == case_id)
        image = next(i for c in plan.cycles for i in c.images if i.image_id == item["from_image"])
        assert image.planned_count == edit.start_count
        assert image.tag == edit.reuse.tag


def test_edit_reuse_never_picks_an_image_the_user_counted_differently(
    reviewed: tuple[Path, Any],
) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    cups = [
        image.image_id
        for cycle in plan.cycles
        if cycle.entity_kind == "cups"
        for image in cycle.images
        if image.planned_count == 3
    ]
    counts[cups[0]] = 2  # the user sees 2 cups where 3 were planned
    filled = write_filled_csv(project, plan, counts)
    report, _ = gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, None)
    cup_edits = [
        item
        for item in report["edit_sources"]
        if item["case_id"] in ("edit-rel-001", "edit-rel-009")
    ]
    assert sorted(item["status"] for item in cup_edits) == ["needs_fallback", "resolved"]
    resolved = next(item for item in cup_edits if item["status"] == "resolved")
    assert resolved["from_image"] == cups[1]
    fallback = next(item for item in cup_edits if item["status"] == "needs_fallback")
    assert "--edit-fallback" in fallback["note"]
    layout = gen.layout_of(plan)
    assert not (project / layout.edit_image(fallback["case_id"])).exists()


def test_edit_reuse_needs_a_complete_confirmation(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = _rewrite(project, plan, "partial.csv", lambda rows: rows[0].update(candidate_count=""))
    with pytest.raises(gen.PlanError, match="not a whole number"):
        gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, None)
    layout = gen.layout_of(plan)
    assert not (project / layout.edit_image("edit-rel-001")).exists()


def test_generated_edit_sources_need_the_users_tick(reviewed: tuple[Path, Any]) -> None:
    project, plan = reviewed
    filled = write_filled_csv(project, plan, planned_counts(plan))
    layout = gen.layout_of(plan)
    rows = [
        {
            "case_id": case_id,
            "source_image": layout.edit_image(case_id),
            "source_sha256": hashlib.sha256(
                (project / layout.edit_image(case_id)).read_bytes()
            ).hexdigest(),
            "stated_start_count": "2" if case_id == "edit-rel-007" else "",
            "confirmed": answer,
        }
        for case_id, answer in (("edit-rel-007", "yes"), ("edit-batch-011", "no"))
    ]
    tick = project / "runs" / "ticks.csv"
    tick.write_bytes(gen.write_csv(rows, gen.EDIT_COLUMNS))
    report, done = gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, tick)
    statuses = {item["case_id"]: item["status"] for item in report["edit_sources"]}
    assert statuses["edit-rel-007"] == "confirmed" and statuses["edit-batch-011"] == "rejected"
    assert not done
    # A tick for other bytes (the image was regenerated) does not confirm.
    rows[0]["source_sha256"] = "0" * 64
    tick.write_bytes(gen.write_csv(rows, gen.EDIT_COLUMNS))
    report, _ = gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, tick)
    assert {i["case_id"]: i["status"] for i in report["edit_sources"]}["edit-rel-007"] == (
        "needs_confirmation"
    )


# Command line ---------------------------------------------------------------------------------


def test_cli_dry_run_reports_the_plan_and_needs_no_gpu(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = gen.main(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--dry-run",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    summary = json.loads(capsys.readouterr().out)
    assert code == 0 and summary["status"] == "valid"
    assert summary["count_images"] == 60 and summary["jobs"]["pending"] == 62
    assert summary["chunks"] == 7 and summary["size"] == TEST_SIZE
    assert set(summary["languages"]) == {"en", "vi", "de", "fr", "es", "ja"}
    assert not (project / "runs").exists()


def test_cli_generate_refuses_without_confirm_live_and_a_profile(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = gen.main(
        ["--project-root", str(project), "--plan", PLAN_PATH, "--resource-config", RESOURCE_PATH]
    )
    assert code == 2 and "confirm-live" in capsys.readouterr().err
    assert not (project / "runs").exists()


def test_cli_refuses_conflicts_and_unknown_ids(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    generate_everything(project)
    layout = gen.layout_of(load_plan(project))
    (project / layout.image("cups-01")).write_bytes(make_png(3))
    # Without a profile the generator cannot be compared, so only the file conflict is reported.
    code = gen.main(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--confirm-live",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    assert code == 2 and "never overwritten" in capsys.readouterr().err
    code = gen.main(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--confirm-live",
            "--config",
            "x.yaml",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    assert code == 2 and "profile refused" in capsys.readouterr().err
    code = gen.main(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--dry-run",
            "--regenerate",
            "nope",
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    assert code == 2 and "unknown image" in capsys.readouterr().err


def test_cli_review_and_build_set_and_resolve(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    generate_everything(project)
    plan = load_plan(project)
    base = ["--project-root", str(project), "--plan", PLAN_PATH, "--resource-config", RESOURCE_PATH]
    assert gen.main([*base, "--review"]) == 0
    review = json.loads(capsys.readouterr().out)
    assert review["cases"] == 60
    assert gen.main([*base, "--build-set"]) == 2
    assert "--csv" in capsys.readouterr().err
    filled = write_filled_csv(project, plan, planned_counts(plan))
    assert gen.main([*base, "--build-set", "--csv", filled]) == 0
    built = json.loads(capsys.readouterr().out)
    assert built["trials"] == len(load_set(ProjectPaths(project), built["set"]).trials())
    assert gen.main([*base, "--resolve-edit", "--csv", filled]) == 1
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["status"] == "incomplete"


def test_cli_modes_are_exclusive(project: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        gen.main(
            [
                "--project-root",
                str(project),
                "--plan",
                PLAN_PATH,
                "--dry-run",
                "--review",
                "--resource-config",
                RESOURCE_PATH,
            ]
        )
    assert raised.value.code == 2


# Listener lifecycle ---------------------------------------------------------------------------

_SERVER = (
    "import http.server,sys\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        self.send_response(200); self.end_headers(); self.wfile.write(b'ok')\n"
    "    def log_message(self, *a): pass\n"
    "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()\n"
)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        # Query the recorded PID directly; tasklist can return no listing in a restricted host.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                raise OSError("owned test process exit code unavailable")
            return code.value == 259  # STILL_ACTIVE: the Windows process-query protocol.
        finally:
            kernel.CloseHandle(handle)
    try:
        import os

        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_managed_listener_starts_waits_for_health_and_stops(tmp_path: Path) -> None:
    port = _free_port()
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", _SERVER, str(port)],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{port}/health",
        start_timeout=60,
        poll=0.2,
        stop_timeout=20,
    )

    async def scenario() -> int:
        await listener.start()
        assert listener.pid is not None
        return listener.pid

    pid = asyncio.run(scenario())
    try:
        assert _alive(pid)
    finally:
        listener.stop()
    deadline = time.monotonic() + 20
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not _alive(pid)
    listener.stop()  # a second stop is harmless


def test_managed_listener_reports_a_listener_that_exits(tmp_path: Path) -> None:
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", "raise SystemExit(3)"],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{_free_port()}/health",
        start_timeout=30,
        poll=0.1,
        stop_timeout=10,
    )
    with pytest.raises(gen.PlanError, match="exited with code 3"):
        asyncio.run(listener.start())
    assert listener.pid is None


def test_managed_listener_child_names_this_process_package_root(tmp_path: Path) -> None:
    # The listener is a project child (editor-serve): it must import this process's tree and
    # refuse another one, like every other launcher (process_origin; opus 2c review F6).
    from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root

    code = (
        "import os, sys;"
        f"sys.stdout.write(os.environ.get({PARENT_PACKAGE_ROOT!r}, '') + '|' + "
        "os.environ.get('PYTHONPATH', ''))"
    )
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", code],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{_free_port()}/health",
        start_timeout=30,
        poll=0.1,
        stop_timeout=10,
    )
    with pytest.raises(gen.PlanError, match="exited with code 0"):
        asyncio.run(listener.start())
    root = str(package_root())
    assert (tmp_path / "out.log").read_text(encoding="utf-8") == f"{root}|{root}"


def test_managed_listener_times_out_and_stops_the_process(tmp_path: Path) -> None:
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", "import time; time.sleep(60)"],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{_free_port()}/health",
        start_timeout=0.5,
        poll=0.1,
        stop_timeout=10,
    )
    with pytest.raises(gen.PlanError, match="not healthy"):
        asyncio.run(listener.start())
    assert listener.pid is None


def test_the_example_plan_is_json_the_cli_can_dry_run_from_the_repository(
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = Path(__file__).resolve().parents[2]
    code = gen.main(
        [
            "--project-root",
            str(root),
            "--plan",
            "configs/evaluation/" + EXAMPLE_PLAN.name,
            "--resource-config",
            RESOURCE_PATH,
            "--dry-run",
        ]
    )
    summary = json.loads(capsys.readouterr().out)
    assert code == 0 and summary["size"] == "1024x1024" and summary["claims"] > 150


# Attempt 2: re-bound edit reuse, session limit, generator binding, listener and CLI edges ------


def run_jobs(
    project: Path,
    *,
    regenerate: frozenset[str] = frozenset(),
    generate: Any = fake_generate,
    generator: Any = GENERATOR,
    limit: int | None = None,
) -> Any:
    plan = load_plan(project)
    paths = ProjectPaths(project)
    layout = gen.layout_of(plan)
    jobs = gen.classify_jobs(
        plan,
        layout,
        paths,
        gen.jobs_of(plan, layout),
        size=TEST_SIZE,
        regenerate=regenerate,
        generator=generator,
    )
    return asyncio.run(
        gen.run_generation(
            plan,
            layout,
            paths,
            jobs,
            generate,
            size=TEST_SIZE,
            chunk_size=10,
            timeout=30,
            retries=0,
            cool=no_cool,
            limit=limit,
            generator=generator,
            log=lambda record: None,
        )
    )


def resolve_with(project: Path, plan: Any, counts: dict[str, int], name: str) -> dict[str, Any]:
    filled = write_filled_csv(project, plan, counts, name)
    report, _ = gen.resolve_edit_sources(plan, ProjectPaths(project), project / filled, None)
    return {item["case_id"]: item for item in report["edit_sources"]}


def first_reuse(first: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in first.values() if item.get("origin") == "reused")


def test_a_recount_of_the_reused_image_makes_the_edit_source_stale(
    reviewed: tuple[Path, Any],
) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    first = resolve_with(project, plan, counts, "v1.csv")
    reused = first_reuse(first)
    assert reused["status"] == "resolved"
    counts[reused["from_image"]] += 1  # the user corrects the count; v2 contradicts the copy
    second = resolve_with(project, plan, counts, "v2.csv")[reused["case_id"]]
    assert second["status"] == "stale" and "confirmed count" in second["note"]
    assert "--edit-fallback" in second["note"] and "--regenerate" in second["note"]


def test_a_regenerated_count_image_makes_the_edit_source_stale(
    reviewed: tuple[Path, Any],
) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    reused = first_reuse(resolve_with(project, plan, counts, "v1.csv"))
    assert run_jobs(project, regenerate=frozenset({reused["from_image"]})).failure is None
    gen.command_review(plan, ProjectPaths(project), None)
    after = resolve_with(project, plan, counts, "v2.csv")[reused["case_id"]]
    assert after["status"] == "stale" and "changed since the copy" in after["note"]


def test_a_tampered_or_missing_copy_makes_the_edit_source_stale(
    reviewed: tuple[Path, Any],
) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    reused = first_reuse(resolve_with(project, plan, counts, "v1.csv"))
    copy = project / gen.layout_of(plan).edit_image(reused["case_id"])
    original = copy.read_bytes()
    copy.write_bytes(make_png(424242))
    tampered = resolve_with(project, plan, counts, "v2.csv")[reused["case_id"]]
    assert tampered["status"] == "stale" and "differs from its record" in tampered["note"]
    copy.unlink()
    missing = resolve_with(project, plan, counts, "v3.csv")[reused["case_id"]]
    assert missing["status"] == "stale"
    copy.write_bytes(original)
    assert resolve_with(project, plan, counts, "v4.csv")[reused["case_id"]]["status"] == "resolved"


def test_a_plan_that_no_longer_reuses_the_image_makes_the_edit_source_stale(
    reviewed: tuple[Path, Any],
) -> None:
    project, plan = reviewed
    counts = planned_counts(plan)
    reused = first_reuse(resolve_with(project, plan, counts, "v1.csv"))
    edits = tuple(
        edit.model_copy(update={"reuse": None}) if edit.case_id == reused["case_id"] else edit
        for edit in plan.edit_sources
    )
    changed = plan.model_copy(update={"edit_sources": edits})
    filled = write_filled_csv(project, plan, counts, "v2.csv")
    report, done = gen.resolve_edit_sources(changed, ProjectPaths(project), project / filled, None)
    item = next(item for item in report["edit_sources"] if item["case_id"] == reused["case_id"])
    assert item["status"] == "stale" and "plan" in item["note"] and not done


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    same_digest=st.booleans(),
    same_copy=st.booleans(),
    same_count=st.booleans(),
    token=st.integers(0, 10**9),
)
def test_a_reuse_record_resolves_exactly_when_all_three_bindings_hold(
    tmp_path: Path, same_digest: bool, same_copy: bool, same_count: bool, token: int
) -> None:
    plan = gen.Plan.model_validate(example_document())
    edit = next(item for item in plan.edit_sources if item.reuse is not None)
    by_kind = {cycle.entity_kind: cycle for cycle in plan.cycles}
    image = next(
        item
        for item in by_kind[edit.reuse.entity_kind].images
        if item.tag == edit.reuse.tag and item.planned_count == edit.start_count
    )
    data = make_png(token)
    digest = hashlib.sha256(data).hexdigest()
    copy = tmp_path / f"copy-{token}-{same_copy}.png"
    copy.write_bytes(data if same_copy else make_png(token + 1))
    current = digest if same_digest else hashlib.sha256(b"other").hexdigest()
    count = edit.start_count if same_count else edit.start_count + 1
    confirmed = gen.Confirmed({image.image_id: count}, {image.image_id: current})
    record = {"origin": "reused", "from_image": image.image_id, "sha256": digest}
    result = gen._rebound_reuse(
        edit, record, copy, confirmed, by_kind, max_image_bytes=plan.resources.max_image_bytes
    )
    assert (result["status"] == "resolved") == (same_digest and same_copy and same_count)
    if result["status"] != "resolved":
        assert result["status"] == "stale" and "--edit-fallback" in result["note"]


# Session limit ----------------------------------------------------------------------------------


def test_check_limit_accepts_one_to_the_number_of_jobs() -> None:
    assert gen.check_limit(1, 62) == 1 and gen.check_limit(62, 62) == 62
    for bad in (0, -1, -10, 63):
        with pytest.raises(gen.PlanError, match="--limit must be from 1 to 62"):
            gen.check_limit(bad, 62)


@pytest.mark.parametrize("limit", ["0", "-1", "-10", "63", "1000"])
def test_cli_refuses_a_limit_outside_one_to_the_number_of_jobs(
    project: Path, capsys: pytest.CaptureFixture[str], limit: str
) -> None:
    code = gen.main(
        [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--dry-run",
            "--limit",
            limit,
            "--resource-config",
            RESOURCE_PATH,
        ]
    )
    assert code == 2 and "--limit must be from 1 to 62" in capsys.readouterr().err
    assert not (project / "runs").exists()


def test_cli_accepts_a_limit_inside_the_range(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for limit in ("1", "62"):
        base = [
            "--project-root",
            str(project),
            "--plan",
            PLAN_PATH,
            "--dry-run",
            "--limit",
            limit,
            "--resource-config",
            RESOURCE_PATH,
        ]
        assert gen.main(base) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "valid"


def test_run_generation_refuses_a_limit_that_would_slice_from_the_end(project: Path) -> None:
    with pytest.raises(gen.PlanError, match="--limit must be from 1 to"):
        run_jobs(project, limit=-10)
    with pytest.raises(gen.PlanError, match="--limit must be from 1 to"):
        run_jobs(project, limit=0)
    assert not (project / "runs").exists()
    assert len(run_jobs(project, limit=3).written) == 3


# Generator binding ------------------------------------------------------------------------------


def test_the_manifest_records_the_generator_and_a_mismatch_is_a_conflict(project: Path) -> None:
    assert run_jobs(project, limit=2).failure is None
    plan = load_plan(project)
    layout = gen.layout_of(plan)
    paths = ProjectPaths(project)
    record = json.loads((project / layout.manifest).read_text(encoding="utf-8"))["images"][
        "cups-01"
    ]
    assert record["generator_id"] == "flux2-klein"
    assert record["generator_identity"] == dict(GENERATOR.identity)

    def states(generator: Any) -> dict[str, str]:
        jobs = gen.classify_jobs(
            plan, layout, paths, gen.jobs_of(plan, layout), size=TEST_SIZE, generator=generator
        )
        return {job.key: job.state for job in jobs}

    assert states(GENERATOR)["cups-01"] == "done"
    assert states(None)["cups-01"] == "done"  # a dry run without a profile cannot compare
    other_id = gen.GeneratorBinding("other-generator", GENERATOR.identity)
    assert states(other_id)["cups-01"] == "conflict"
    other_model = gen.GeneratorBinding(
        "flux2-klein", {**GENERATOR.identity, "model_revision": "r2"}
    )
    assert states(other_model)["cups-01"] == "conflict"
    assert states(other_model)["cups-03"] == "pending"  # never generated: nothing to compare


def test_a_resume_with_another_generator_does_not_overwrite(project: Path) -> None:
    assert run_jobs(project, limit=2).failure is None
    layout = gen.layout_of(load_plan(project))
    before = (project / layout.image("cups-01")).read_bytes()
    other = gen.GeneratorBinding("other-generator", GENERATOR.identity)
    result = run_jobs(project, generator=other)
    assert result.written[0] == "cups-03" and "cups-01" not in result.written
    assert (project / layout.image("cups-01")).read_bytes() == before


def test_an_unknown_qualification_stays_unknown_in_the_manifest(project: Path) -> None:
    async def unknown(prompt: str, seed: int, size: str) -> Any:
        return gen.GeneratedImage(make_png(seed, size), None)

    assert run_jobs(project, generate=unknown, limit=1).written == ["cups-01"]
    layout = gen.layout_of(load_plan(project))
    images = json.loads((project / layout.manifest).read_text(encoding="utf-8"))["images"]
    assert images["cups-01"]["generator_qualified"] is None


# Resume integrity: the prompt and the cool-down boundary -----------------------------------------


def test_an_edited_prompt_turns_a_finished_image_into_a_conflict(project: Path) -> None:
    generate_everything(project)
    plan_file = project / PLAN_PATH
    document = json.loads(plan_file.read_text(encoding="utf-8"))
    document["cycles"][0]["images"][0]["prompt"] += " Extra words."
    plan_file.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    plan = load_plan(project)
    layout = gen.layout_of(plan)
    jobs = gen.classify_jobs(
        plan, layout, ProjectPaths(project), gen.jobs_of(plan, layout), size=TEST_SIZE
    )
    states = {job.key: job.state for job in jobs}
    assert states["cups-01"] == "conflict"
    assert sum(state == "conflict" for state in states.values()) == 1


def test_a_gpu_exactly_at_the_threshold_still_waits() -> None:
    readings = iter([60, 59])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    waited = asyncio.run(
        gen.cool_down(lambda: next(readings), sleep, below=60, max_wait=100, poll=5)
    )
    assert waited == 5 and slept == [5]


# Claim number agreement --------------------------------------------------------------------------


def test_the_ladder_quotes_the_case_entity_for_every_numeral() -> None:
    # No grammar reads a claim, so no singular form is derived: the entity is quoted as registered.
    texts = [item.text for item in gen.claim_ladder(_spec(), forms(), 3, 1)]
    assert texts == ["1 cups", "2 cups", "remove 2 cups", "remove 1 cups"]
    words = _spec(
        numerals="words",
        claim_kinds=["total"],
        claim_numerals=[
            {"value": 1, "quote": "one"},
            {"value": 2, "quote": "two"},
            {"value": 3, "quote": "three"},
        ],
    )
    assert [item.text for item in gen.claim_ladder(words, forms(), 1, 2)] == [
        "one cups",
        "two cups",
        "three cups",
    ]
    added = _spec(claim_kinds=["relative"])
    assert [item.text for item in gen.claim_ladder(added, forms(), 2, 3)] == [
        "add 1 more cups",
        "add 2 more cups",
    ]


def test_a_singular_noun_key_is_refused_as_an_extra_input() -> None:
    with pytest.raises(ValueError, match="Extra inputs"):
        _spec(singular="cup")


@given(source=st.integers(0, 30), candidate=st.integers(0, 30), words=st.booleans())
def test_every_ladder_claim_registers_as_the_ladder_intends(
    source: int, candidate: int, words: bool
) -> None:
    spec = _spec(numerals="words" if words else "digits")
    for item in gen.claim_ladder(
        _model_numerals(spec, source, candidate), forms(), source, candidate
    ):
        assert registered(item, spec, source) == (item.kind, item.expected_total)


def test_every_claim_of_the_example_plan_quotes_its_case_entity() -> None:
    plan = gen.Plan.model_validate(example_document())
    for case in gen.plan_cases(plan):
        for claim in case.spec.claims:
            assert case.spec.entity in claim


# Command line and listener edges -----------------------------------------------------------------


def test_cli_refuses_a_bad_cool_down_value_with_exit_two(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = [
        "--project-root",
        str(project),
        "--plan",
        PLAN_PATH,
        "--dry-run",
        "--resource-config",
        RESOURCE_PATH,
    ]
    for value in ("abc", "6.5"):
        assert gen.main([*base, "--cool-below-celsius", value]) == 2
        assert "refused" in capsys.readouterr().err
    assert gen.main([*base, "--cool-below-celsius", "off"]) == 0
    for value in ("10", "101"):
        assert gen.main([*base, "--cool-below-celsius", value]) == 0


def test_managed_listener_refuses_a_port_that_is_already_served(tmp_path: Path) -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = int(busy.getsockname()[1])
        listener = gen.ManagedListener(
            [sys.executable, "-B", "-c", "import time; time.sleep(60)"],
            cwd=tmp_path,
            stdout=tmp_path / "out.log",
            stderr=tmp_path / "err.log",
            health_url=f"http://127.0.0.1:{port}/health",
            start_timeout=5,
            poll=0.1,
            stop_timeout=10,
        )
        with pytest.raises(gen.PlanError, match="already answers"):
            asyncio.run(listener.start())
    assert listener.pid is None and not (tmp_path / "out.log").exists()


def test_managed_listener_needs_its_own_child_alive_after_a_healthy_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", "raise SystemExit(5)"],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{_free_port()}/health",
        start_timeout=30,
        poll=0.1,
        stop_timeout=10,
    )

    def foreign_listener_answers() -> bool:
        # Another process answers /health once the child is gone.
        process = listener._process
        assert process is not None
        process.wait(timeout=30)
        return True

    monkeypatch.setattr(listener, "_healthy", foreign_listener_answers)
    with pytest.raises(gen.PlanError, match="exited with code 5"):
        asyncio.run(listener.start())
    assert listener.pid is None


@pytest.mark.skipif(sys.platform != "win32", reason="taskkill is the Windows stop path")
def test_a_stop_whose_taskkill_times_out_still_kills_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = _free_port()
    listener = gen.ManagedListener(
        [sys.executable, "-B", "-c", _SERVER, str(port)],
        cwd=tmp_path,
        stdout=tmp_path / "out.log",
        stderr=tmp_path / "err.log",
        health_url=f"http://127.0.0.1:{port}/health",
        start_timeout=60,
        poll=0.2,
        stop_timeout=20,
    )
    asyncio.run(listener.start())
    pid = listener.pid
    assert pid is not None

    def hung(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("taskkill", 1)

    monkeypatch.setattr(gen.subprocess, "run", hung)
    try:
        listener.stop()
    finally:
        monkeypatch.undo()
        if _alive(pid):  # the test must leave nothing running
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False)
    deadline = time.monotonic() + 20
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert not _alive(pid)
