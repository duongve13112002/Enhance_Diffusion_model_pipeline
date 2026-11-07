"""Offline recount of the SAM 3 count dump (R3-SAM-COUNT-SWEEP, decision 330; no model).

Every configuration of the grid (phrase policy x threshold or stability band x overlap dedupe)
is re-scored from the stored candidates the way the ``sam`` route scores a claim: the clean
SAM count goes through the production ``sam_reading`` and ``row_flags`` on the set's own
``Trial`` objects, so exact, unverifiable, attested and false-attestation mean what they mean
in the qualification report. A leave-one-entity-out run then picks a configuration without
looking at the held-out entity.

Scoring facts the recount mirrors (HF ``post_process_instance_segmentation`` and the route):

* a candidate is kept when ``score > threshold`` (strict), the threshold compared in the
  model dtype (a bf16 tensor compares against the threshold rounded to bf16, so 0.3 is
  0.30078125; ``quantize_threshold``);
* there is no NMS, so overlap dedupe is a probe of this tool, not the route's behaviour;
* more than ``max_count`` kept candidates is ``over_limit`` (no reading); a dump cut at
  ``max_candidates`` whose lowest stored score is still above the threshold is
  ``review_required`` (no reading), never a short count.
"""

from __future__ import annotations

import json
import re
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Final, Literal

import numpy as np

from image_correction.count_qualification import (
    CountQualificationReport,
    CountVerifierSet,
    Trial,
    row_flags,
    set_digest,
)
from image_correction.paths import ProjectPaths
from image_correction.sam_count_dump_records import (
    CandidateRecord,
    DumpData,
    QueryRecord,
    TrialPhrases,
)
from image_correction.sam_count_route import CLEAN_SAM_COUNTS, sam_reading
from image_correction.sam_count_sweep_profile import (
    DUMP_DIRECTORIES,
    DedupeSetting,
    LoadedProfile,
    PhrasePolicy,
    SelectionCriterion,
    SweepSettings,
    resolve_inside,
)
from image_correction.sam_mask_rle import RunLengthMask, overlap

SWEEP_SCHEMA: Final = "sam-count-sweep/1"
CountStatus = Literal["counted", "not_detected", "over_limit", "review_required"]
Reading = Literal["exact", "over", "under", "none"]


class SweepError(Exception):
    """The recount cannot run on this dump, set or profile; nothing was written."""


# --- thresholds in the model dtype -------------------------------------------------------------


def quantize_threshold(value: float, dtype: str) -> float:
    """``value`` rounded to ``dtype`` as torch rounds a Python scalar compared with a tensor.

    Verified against ``torch.tensor(value, dtype=...)`` for bf16 and fp16 (CPU, torch 2.14).
    """

    if dtype == "float32":
        return float(struct.unpack(">f", struct.pack(">f", value))[0])
    if dtype == "float16":
        return float(np.float16(value))
    if dtype == "bfloat16":
        bits = int(struct.unpack(">I", struct.pack(">f", value))[0])
        bits = ((bits + 0x7FFF + ((bits >> 16) & 1)) >> 16) << 16
        return float(struct.unpack(">f", struct.pack(">I", bits))[0])
    raise SweepError(f"unknown dtype {dtype!r}")


# --- one query: kept candidates and the count --------------------------------------------------


def kept_scores(
    candidates: Sequence[CandidateRecord], dedupe: DedupeSetting | None
) -> tuple[float, ...]:
    """Scores of the candidates that survive greedy overlap dedupe, in descending order.

    The stored order is descending by score; a candidate is dropped when it overlaps an
    already kept (higher scoring) one by more than ``dedupe.threshold``. A candidate's fate
    depends only on higher scoring candidates, so dropping the ones at or below a score
    threshold afterwards equals deduping the thresholded set: the count is monotone in the
    threshold.
    """

    if dedupe is None:
        return tuple(item.score for item in candidates)
    kept: list[tuple[float, RunLengthMask]] = []
    for item in candidates:
        mask = item.rle.mask()
        if all(overlap(dedupe.metric, mask, other) <= dedupe.threshold for _, other in kept):
            kept.append((item.score, mask))
    return tuple(score for score, _ in kept)


