"""The offline SAM 3 count recount (R-256; decision 330): scoring, grid, selection, refusals.

Fail-closed invariants: a candidate counts only when its score is strictly above the threshold
rounded to the dump dtype; the count is monotone non-increasing in the threshold; a band or a
multi-variant policy attests only where all its readings agree; a truncated or over-limit query
never yields a short count; a dump that is not of this set, report or profile is refused.
CPU only, no model: the dump is built from scripted candidates (labelled test data).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import numpy as np
import pytest
import torch
from count_qualification_doubles import cups_case, write_case_images
from hypothesis import given, settings
from hypothesis import strategies as st
from test_sam_count_dump import FOOTER, header_document, loaded_profile
from test_sam_count_route import (
    ScriptedConcepts,
    ScriptedSam,
    run_sam,
    runtime,
    sam_document,
)

from image_correction.count_qualification import (
    SET_SCHEMA_LABELLED,
    CountQualificationReport,
    CountVerifierSet,
    sam_count_identity,
    set_digest,
)
from image_correction.paths import ProjectPaths
from image_correction.sam_count_dump_records import (
    DumpData,
    DumpHeader,
    FooterRecord,
    ImageRecord,
)
from image_correction.sam_count_sweep import (
    Config,
    SweepError,
    Tally,
    build_grid,
    count_at,
    kept_scores,
    leave_one_group_out,
    make_recounter,
    quantize_threshold,
    reading_of,
    run_sweep,
    select,
    write_outputs,
)
from image_correction.sam_count_sweep_profile import (
    DedupeSetting,
    LoadedProfile,
    PhrasePolicy,
    SelectionCriterion,
)
from image_correction.sam_mask_rle import encode_array
from image_correction.sam_phrase_variants import plural_of, singular_of
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE

SIDE = 16
MAX_COUNT = 32
REPORT_DIGEST = "9" * 64
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


# --- thresholds in the dump dtype ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("dtype", "value", "expected"),
    [
        ("bfloat16", 0.3, 0.30078125),
        ("bfloat16", 0.7, 0.69921875),
        ("bfloat16", 0.9, 0.8984375),
        ("bfloat16", 0.5, 0.5),
        ("float16", 0.3, 0.300048828125),
        ("float32", 0.5, 0.5),
    ],
)
def test_thresholds_are_rounded_to_the_dump_dtype(
    dtype: str, value: float, expected: float
) -> None:
    assert quantize_threshold(value, dtype) == expected


@given(st.floats(0.0, 1.0, allow_nan=False))
def test_the_quantization_equals_torch_rounding_of_a_scalar(value: float) -> None:
    for dtype in ("bfloat16", "float16", "float32"):
        rounded = float(torch.tensor(value, dtype=getattr(torch, dtype)))
        assert quantize_threshold(value, dtype) == rounded


def test_an_unknown_dtype_is_refused() -> None:
    with pytest.raises(SweepError, match="unknown dtype"):
        quantize_threshold(0.5, "int8")


def test_a_bf16_score_just_above_the_nominal_threshold_does_not_count() -> None:
    # Why the recount quantizes: HF compares the bf16 score with the threshold in bf16.
    assert count_at([0.3005], 0.3005, False, quantize_threshold(0.3, "float32"), MAX_COUNT)[1] == 1
    assert count_at([0.3005], 0.3005, False, quantize_threshold(0.3, "bfloat16"), MAX_COUNT) == (
        "not_detected",
        0,
    )


# --- one query ----------------------------------------------------------------------------------


def pixel(index: int) -> Any:
    grid = np.zeros((SIDE, SIDE), dtype=bool)
    grid[index // SIDE, index % SIDE] = True
    return grid


def candidate(score: float, grid: Any, *, side: int = SIDE) -> dict[str, Any]:
    mask = encode_array(grid)
    return {
        "score": score,
        "object_score": min(1.0, score + 0.01),
        "box": [0.0, 0.0, 1.0, 1.0],
        "area": mask.area,
        "rle": {"size": [side, side], "counts": list(mask.counts)},
    }


def query(
    phrase: str,
    scores: list[float],
    grids: list[Any] | None = None,
    *,
    raw_count: int | None = None,
) -> dict[str, Any]:
    items = [
        candidate(score, (grids or [pixel(i) for i in range(len(scores))])[i])
        for i, score in enumerate(scores)
    ]
    total = len(items) if raw_count is None else raw_count
    return {
        "phrase": phrase,
        "presence": 0.9,
        "raw_count": total,
        "truncated": total > len(items),
        "candidates": items,
    }


def records(scores: list[float], grids: list[Any] | None = None) -> Any:
    return (
        ImageRecord.model_validate(
            {
                "type": "image",
                "image_sha256": "a" * 64,
                "width": SIDE,
                "height": SIDE,
                "seconds": 0.1,
                "queries": [query("cups", scores, grids)],
            }
        )
        .queries[0]
        .candidates
    )


def rect(rows: slice, columns: slice) -> Any:
    grid = np.zeros((SIDE, SIDE), dtype=bool)
    grid[rows, columns] = True
    return grid


def test_the_threshold_is_strict_and_the_status_follows_the_route_rules() -> None:
    kept = [0.9, 0.5, 0.5, 0.2]
    assert count_at(kept, 0.2, False, 0.5, MAX_COUNT) == ("counted", 1)  # score == threshold drops
    assert count_at(kept, 0.2, False, 0.49, MAX_COUNT) == ("counted", 3)
    assert count_at(kept, 0.2, False, 0.95, MAX_COUNT) == ("not_detected", 0)
    assert count_at(kept, 0.2, False, 0.1, 3) == ("over_limit", None)
    assert count_at(kept, 0.2, False, 0.1, 4) == ("counted", 4)


def test_a_truncated_query_is_reliable_only_down_to_its_lowest_stored_score() -> None:
    kept = [0.9, 0.8, 0.7]
    assert count_at(kept, 0.7, True, 0.7, MAX_COUNT) == ("counted", 2)  # lowest <= threshold
    assert count_at(kept, 0.7, True, 0.6, MAX_COUNT) == ("review_required", None)
    assert count_at([], None, True, 0.6, MAX_COUNT) == ("review_required", None)


def test_dedupe_drops_a_lower_scored_overlap_only_above_its_threshold() -> None:
    big = rect(slice(0, 4), slice(0, 4))  # 16 px
    half = rect(slice(0, 4), slice(0, 2))  # 8 px inside big: iou 0.5, containment 1.0
    far = rect(slice(8, 12), slice(8, 12))
    items = records([0.9, 0.8, 0.7], [big, half, far])
    assert kept_scores(items, None) == (0.9, 0.8, 0.7)
    iou = lambda value: DedupeSetting(metric="iou", threshold=value)  # noqa: E731
    contain = lambda value: DedupeSetting(metric="containment", threshold=value)  # noqa: E731
    assert kept_scores(items, iou(0.5)) == (0.9, 0.8, 0.7)  # overlap == threshold is kept
    assert kept_scores(items, iou(0.49)) == (0.9, 0.7)
    assert kept_scores(items, contain(0.9)) == (0.9, 0.7)
    assert kept_scores(items, contain(1.0)) == (0.9, 0.8, 0.7)


def test_dedupe_compares_with_kept_candidates_only() -> None:
    a = rect(slice(0, 4), slice(0, 4))
    b = rect(slice(0, 4), slice(0, 2))  # dropped against a
    c = rect(slice(0, 4), slice(2, 4))  # overlaps only the dropped one's complement of a
    items = records([0.9, 0.8, 0.7], [a, b, c])
    assert kept_scores(items, DedupeSetting(metric="containment", threshold=0.9)) == (0.9,)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.floats(0.31, 0.99, allow_nan=False), min_size=0, max_size=12),
    st.sampled_from([None, ("iou", 0.5), ("containment", 0.8)]),
    st.data(),
)
def test_the_count_never_grows_with_the_threshold(
    raw: list[float], dedupe: tuple[str, float] | None, data: st.DataObject
) -> None:
    scores = sorted(raw, reverse=True)
    grids = [
        rect(
            slice(data.draw(st.integers(0, 3)), data.draw(st.integers(4, 8))),
            slice(data.draw(st.integers(0, 3)), data.draw(st.integers(4, 8))),
        )
        for _ in scores
    ]
    setting = None
    if dedupe is not None:
        metric: Literal["iou", "containment"] = "iou" if dedupe[0] == "iou" else "containment"
        setting = DedupeSetting(metric=metric, threshold=dedupe[1])
    kept = kept_scores(records(scores, grids), setting) if scores else ()
    counts = []
    for step in range(30, 100, 5):
        status, count = count_at(kept, scores[-1] if scores else None, False, step / 100, 10**6)
        counts.append(0 if count is None else count)
        assert status in {"counted", "not_detected"}
    assert counts == sorted(counts, reverse=True)
    assert counts[0] <= len(scores)


@pytest.mark.parametrize(
    ("observed", "accepted", "expected"),
    [(None, (3,), "none"), (3, (3,), "exact"), (4, (3,), "over"), (2, (3,), "under"),
     (2, (2, 4), "exact"), (3, (2, 4), "under"), (5, (2, 4), "over")],
)  # fmt: skip
def test_a_clean_count_is_read_against_every_accepted_count(
    observed: int | None, accepted: tuple[int, ...], expected: str
) -> None:
    assert reading_of(observed, accepted) == expected


# --- a whole set --------------------------------------------------------------------------------

# Test-only truth: (group, language, source count, candidate count). The Vietnamese case is what
# the translator under qualification reads; the English ones go to SAM verbatim, not refused.
CASES = (
    ("cups", "en", 2, 3),
    ("cups", "en", 3, 4),
    ("eggs", "en", 1, 2),
    ("birds", "en", 4, 5),
    ("chén", "vi", 2, 3),
)
# Labelled double of the translator's English reading, per entity it converts.
TRANSLATED = {"chén": "bowls"}
# Test-only claim wording of a relative count, per language of the cases above.
CHANGE_TEXT = {"en": "add {change} more {entity}", "vi": "thêm {change} {entity} nữa"}


def route_of(entity: str) -> str:
    """The English phrase SAM is asked: the translator's reading, or the entity verbatim."""

    return TRANSLATED.get(entity, entity)