def count_at(
    kept: Sequence[float],
    lowest_stored: float | None,
    truncated: bool,
    threshold: float,
    max_count: int,
) -> tuple[CountStatus, int | None]:
    """The route's status and clean count for one query at ``threshold`` (already in dtype)."""

    count = sum(1 for score in kept if score > threshold)
    if count > max_count:
        return "over_limit", None
    if truncated and (lowest_stored is None or lowest_stored > threshold):
        return "review_required", None
    return ("counted", count) if count else ("not_detected", 0)


def clean_value(status: CountStatus, count: int | None) -> int | None:
    return count if status in CLEAN_SAM_COUNTS else None


# --- the grid ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Config:
    """One cell of the grid: ``thresholds`` of length one is a plain threshold, else a band."""

    name: str
    policy: PhrasePolicy
    dedupe: DedupeSetting | None
    thresholds: tuple[float, ...]


def _label(value: float) -> str:
    return f"{value:.4g}"


def build_grid(sweep: SweepSettings) -> tuple[Config, ...]:
    """policy x dedupe (none first) x (every threshold, then every band), in profile order."""

    steps = [(item,) for item in sweep.thresholds] + [tuple(band) for band in sweep.stability_bands]
    dedupes: list[DedupeSetting | None] = [None, *sweep.dedupe]
    grid: list[Config] = []
    for policy in sweep.phrase_policies:
        for dedupe in dedupes:
            for step in steps:
                level = (
                    f"t{_label(step[0])}"
                    if len(step) == 1
                    else "band" + "-".join(_label(item) for item in step)
                )
                nms = "nodedupe" if dedupe is None else f"{dedupe.metric}{_label(dedupe.threshold)}"
                grid.append(
                    Config(
                        name=f"{policy.name}/{level}/{nms}",
                        policy=policy,
                        dedupe=dedupe,
                        thresholds=step,
                    )
                )
    names = [item.name for item in grid]
    if len(names) != len(set(names)):
        raise SweepError("the sweep grid has duplicate configurations")
    return tuple(grid)


# --- tallies -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tally:
    """Claim and case counts; claims follow the qualification report's definitions."""

    trials: int = 0
    positives: int = 0
    negatives: int = 0
    attested: int = 0
    attested_positives: int = 0
    false_attestations: int = 0
    exact: int = 0
    unverifiable: int = 0
    cases: int = 0
    case_exact: int = 0
    case_over: int = 0
    case_under: int = 0
    case_none: int = 0

    def plus(self, other: Tally) -> Tally:
        return Tally(
            **{
                item.name: getattr(self, item.name) + getattr(other, item.name)
                for item in fields(self)
            }
        )

    def minus(self, other: Tally) -> Tally:
        return Tally(
            **{
                item.name: getattr(self, item.name) - getattr(other, item.name)
                for item in fields(self)
            }
        )

    def to_record(self) -> dict[str, int]:
        return {item.name: getattr(self, item.name) for item in fields(self)}


def reading_of(observed: int | None, accepted: Sequence[int]) -> Reading:
    """Where a clean candidate count sits against the accepted true counts."""

    if observed is None:
        return "none"
    if observed in accepted:
        return "exact"
    return "over" if observed > max(accepted) else "under"


# --- the recount -------------------------------------------------------------------------------