def make_cases() -> list[dict[str, Any]]:
    cases = []
    for index, (entity, language, source, count) in enumerate(CASES):
        case = cups_case(index, source=source, candidate=count)
        case.update(
            case_id=f"{route_of(entity)}-{index:03d}",
            entity=entity,
            language=language,
            claims=[
                *(
                    {
                        "text": f"{total} {entity}",
                        "kind": "total",
                        "expected_total": total,
                        # Labelled test data: the declared noun is stated per claim.
                        "noun_quote": entity,
                    }
                    for total in (count - 1, count, count + 1)
                ),
                *(
                    {
                        "text": CHANGE_TEXT[language].format(change=total - source, entity=entity),
                        "kind": "relative",
                        "expected_total": total,
                        "noun_quote": entity,
                    }
                    for total in (count, count + 1)
                    if total > source
                ),
            ],
        )
        cases.append(case)
    return cases


def labelled_set(root: Path, cases: list[dict[str, Any]]) -> CountVerifierSet:
    """A registered set whose user labelled every claim: no English grammar reads the Vietnamese."""

    write_case_images(root, cases)
    return CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "sam-set", "cases": cases}
    )


# Test-only table of noun forms (no suffix rule decides a form: decisions 576, 577).
NOUN_FORMS = {"cup": "cups", "egg": "eggs", "bird": "birds", "bowl": "bowls"}


def phrases_of(entity: str) -> dict[str, str | None]:
    route = route_of(entity)
    singular = singular_of(route, NOUN_FORMS)
    return {
        "route": route,
        "singular": singular,
        "plural": plural_of(route, NOUN_FORMS),
        "oracle": None,
    }


class World:
    """A registered set, the route's report, a loaded profile and a scripted dump."""

    def __init__(self, root: Path, **sweep: Any) -> None:
        self.root = root
        self.count_set: CountVerifierSet = labelled_set(root, make_cases())
        entity_of = {case.case_id: case.entity for case in self.count_set.cases}
        self.truth: dict[str, dict[str, int]] = {}
        for case in self.count_set.cases:
            phrase = route_of(case.entity)
            self.truth[case.candidate_sha256] = {phrase: case.candidate_count}
            self.truth[case.source_sha256] = {phrase: case.source_count}
        identity = sam_count_identity(runtime(sam_document(self.count_set)))
        self.concepts = ScriptedConcepts(TRANSLATED)
        self.report: CountQualificationReport = run_sam(
            root, self.count_set, ScriptedSam(identity, self.truth), self.concepts
        )
        self.loaded: LoadedProfile = loaded_profile(root, sweep=sweep)
        self.entity_of = entity_of

    def image(self, sha: str, entity: str, extra: dict[str, list[float]] | None = None) -> Any:
        """Every object scores 0.9; ``extra`` adds noise scores per phrase kind."""

        count = self.truth[sha][route_of(entity)]
        queries = []
        for phrase in sorted({item for item in phrases_of(entity).values() if item}):
            scores = [0.9] * count + (extra or {}).get(phrase, [])
            queries.append(query(phrase, scores))
        return ImageRecord.model_validate(
            {
                "type": "image",
                "image_sha256": sha,
                "width": SIDE,
                "height": SIDE,
                "seconds": 0.1,
                "queries": queries,
            }
        )

    def dump(
        self,
        noise: dict[str, dict[str, list[float]]] | None = None,
        *,
        complete: bool = True,
        **header: Any,
    ) -> DumpData:
        """``noise``: candidate-image sha -> phrase -> extra low scores."""

        images = {}
        for case in self.count_set.cases:
            for sha in (case.candidate_sha256, case.source_sha256):
                images[sha] = self.image(sha, case.entity, (noise or {}).get(sha))
        trials = [
            {
                "case_id": trial.case_id,
                "index": trial.index,
                "concept_refusal": None,
                "phrases": phrases_of(trial.entity),
            }
            for trial in self.count_set.trials()
        ]
        document = header_document(
            set_sha256=set_digest(self.count_set),
            source_report={"path": "runs/r.json", "sha256": REPORT_DIGEST},
            profile_sha256=self.loaded.sha256,
            trials=trials,
            images_planned=len(images),
            max_count=MAX_COUNT,
            max_candidates=100,
        )
        document.update(header)
        footer = FooterRecord.model_validate(
            {
                **FOOTER,
                "images_written": len(images),
                "status": "complete" if complete else "cancelled",
            }
        )
        return DumpData(
            header=DumpHeader.model_validate(document),
            images=images,
            errors={},
            footer=footer,
            torn_tail=False,
            sha256="d" * 64,
        )

    def recounter(self, dump: DumpData | None = None) -> Any:
        return make_recounter(dump or self.dump(), self.count_set, self.loaded, REPORT_DIGEST)

    def config(
        self, policy: str, thresholds: tuple[float, ...], dedupe: DedupeSetting | None = None
    ) -> Config:
        found = next(
            item for item in self.loaded.profile.sweep.phrase_policies if item.name == policy
        )
        return Config(
            name=f"{policy}/{thresholds}", policy=found, dedupe=dedupe, thresholds=thresholds
        )