@dataclass(slots=True)
class Recounter:
    """Scores every trial under any configuration from one dump (no model, no randomness)."""

    dump: DumpData
    trials: tuple[Trial, ...]
    phrases: tuple[TrialPhrases, ...]
    cases_by_id: dict[str, tuple[str, str]]
    max_count: int
    dtype: str
    _kept: dict[tuple[str, str, str], tuple[float, ...]] = field(default_factory=dict)

    def _query(self, image_sha256: str, phrase: str) -> QueryRecord | None:
        image = self.dump.images.get(image_sha256)
        if image is None:
            return None
        return next((item for item in image.queries if item.phrase == phrase), None)

    def _kept_for(
        self, image_sha256: str, query: QueryRecord, dedupe: DedupeSetting | None
    ) -> tuple[float, ...]:
        key = (
            image_sha256,
            query.phrase,
            "none" if dedupe is None else f"{dedupe.metric}:{dedupe.threshold!r}",
        )
        cached = self._kept.get(key)
        if cached is None:
            cached = self._kept[key] = kept_scores(query.candidates, dedupe)
        return cached

    def image_count(
        self, image_sha256: str, phrase: str | None, config: Config
    ) -> tuple[CountStatus, int | None] | None:
        """One image and phrase under ``config``: the band's agreed status and count.

        ``None``: the dump holds no such query. A band whose thresholds disagree (or are not
        all clean) withholds the reading as ``review_required``.
        """

        if phrase is None:
            return None
        query = self._query(image_sha256, phrase)
        if query is None:
            return None
        kept = self._kept_for(image_sha256, query, config.dedupe)
        lowest = query.candidates[-1].score if query.candidates else None
        cells = [
            count_at(
                kept, lowest, query.truncated, quantize_threshold(item, self.dtype), self.max_count
            )
            for item in config.thresholds
        ]
        if len(set(cells)) == 1:
            return cells[0]
        return "review_required", None

    def policy_count(self, image_sha256: str, phrases: TrialPhrases, config: Config) -> int | None:
        """The clean count the policy's phrase variants all agree on, else ``None``."""

        values: list[int | None] = []
        for kind in config.policy.kinds:
            cell = self.image_count(image_sha256, phrases.phrases[kind], config)
            values.append(None if cell is None else clean_value(*cell))
        if any(item is None for item in values) or len(set(values)) != 1:
            return None
        return values[0]

    def score_trial(self, trial: Trial, phrases: TrialPhrases, config: Config) -> TrialScore:
        candidate_sha, source_sha = self.cases_by_id[trial.case_id]
        relative = trial.kind == "relative"
        candidate = self.policy_count(candidate_sha, phrases, config)
        source = self.policy_count(source_sha, phrases, config) if relative else None
        status, observation = sam_reading(
            trial.claim,
            trial.entity,
            candidate,
            relative=relative,
            source=source,
            fields=True,
            reading=trial.reading,
        )
        attested, false, exact, unverifiable = row_flags(trial, status, observation)
        return TrialScore(
            status=status.value,
            candidate=candidate,
            source=source,
            attested=attested,
            false_attestation=false,
            exact=exact,
            unverifiable=unverifiable,
        )

    def evaluate(self, config: Config, group_of: dict[str, str]) -> dict[str, Tally]:
        """The tally of ``config`` per leave-one-out group."""

        parts: dict[str, Tally] = {}
        seen_cases: set[str] = set()
        for trial, phrases in zip(self.trials, self.phrases, strict=True):
            score = self.score_trial(trial, phrases, config)
            group = group_of[trial.case_id]
            first = trial.case_id not in seen_cases
            seen_cases.add(trial.case_id)
            kind = reading_of(score.candidate, trial.accepted_candidates) if first else None
            parts[group] = parts.get(group, Tally()).plus(
                Tally(
                    trials=1,
                    positives=int(trial.positive),
                    negatives=int(not trial.positive),
                    attested=int(score.attested),
                    attested_positives=int(score.attested and trial.positive),
                    false_attestations=int(score.false_attestation),
                    exact=int(score.exact),
                    unverifiable=int(score.unverifiable),
                    cases=int(first),
                    case_exact=int(kind == "exact"),
                    case_over=int(kind == "over"),
                    case_under=int(kind == "under"),
                    case_none=int(kind == "none"),
                )
            )
        return parts