@pytest.fixture
def world(project_tmp: Path) -> World:
    return World(project_tmp)


def test_the_recount_at_the_routes_own_setting_equals_the_stored_report(world: World) -> None:
    from image_correction.sam_count_sweep import baseline_parity

    recounter = world.recounter()
    assert baseline_parity(recounter, world.report, world.config("route", (0.5,))) == []
    tally = recounter.evaluate(
        world.config("route", (0.5,)), {t.case_id: t.entity for t in recounter.trials}
    )
    total = Tally()
    for part in tally.values():
        total = total.plus(part)
    assert total.false_attestations == 0 and total.cases == 5 and total.case_exact == 5
    assert total.trials == len(recounter.trials) and total.attested_positives > 0


def test_a_mixed_set_runs_the_real_translator_guard_and_refuses_no_english_case(
    world: World,
) -> None:
    # The translator read only the Vietnamese entity, once; the English cases went verbatim.
    assert world.concepts.calls == [("chén", ("vi",))]
    assert {row.language for row in world.report.rows} == {"en", "vi"}
    recounter = world.recounter()
    tally = recounter.evaluate(
        world.config("route", (0.5,)), {t.case_id: t.entity for t in recounter.trials}
    )
    assert set(tally) == {"cups", "eggs", "birds", "chén"}
    for part in tally.values():
        assert part.case_exact == part.cases and part.false_attestations == 0
    assert tally["chén"].attested_positives > 0


def test_noise_candidates_make_a_low_threshold_over_count_and_a_higher_one_exact(
    world: World,
) -> None:
    case = world.count_set.cases[0]  # cups: candidate 3
    recounter = world.recounter(world.dump({case.candidate_sha256: {"cups": [0.4, 0.35]}}))
    sha = case.candidate_sha256
    low = world.config("route", (0.3,))
    mid = world.config("route", (0.5,))
    assert recounter.image_count(sha, "cups", low) == ("counted", 5)
    assert recounter.image_count(sha, "cups", mid) == ("counted", 3)
    assert recounter.image_count(sha, "cups", world.config("route", (0.95,))) == ("not_detected", 0)
    assert recounter.image_count("f" * 64, "cups", mid) is None  # not in the dump
    assert recounter.image_count(sha, "mugs", mid) is None  # phrase not asked
    assert recounter.image_count(sha, None, mid) is None


def test_the_recount_compares_in_the_dump_dtype(world: World) -> None:
    # 0.3005 is above 0.3 in float32 but not above 0.30078125, the bf16 rounding of 0.3.
    case = world.count_set.cases[0]
    noise = {case.candidate_sha256: {"cups": [0.3005]}}
    config = world.config("route", (0.3,))
    bf16 = world.recounter(world.dump(noise))
    assert bf16.image_count(case.candidate_sha256, "cups", config) == ("counted", 3)
    model = world.dump().header.model.model_dump()
    float32 = world.recounter(world.dump(noise, model={**model, "dtype": "float32"}))
    assert float32.image_count(case.candidate_sha256, "cups", config) == ("counted", 4)


def test_a_band_withholds_the_reading_unless_every_threshold_agrees(world: World) -> None:
    case = world.count_set.cases[0]
    recounter = world.recounter(world.dump({case.candidate_sha256: {"cups": [0.55]}}))
    sha = case.candidate_sha256
    assert recounter.image_count(sha, "cups", world.config("route", (0.5, 0.7))) == (
        "review_required",
        None,
    )
    assert recounter.image_count(sha, "cups", world.config("route", (0.6, 0.7))) == ("counted", 3)


def test_a_policy_attests_only_where_its_variants_agree(world: World) -> None:
    case = world.count_set.cases[0]  # cups / cup: plural noise only
    recounter = world.recounter(world.dump({case.candidate_sha256: {"cup": [0.9]}}))
    sha = case.candidate_sha256
    phrases = recounter.phrases[0]
    assert recounter.policy_count(sha, phrases, world.config("singular", (0.5,))) == 4
    assert recounter.policy_count(sha, phrases, world.config("plural", (0.5,))) == 3
    both = PhrasePolicy(name="both", kinds=("singular", "plural"), selectable=True)
    config = Config(name="both", policy=both, dedupe=None, thresholds=(0.5,))
    assert recounter.policy_count(sha, phrases, config) is None  # 4 != 3: no attestation
    agree = recounter.policy_count(
        case.source_sha256, phrases, Config(name="b", policy=both, dedupe=None, thresholds=(0.5,))
    )
    assert agree == case.source_count
    no_oracle = PhrasePolicy(name="oracle", kinds=("oracle",), selectable=False)
    config = Config(name="o", policy=no_oracle, dedupe=None, thresholds=(0.5,))
    assert recounter.policy_count(sha, phrases, config) is None  # a missing variant withholds


def test_a_false_count_is_a_false_attestation_and_a_withheld_one_is_not(world: World) -> None:
    # cups-000: candidate 3. A fourth object at 0.9 makes the claim "4 cups" read as satisfied.
    case = world.count_set.cases[0]
    recounter = world.recounter(world.dump({case.candidate_sha256: {"cups": [0.9], "cup": [0.9]}}))
    groups = {t.case_id: t.entity for t in recounter.trials}
    plain = recounter.evaluate(world.config("route", (0.5,)), groups)
    assert sum(item.false_attestations for item in plain.values()) > 0
    clean_zero = recounter.evaluate(world.config("route", (0.95,)), groups)  # a clean 0 contradicts
    assert sum(item.false_attestations + item.attested for item in clean_zero.values()) == 0
    assert sum(item.unverifiable for item in clean_zero.values()) == 0
    withheld = recounter.evaluate(world.config("route", (0.5, 0.95)), groups)  # band disagrees
    assert sum(item.false_attestations + item.attested for item in withheld.values()) == 0
    assert sum(item.unverifiable for item in withheld.values()) == sum(
        item.trials for item in withheld.values()
    )