@dataclass(frozen=True, slots=True)
class TrialScore:
    status: str
    candidate: int | None
    source: int | None
    attested: bool
    false_attestation: bool
    exact: bool
    unverifiable: bool


def total_of(parts: dict[str, Tally]) -> Tally:
    total = Tally()
    for item in parts.values():
        total = total.plus(item)
    return total


# --- selection ---------------------------------------------------------------------------------


def selection_key(tally: Tally, criteria: Sequence[SelectionCriterion]) -> tuple[int, ...]:
    """Lower is better; the profile's ordered criteria, ties left to grid order."""

    return tuple(
        getattr(tally, item.metric) * (1 if item.direction == "min" else -1) for item in criteria
    )


def select(
    tallies: dict[str, Tally], grid: Sequence[Config], criteria: Sequence[SelectionCriterion]
) -> Config:
    """The best configuration by ``criteria``; the earliest in grid order breaks a tie."""

    return min(grid, key=lambda item: selection_key(tallies[item.name], criteria))


@dataclass(frozen=True, slots=True)
class Fold:
    group: str
    chosen: Config
    held_out: Tally


def leave_one_group_out(
    per_config: dict[str, dict[str, Tally]],
    grid: Sequence[Config],
    groups: Sequence[str],
    criteria: Sequence[SelectionCriterion],
) -> tuple[Fold, ...]:
    """Select on all other groups, score on the held-out group (once per group)."""

    folds: list[Fold] = []
    for group in groups:
        training = {
            config.name: total_of(
                {key: value for key, value in per_config[config.name].items() if key != group}
            )
            for config in grid
        }
        chosen = select(training, grid, criteria)
        folds.append(
            Fold(group=group, chosen=chosen, held_out=per_config[chosen.name].get(group, Tally()))
        )
    return tuple(folds)


# --- binding the dump to the set ---------------------------------------------------------------


def group_map(trials: Iterable[Trial], pattern: str) -> dict[str, str]:
    compiled = re.compile(pattern)
    result: dict[str, str] = {}
    for trial in trials:
        found = compiled.match(trial.case_id)
        if found is None or not found.group("group"):
            raise SweepError(f"case {trial.case_id} has no leave-one-out group")
        result[trial.case_id] = found.group("group")
    return result


def make_recounter(
    dump: DumpData,
    count_set: CountVerifierSet,
    loaded: LoadedProfile,
    report_digest: str,
) -> Recounter:
    """Refuse a dump that is not of this set, report or grid; else the recounter."""

    sweep = loaded.profile.sweep
    header = dump.header
    trials = count_set.trials()
    if header.set_sha256 != set_digest(count_set):
        raise SweepError("the dump is not of this count set")
    if header.source_report.sha256 != report_digest:
        raise SweepError("the dump was not made from this source report")
    if len(header.trials) != len(trials) or any(
        (item.case_id, item.index) != (trial.case_id, trial.index)
        for item, trial in zip(header.trials, trials, strict=True)
    ):
        raise SweepError("the dump's trials are not the set's claims")
    if not dump.complete and not sweep.allow_partial_dump:
        raise SweepError(
            "the dump is incomplete (open, torn, failed or missing images) and "
            "sweep.allow_partial_dump is false"
        )
    steps = [*sweep.thresholds, *(item for band in sweep.stability_bands for item in band)]
    if min(steps) < header.model.floor_threshold:
        raise SweepError("a sweep threshold is below the dump's floor threshold")
    if header.max_candidates < header.max_count + 1:
        raise SweepError("the dump keeps fewer candidates than max_count + 1")
    enabled = {kind for item in header.trials for kind, text in item.phrases.items() if text}
    for policy in sweep.phrase_policies:
        missing = set(policy.kinds) - enabled
        if missing:
            raise SweepError(
                f"policy {policy.name} needs variants the dump lacks: {sorted(missing)}"
            )
    cases = {case.case_id: (case.candidate_sha256, case.source_sha256) for case in count_set.cases}
    return Recounter(
        dump=dump,
        trials=trials,
        phrases=header.trials,
        cases_by_id=cases,
        max_count=header.max_count,
        dtype=header.model.dtype,
    )