def test_a_relative_claim_needs_both_images(world: World) -> None:
    case = world.count_set.cases[0]
    dump = world.dump()
    broken = DumpData(
        header=dump.header,
        images={k: v for k, v in dump.images.items() if k != case.source_sha256},
        errors={},
        footer=dump.footer,
        torn_tail=False,
        sha256=dump.sha256,
    )
    with pytest.raises(SweepError, match="incomplete"):
        make_recounter(broken, world.count_set, world.loaded, REPORT_DIGEST)
    loaded = loaded_profile(world.root, sweep={"allow_partial_dump": True})
    partial = make_recounter(broken, world.count_set, loaded, REPORT_DIGEST)
    score = {
        trial.kind: partial.score_trial(trial, phrases, world.config("route", (0.5,)))
        for trial, phrases in zip(partial.trials, partial.phrases, strict=True)
        if trial.case_id == case.case_id
    }
    assert score["total"].candidate == case.candidate_count and score["total"].attested is not None
    assert score["relative"].source is None and not score["relative"].attested
    assert score["relative"].unverifiable


# --- refusals -----------------------------------------------------------------------------------


def test_a_dump_of_another_set_report_or_claim_list_is_refused(world: World) -> None:
    with pytest.raises(SweepError, match="not of this count set"):
        make_recounter(
            world.dump(set_sha256="0" * 64), world.count_set, world.loaded, REPORT_DIGEST
        )
    with pytest.raises(SweepError, match="not made from this source report"):
        make_recounter(world.dump(), world.count_set, world.loaded, "8" * 64)
    shorter = world.dump()
    cut = DumpHeader.model_validate(
        {
            **shorter.header.model_dump(by_alias=True),
            "trials": shorter.header.model_dump()["trials"][:-1],
        }
    )
    with pytest.raises(SweepError, match="not the set's claims"):
        make_recounter(
            DumpData(cut, shorter.images, {}, shorter.footer, False, "d" * 64),
            world.count_set,
            world.loaded,
            REPORT_DIGEST,
        )


def test_a_dump_that_cannot_support_the_grid_is_refused(world: World, project_tmp: Path) -> None:
    with pytest.raises(SweepError, match="below the dump's floor"):
        make_recounter(
            world.dump(model={**world.dump().header.model.model_dump(), "floor_threshold": 0.35}),
            world.count_set,
            world.loaded,
            REPORT_DIGEST,
        )
    with pytest.raises(SweepError, match="max_count"):
        make_recounter(
            world.dump(max_count=100, max_candidates=100),
            world.count_set,
            world.loaded,
            REPORT_DIGEST,
        )
    trials = [
        {**item.model_dump(), "phrases": {**item.phrases, "plural": None}}
        for item in world.dump().header.trials
    ]
    with pytest.raises(SweepError, match="needs variants the dump lacks"):
        make_recounter(world.dump(trials=trials), world.count_set, world.loaded, REPORT_DIGEST)
    unmatched = loaded_profile(project_tmp, sweep={"loeo_group_pattern": "^(?P<group>x)-[0-9]+$"})
    recounter = make_recounter(world.dump(), world.count_set, unmatched, REPORT_DIGEST)
    with pytest.raises(SweepError, match="no leave-one-out group"):
        run_sweep(recounter, unmatched, world.report, REPORT_DIGEST)


# --- grid, selection and the report -------------------------------------------------------------


def test_the_grid_is_policy_by_dedupe_by_threshold_or_band_in_profile_order(world: World) -> None:
    sweep = world.loaded.profile.sweep
    grid = build_grid(sweep)
    steps = len(sweep.thresholds) + len(sweep.stability_bands)
    assert len(grid) == len(sweep.phrase_policies) * (1 + len(sweep.dedupe)) * steps
    assert grid[0].name == f"{sweep.phrase_policies[0].name}/t0.3/nodedupe"
    assert grid[0].dedupe is None and grid[0].thresholds == (0.3,)
    names = [item.name for item in grid]
    assert len(set(names)) == len(names)
    band = next(item for item in grid if item.name.startswith("route/band0.3-0.5-0.7/"))
    assert band.thresholds == (0.3, 0.5, 0.7)
    assert any(item.name == "route/t0.5/iou0.8" for item in grid)


def tally(**values: int) -> Tally:
    return Tally(**values)


def test_selection_follows_the_ordered_criteria_and_grid_order_breaks_ties(world: World) -> None:
    grid = [world.config("route", (value,)) for value in (0.3, 0.4, 0.5)]
    criteria = world.loaded.profile.sweep.selection
    tallies = {
        grid[0].name: tally(false_attestations=2, attested_positives=9),
        grid[1].name: tally(false_attestations=0, attested_positives=5),
        grid[2].name: tally(false_attestations=0, attested_positives=5),
    }
    assert select(tallies, grid, criteria).thresholds == (0.4,)  # fewer false, then the earlier
    tallies[grid[2].name] = tally(false_attestations=0, attested_positives=6)
    assert select(tallies, grid, criteria).thresholds == (0.5,)
    flipped = (SelectionCriterion(metric="attested_positives", direction="max"),)
    tallies[grid[0].name] = tally(false_attestations=2, attested_positives=9)
    assert select(tallies, grid, flipped).thresholds == (0.3,)


def test_leave_one_out_selects_without_the_held_out_group_and_scores_only_it(world: World) -> None:
    a, b = world.config("route", (0.3,)), world.config("route", (0.5,))
    per_config = {
        a.name: {"x": tally(false_attestations=3), "y": tally(false_attestations=0), "z": tally()},
        b.name: {"x": tally(false_attestations=0), "y": tally(false_attestations=1), "z": tally()},
    }
    folds = leave_one_group_out(
        per_config, [a, b], ["x", "y", "z"], world.loaded.profile.sweep.selection
    )
    chosen = {fold.group: fold.chosen.name for fold in folds}
    # Holding out x leaves a with 0 and b with 1 false attestations: a is chosen and then
    # pays x's 3; holding out y leaves a with 3 and b with 0: b is chosen and pays y's 1.
    assert chosen["x"] == a.name and chosen["y"] == b.name
    held = {fold.group: fold.held_out.false_attestations for fold in folds}
    assert held == {"x": 3, "y": 1, "z": 0}


def test_the_sweep_reports_every_configuration_and_writes_new_files_only(world: World) -> None:
    noise = {world.count_set.cases[0].candidate_sha256: {"cups": [0.4], "cup": [0.4]}}
    recounter = world.recounter(world.dump(noise))
    result = run_sweep(recounter, world.loaded, world.report, REPORT_DIGEST)
    document = result.document
    sweep = world.loaded.profile.sweep
    assert len(document["configs"]) == len(build_grid(sweep))
    assert document["dump"]["complete"] and document["dump"]["model"]["dtype"] == "bfloat16"
    assert document["thresholds_in_dtype"]["0.3"] == 0.30078125
    assert document["baseline_parity_differences"] == []
    assert document["groups"] == ["birds", "bowls", "cups", "eggs"]
    assert {fold["group"] for fold in document["leave_one_entity_out"]["folds"]} == set(
        document["groups"]
    )
    assert document["baseline"]["config"] == "route/t0.5/nodedupe"
    assert any(
        item["config"] == document["selected_in_sample"]["config"] for item in document["configs"]
    )
    best = document["configs"][0]["total"]
    assert best["false_attestations"] == min(
        i["total"]["false_attestations"] for i in document["configs"]
    )
    assert "| config |" in result.markdown and "leave-one-entity-out (held out)" in result.markdown
    assert "not run: translation" in result.markdown
    json.dumps(document, allow_nan=False)
    targets = write_outputs(ProjectPaths(world.root), world.loaded, result)
    assert [item.name for item in targets] == [
        f"{sweep.output_name}.json",
        f"{sweep.output_name}.md",
    ]
    assert json.loads(targets[0].read_text(encoding="utf-8"))["schema"] == "sam-count-sweep/1"
    before = targets[0].read_bytes()
    with pytest.raises(SweepError, match="already exists"):
        write_outputs(ProjectPaths(world.root), world.loaded, result)
    assert targets[0].read_bytes() == before


def test_a_baseline_that_differs_from_the_stored_report_is_listed(world: World) -> None:
    case = world.count_set.cases[0]
    recounter = world.recounter(world.dump({case.candidate_sha256: {"cups": [0.6]}}))
    result = run_sweep(recounter, world.loaded, world.report, REPORT_DIGEST)
    differences = result.document["baseline_parity_differences"]
    assert differences and {item["case"] for item in differences} == {case.case_id}
    assert differences[0]["stored_candidate"] == 3 and differences[0]["recounted_candidate"] == 4
    assert "Baseline differs from the stored report" in result.markdown