def baseline_parity(
    recounter: Recounter, report: CountQualificationReport, config: Config
) -> list[dict[str, Any]]:
    """Rows where the recount at the route's own setting differs from the stored report."""

    differences: list[dict[str, Any]] = []
    for trial, phrases, row in zip(recounter.trials, recounter.phrases, report.rows, strict=True):
        if row.sam is None or row.sam.candidate is None:
            continue
        score = recounter.score_trial(trial, phrases, config)
        reading = row.sam.candidate
        stored = reading.count if reading.status in CLEAN_SAM_COUNTS else None
        stored_status = None if row.status is None else row.status.value
        if stored != score.candidate or stored_status != score.status:
            differences.append(
                {
                    "case": row.case_id,
                    "index": row.index,
                    "stored_candidate": stored,
                    "recounted_candidate": score.candidate,
                    "stored_status": stored_status,
                    "recounted_status": score.status,
                }
            )
    return differences


# --- the report --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SweepResult:
    document: dict[str, Any]
    markdown: str


def _record(config: Config, per_group: dict[str, Tally], limit: int) -> dict[str, Any]:
    total = total_of(per_group)
    return {
        "config": config.name,
        "policy": config.policy.name,
        "selectable": config.policy.selectable,
        "thresholds": list(config.thresholds),
        "dedupe": None
        if config.dedupe is None
        else {"metric": config.dedupe.metric, "threshold": config.dedupe.threshold},
        "total": total.to_record(),
        "meets_gate": total.false_attestations <= limit,
        "per_group": {key: per_group[key].to_record() for key in sorted(per_group)},
    }


def _loeo_record(folds: Sequence[Fold], limit: int) -> dict[str, Any]:
    held_out = Tally()
    for fold in folds:
        held_out = held_out.plus(fold.held_out)
    return {
        "folds": [
            {
                "group": fold.group,
                "chosen": fold.chosen.name,
                "held_out": fold.held_out.to_record(),
            }
            for fold in folds
        ],
        "held_out_total": held_out.to_record(),
        "meets_gate": held_out.false_attestations <= limit,
        "chosen_configs": sorted({fold.chosen.name for fold in folds}),
    }