def test_a_status_only_difference_to_the_stored_report_is_listed(world: World) -> None:
    # The candidate counts agree; only the stored requirement status differs.
    from image_correction.audit_plan import RequirementStatus
    from image_correction.sam_count_sweep import baseline_parity

    recounter = world.recounter()
    config = world.config("route", (0.5,))
    assert baseline_parity(recounter, world.report, config) == []  # the double agrees as built
    rows = list(world.report.rows)
    position = next(
        number
        for number, item in enumerate(rows)
        if item.sam is not None and item.sam.candidate is not None
    )
    row = rows[position]
    other = next(item for item in RequirementStatus if item != row.status)
    rows[position] = row.model_copy(update={"status": other})
    report = world.report.model_copy(update={"rows": tuple(rows)})
    differences = baseline_parity(recounter, report, config)
    assert len(differences) == 1
    (difference,) = differences
    assert difference["stored_candidate"] == difference["recounted_candidate"]
    assert difference["stored_status"] == other.value
    assert difference["recounted_status"] == (None if row.status is None else row.status.value)


def test_the_oracle_policy_never_competes_and_is_reported_as_an_upper_bound(
    project_tmp: Path,
) -> None:
    world = World(project_tmp)
    world.loaded = loaded_profile(
        project_tmp,
        dump={
            "variants": {
                "singular": True,
                "plural": True,
                "irregular_plurals": {},
                "oracle_nouns": {"cups": "cups", "eggs": "eggs", "birds": "birds"},
            }
        },
        sweep={
            "phrase_policies": [
                {"name": "route", "kinds": ["route"], "selectable": True},
                {"name": "oracle", "kinds": ["oracle"], "selectable": False},
            ]
        },
    )
    # The route phrase over-counts the first candidate image at every threshold; the oracle
    # noun (the singular here) is clean, so an unrestricted selection would pick the oracle.
    first = world.count_set.cases[0]
    noise = {first.candidate_sha256: {"cups": [0.9]}}
    trials = [
        {
            "case_id": trial.case_id,
            "index": trial.index,
            "concept_refusal": None,
            "phrases": {
                **phrases_of(trial.entity),
                "oracle": singular_of(route_of(trial.entity), NOUN_FORMS),
            },
        }
        for trial in world.count_set.trials()
    ]
    recounter = world.recounter(world.dump(noise, trials=trials))
    result = run_sweep(recounter, world.loaded, world.report, REPORT_DIGEST)
    document = result.document
    upper = document["upper_bound_not_deployable"]
    assert upper["policies"] == ["oracle"] and upper["selected_in_sample"]["policy"] == "oracle"
    assert upper["selected_in_sample"]["total"]["false_attestations"] == 0
    assert document["selected_in_sample"]["policy"] == "route"
    assert document["selected_in_sample"]["total"]["false_attestations"] > 0
    assert all(
        fold["chosen"].startswith("route/") for fold in document["leave_one_entity_out"]["folds"]
    )
    assert {item["policy"] for item in document["configs"] if not item["selectable"]} == {"oracle"}
    markdown = result.markdown
    assert "upper bound, not deployable (`oracle`), held out" in markdown
    assert "selection and folds use the selectable policies only: `route`" in markdown
    top = markdown.split("configurations by the selection rule", 1)[1]
    assert "oracle/" not in top


# --- the scripts --------------------------------------------------------------------------------


def load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"script_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_sweep_script_refuses_a_missing_profile_with_exit_2(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_script("sam_count_sweep")
    code = module.main(["--project-root", str(project_tmp), "--config", "configs/absent.yaml"])
    assert code == 2
    assert json.loads(capsys.readouterr().err)["status"] == "refused"


def test_the_sweep_script_refuses_a_missing_dump_with_exit_2(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_script("sam_count_sweep")
    code = module.main(["--project-root", str(world.root), "--config", "configs/p.yaml"])
    assert code == 2
    assert "refused" in capsys.readouterr().err


def test_the_dump_script_refuses_without_the_live_confirmation(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    module = load_script("sam_count_dump")
    argv = ["--project-root", str(world.root), "--config", "configs/p.yaml"]
    code = module.main([*argv, "--preflight-profile", DOUBLE_PROFILE])
    assert code == 2 and "--confirm-live" in capsys.readouterr().err
    assert not (world.root / "runs" / "sweep" / "dump.jsonl").exists()