def run_sweep(
    recounter: Recounter,
    loaded: LoadedProfile,
    report: CountQualificationReport,
    report_digest: str,
) -> SweepResult:
    """Score the whole grid, select leave-one-entity-out and build the JSON and markdown.

    Only ``selectable`` policies compete in the selection and the folds; the others (the
    hand-labelled oracle) are scored and reported once, separately, as an upper bound.
    """

    sweep = loaded.profile.sweep
    grid = build_grid(sweep)
    group_of = group_map(recounter.trials, sweep.loeo_group_pattern)
    groups = sorted(set(group_of.values()))
    per_config = {config.name: recounter.evaluate(config, group_of) for config in grid}
    totals = {name: total_of(parts) for name, parts in per_config.items()}
    deployable = tuple(item for item in grid if item.policy.selectable)
    reference = tuple(item for item in grid if not item.policy.selectable)
    selected = select(totals, deployable, sweep.selection)
    folds = leave_one_group_out(per_config, deployable, groups, sweep.selection)
    baseline_name = next(
        (
            item.name
            for item in grid
            if item.policy.name == sweep.baseline.policy
            and item.dedupe is None
            and item.thresholds == (sweep.baseline.threshold,)
        ),
        None,
    )
    if baseline_name is None:
        raise SweepError("the baseline is not a cell of the grid")
    baseline = next(item for item in grid if item.name == baseline_name)
    limit = sweep.max_false_attestations
    ordered = sorted(grid, key=lambda item: selection_key(totals[item.name], sweep.selection))
    upper_bound: dict[str, Any] | None = None
    if reference:
        best = select(totals, reference, sweep.selection)
        upper_bound = {
            "policies": sorted({item.policy.name for item in reference}),
            "selected_in_sample": _record(best, per_config[best.name], limit),
            "leave_one_entity_out": _loeo_record(
                leave_one_group_out(per_config, reference, groups, sweep.selection), limit
            ),
        }
    header = recounter.dump.header
    document: dict[str, Any] = {
        "schema": SWEEP_SCHEMA,
        "set_sha256": header.set_sha256,
        "dump": {
            "sha256": recounter.dump.sha256,
            "complete": recounter.dump.complete,
            "torn_tail": recounter.dump.torn_tail,
            "images_planned": header.images_planned,
            "images_written": len(recounter.dump.images),
            "images_failed": len(recounter.dump.errors),
            "model": header.model.model_dump(mode="json"),
            "variants_not_run": [item.model_dump(mode="json") for item in header.variants_not_run],
        },
        "source_report_sha256": report_digest,
        "profile_sha256": loaded.sha256,
        "dump_profile_sha256": header.profile_sha256,
        "thresholds_in_dtype": {
            _label(value): quantize_threshold(value, recounter.dtype)
            for value in sorted({*sweep.thresholds, *(t for b in sweep.stability_bands for t in b)})
        },
        "selection_rule": [item.model_dump(mode="json") for item in sweep.selection],
        "max_false_attestations": limit,
        "groups": groups,
        "baseline": _record(baseline, per_config[baseline.name], limit),
        "baseline_parity_differences": baseline_parity(recounter, report, baseline),
        "selected_in_sample": _record(selected, per_config[selected.name], limit),
        "leave_one_entity_out": _loeo_record(folds, limit),
        "upper_bound_not_deployable": upper_bound,
        "configs": [_record(item, per_config[item.name], limit) for item in ordered],
    }
    return SweepResult(document=document, markdown=render_markdown(document, sweep))


def _row(label: str, tally: dict[str, int], gate: bool | None = None) -> str:
    cells = [
        label,
        str(tally["trials"]),
        str(tally["case_exact"]),
        str(tally["case_over"]),
        str(tally["case_under"]),
        str(tally["case_none"]),
        str(tally["attested_positives"]),
        str(tally["false_attestations"]),
        str(tally["exact"]),
        str(tally["unverifiable"]),
    ]
    if gate is not None:
        cells.append("yes" if gate else "no")
    return "| " + " | ".join(cells) + " |"


def render_markdown(document: dict[str, Any], sweep: SweepSettings) -> str:
    head = (
        "| config | claims | cases exact | over | under | none | attested positives "
        "| false attestations | claim exact | unverifiable |"
    )
    rule = "|" + "|".join(["---"] * 10) + "|"
    gated_head = head + " meets gate |"
    gated_rule = rule + "---|"
    dump = document["dump"]
    lines = [
        "# SAM 3 count sweep (offline recount)",
        "",
        f"- set `{document['set_sha256']}`; dump `{dump['sha256']}` "
        f"({'complete' if dump['complete'] else 'INCOMPLETE'}, "
        f"{dump['images_written']}/{dump['images_planned']} images, "
        f"{dump['images_failed']} failed)",
        f"- model `{dump['model']['repository']}@{dump['model']['revision']}`, "
        f"dtype {dump['model']['dtype']}, floor {dump['model']['floor_threshold']}",
        f"- false-attestation limit: {document['max_false_attestations']}",
        "- over/under/none are per case, the candidate image's clean count against the accepted "
        "true counts; the other columns are per claim",
        "- selection and folds use the selectable policies only: "
        + ", ".join(f"`{item.name}`" for item in sweep.phrase_policies if item.selectable),
    ]
    for item in dump["variants_not_run"]:
        lines.append(f"- not run: {item['variant']}: {item['reason']}")
    lines += ["", "## Baseline, selection and leave-one-entity-out", "", gated_head, gated_rule]
    lines.append(
        _row(
            f"baseline `{document['baseline']['config']}`",
            document["baseline"]["total"],
            document["baseline"]["meets_gate"],
        )
    )
    selected = document["selected_in_sample"]
    lines.append(
        _row(
            f"selected (in sample) `{selected['config']}`",
            selected["total"],
            selected["meets_gate"],
        )
    )
    loeo = document["leave_one_entity_out"]
    lines.append(
        _row("leave-one-entity-out (held out)", loeo["held_out_total"], loeo["meets_gate"])
    )
    upper = document["upper_bound_not_deployable"]
    if upper is not None:
        names = ", ".join(f"`{item}`" for item in upper["policies"])
        best = upper["selected_in_sample"]["config"]
        lines.append(
            _row(
                f"upper bound, not deployable ({names}), in sample `{best}`",
                upper["selected_in_sample"]["total"],
                upper["selected_in_sample"]["meets_gate"],
            )
        )
        lines.append(
            _row(
                f"upper bound, not deployable ({names}), held out",
                upper["leave_one_entity_out"]["held_out_total"],
                upper["leave_one_entity_out"]["meets_gate"],
            )
        )
    lines += [
        "",
        "### Folds",
        "",
        "| held-out group | chosen configuration | false attestations | attested positives |",
        "|---|---|---|---|",
    ]
    for fold in loeo["folds"]:
        lines.append(
            f"| {fold['group']} | `{fold['chosen']}` | {fold['held_out']['false_attestations']} "
            f"| {fold['held_out']['attested_positives']} |"
        )
    if document["baseline_parity_differences"]:
        lines += [
            "",
            "Baseline differs from the stored report on "
            f"{len(document['baseline_parity_differences'])} claim(s) "
            "(see the JSON `baseline_parity_differences`).",
        ]
    lines += [
        "",
        f"## Best {sweep.markdown_top_configs} configurations by the selection rule",
        "",
        gated_head,
        gated_rule,
    ]
    selectable_entries = [entry for entry in document["configs"] if entry["selectable"]]
    for entry in selectable_entries[: sweep.markdown_top_configs]:
        lines.append(_row(f"`{entry['config']}`", entry["total"], entry["meets_gate"]))
    return "\n".join(lines) + "\n"


def write_outputs(
    paths: ProjectPaths, loaded: LoadedProfile, result: SweepResult
) -> tuple[Path, Path]:
    """Write ``<name>.json`` and ``<name>.md`` to the output directory; refuse existing files."""

    sweep = loaded.profile.sweep
    directory = resolve_inside(paths, sweep.output_directory, DUMP_DIRECTORIES)
    targets = (directory / f"{sweep.output_name}.json", directory / f"{sweep.output_name}.md")
    if any(item.exists() for item in targets):
        raise SweepError("a sweep output already exists")
    directory.mkdir(parents=True, exist_ok=True)
    encoded = (
        json.dumps(result.document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        + "\n"
    ).encode("utf-8")
    for target, data in zip(targets, (encoded, result.markdown.encode("utf-8")), strict=True):
        with target.open("xb") as handle:
            handle.write(data)
    return targets


__all__ = [
    "SWEEP_SCHEMA",
    "Config",
    "Fold",
    "Recounter",
    "SweepError",
    "SweepResult",
    "Tally",
    "TrialScore",
    "baseline_parity",
    "build_grid",
    "count_at",
    "kept_scores",
    "leave_one_group_out",
    "make_recounter",
    "quantize_threshold",
    "reading_of",
    "run_sweep",
    "select",
    "write_outputs",
]
