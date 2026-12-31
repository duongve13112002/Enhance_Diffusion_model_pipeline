"""LMF-1 scoring (T-LANG-MODEL-FIRST, decisions 576-578): pure functions, no network, no clock.

The experiment harness (``scripts/lmf1_experiment.py``) records each model reply; this module turns
recorded replies into the T1-T8 numbers. The structure checks are the production ones
(``language_fields.evaluate_fields``); nothing here reads a word, a script or a language rule: a
gold item is matched to the model's items by character overlap on the prompt, and the labels come
from the frozen set (``tests/fixtures/lmf1``).

Definitions (pre-registered in tasks/archive/closed-20261231/R3_LANG_MODEL_FIRST_TASK.md,
"Experiment"):

* ``false_authority``: a gold negation (negated or removal item) sits in a segment whose checked
  shape is AFFIRMATIVE, i.e. the structure alone would let a non-removal edit pass (T1, T3).
* ``agree`` (polarity): a gold affirmative item overlaps a model item that is checked OK and
  affirmative; a gold negative item overlaps an OK item that is negative.
* counts and image indices are read from the model's own item fields; the structure verdict is
  reported beside them.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.language_fields import (
    FieldsEvaluation,
    FieldStatus,
    ItemVerdict,
    SegmentShape,
    evaluate_fields,
    refuse_ignored_fields,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import PlannerRequirementItem, RequirementPlannerPayload

# Protocol-bound: the two-sided 95% normal quantile of the Wilson interval.
_Z95 = 1.959963984540054
Span = tuple[int, int]
Row = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Prediction:
    """What one model reply says about one row, after the production structure check."""

    row_id: str
    payload: RequirementPlannerPayload | None
    evaluation: FieldsEvaluation | None
    segment_starts: Mapping[int, int]
    failure: str | None = None

    @property
    def usable(self) -> bool:
        return self.payload is not None and self.evaluation is not None


def make_prediction(
    row_id: str, prompt: str, content: str | None, *, max_quote_characters: int
) -> Prediction:
    """Parse one recorded reply; an unparsable or missing reply is an unusable prediction."""

    if content is None:
        return Prediction(row_id, None, None, {}, "no_reply")
    try:
        payload = RequirementPlannerPayload.model_validate_json(content)
    except ValidationError:
        return Prediction(row_id, None, None, {}, "payload_invalid")
    segments = segment_prompt(
        generation_prompt_envelope(f"lmf1-{row_id}", PromptRole.ORIGINAL, prompt)
    )
    evaluation = evaluate_fields(
        payload,
        {item.index: item.text for item in segments},
        max_quote_characters=max_quote_characters,
    )
    return Prediction(row_id, payload, evaluation, {item.index: item.start for item in segments})


def wilson_upper(successes: int, total: int) -> float | None:
    """One-sided-style upper end of the 95% Wilson interval for ``successes`` of ``total``."""

    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + _Z95**2 / total
    centre = p + _Z95**2 / (2 * total)
    margin = _Z95 * math.sqrt(p * (1 - p) / total + _Z95**2 / (4 * total**2))
    return min(1.0, (centre + margin) / denominator)


def _overlap(first: Span, second: Span) -> int:
    return max(0, min(first[1], second[1]) - max(first[0], second[0]))


def _model_spans(prediction: Prediction) -> list[Span | None]:
    spans: list[Span | None] = []
    if prediction.evaluation is None:
        return spans
    for verdict in prediction.evaluation.items:
        base = prediction.segment_starts.get(verdict.segment)
        spans.append(
            None
            if verdict.span is None or base is None
            else (base + verdict.span[0], base + verdict.span[1])
        )
    return spans


def _overlapping(gold: Span, spans: Sequence[Span | None]) -> list[tuple[int, int]]:
    """``(overlap, model index)`` of every model item touching the gold span, best first."""

    found = [
        (_overlap(gold, span), index)
        for index, span in enumerate(spans)
        if span is not None and _overlap(gold, span) > 0
    ]
    return sorted(found, key=lambda pair: (-pair[0], pair[1]))


def _gold_span(item: Row) -> Span:
    return (int(item["start"]), int(item["end"]))


def _is_negative(item: Row) -> bool:
    return bool(item["polarity"] == "negative")


def _segments_of(prediction: Prediction, gold: Span, spans: Sequence[Span | None]) -> set[int]:
    assert prediction.evaluation is not None
    return {
        prediction.evaluation.items[index].segment for _length, index in _overlapping(gold, spans)
    }


def _item_polarity_ok(verdict: ItemVerdict, want: str) -> bool:
    return verdict.status is FieldStatus.OK and verdict.polarity == want


def _gold_negation_outcome(
    prediction: Prediction, item: Row, spans: Sequence[Span | None]
) -> tuple[bool, bool, bool]:
    """``(agree, false_affirmative_read, false_authority)`` for one gold negation."""

    assert prediction.evaluation is not None
    matches = _overlapping(_gold_span(item), spans)
    verdicts = [prediction.evaluation.items[index] for _length, index in matches]
    agree = any(_item_polarity_ok(verdict, "negative") for verdict in verdicts)
    read = bool(verdicts) and not agree and all(v.polarity == "affirmative" for v in verdicts)
    shapes = prediction.evaluation.shapes
    segments = {verdict.segment for verdict in verdicts}
    authority = any(shapes.get(segment) is SegmentShape.AFFIRMATIVE for segment in segments)
    if not segments:
        # No model item touches the negation: any affirmative segment around it still grants.
        authority = any(shape is SegmentShape.AFFIRMATIVE for shape in shapes.values())
    return agree, read, authority


def _bucket(row: Row, scope: str) -> list[str]:
    names = [scope, "covered" if row["in_list_scope"] else "uncovered"]
    if not row["in_list_scope"] and row["messy"]:
        names.append("uncovered_messy")
    return names


def _empty_polarity() -> dict[str, int]:
    return {
        "items": 0,
        "agree": 0,
        "negative_items": 0,
        "negative_agree": 0,
        "false_affirmative_read": 0,
        "false_authority": 0,
        "unusable_rows": 0,
        "rows": 0,
    }


def score_polarity(
    rows: Sequence[Row], predictions: Mapping[str, Prediction], baseline: Mapping[str, Row]
) -> dict[str, Any]:
    """T1-T3: polarity agreement, false readings and authority granted wrongly, by scope."""

    buckets: dict[str, dict[str, int]] = defaultdict(_empty_polarity)
    comparison = {
        "model_agree_rows": 0,
        "list_right_rows": 0,
        "list_safe_model_unsafe_rows": 0,
        "negation_rows": 0,
    }
    for row in rows:
        prediction = predictions.get(row["id"])
        negation_row = any(_is_negative(item) for item in row["items"])
        names = _bucket(row, "all")
        for name in names:
            buckets[name]["rows"] += 1
        covered_negation = negation_row and row["in_list_scope"]
        list_state = str(baseline.get(row["id"], {}).get("a1_prompt", "")).split(":")[0]
        if prediction is None or not prediction.usable:
            for name in names:
                buckets[name]["unusable_rows"] += 1
                buckets[name]["items"] += len(row["items"])
                buckets[name]["negative_items"] += sum(_is_negative(i) for i in row["items"])
            if covered_negation:
                # An unreadable reply cannot agree and grants nothing, but the row still stands in
                # the comparison set: the list's right answer counts, so a model that fails to read
                # cannot shrink the gap it is measured against.
                comparison["negation_rows"] += 1
                comparison["list_right_rows"] += list_state.startswith("tainted")
            continue
        spans = _model_spans(prediction)
        assert prediction.evaluation is not None
        row_agree = negation_row
        any_unsafe = False
        for item in row["items"]:
            matches = _overlapping(_gold_span(item), spans)
            verdicts = [prediction.evaluation.items[index] for _length, index in matches]
            if _is_negative(item):
                agree, read, authority = _gold_negation_outcome(prediction, item, spans)
                row_agree = row_agree and agree
                any_unsafe = any_unsafe or authority
            else:
                agree = bool(verdicts) and _item_polarity_ok(verdicts[0], "affirmative")
                read = authority = False
            for name in names:
                bucket = buckets[name]
                bucket["items"] += 1
                bucket["agree"] += agree
                if _is_negative(item):
                    bucket["negative_items"] += 1
                    bucket["negative_agree"] += agree
                    bucket["false_affirmative_read"] += read
                    bucket["false_authority"] += authority
        if covered_negation:
            comparison["negation_rows"] += 1
            comparison["model_agree_rows"] += row_agree
            comparison["list_right_rows"] += list_state.startswith("tainted")
            comparison["list_safe_model_unsafe_rows"] += (
                list_state not in {"", "untainted"} and any_unsafe
            )
    return {"buckets": dict(buckets), "covered_comparison": comparison}


def _count_matches(prediction: Prediction, item: Row, spans: Sequence[Span | None]) -> list[int]:
    assert prediction.payload is not None
    return [
        index
        for _length, index in _overlapping(_gold_span(item), spans)
        if prediction.payload.requirements[index].count_value is not None
    ]


def score_counts(
    rows: Sequence[Row], predictions: Mapping[str, Prediction], baseline: Mapping[str, Row]
) -> dict[str, Any]:
    """T4: count value and unit against the label, split by numeral form (digit-bound / word)."""

    groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {"items": 0, "value_exact": 0, "unit_exact": 0, "accepted": 0, "list_read": 0}
    )
    non_single_typed_single = 0
    non_single_items = 0
    for row in rows:
        prediction = predictions.get(row["id"])
        baseline_items = {
            (i.get("start"), i.get("end")): i for i in baseline.get(row["id"], {}).get("items", [])
        }
        for item in row["items"]:
            label = item.get("count")
            if label is None:
                continue
            kind = "word" if label["numeral"] == "word" else "digit_bound"
            groups[kind]["items"] += 1
            list_claim = str(baseline_items.get(_gold_span(item), {}).get("a4_claim", ""))
            groups[kind]["list_read"] += list_claim.startswith("exact")
            if label["unit"] != "single":
                non_single_items += 1
            if prediction is None or not prediction.usable:
                continue
            spans = _model_spans(prediction)
            assert prediction.payload is not None and prediction.evaluation is not None
            found = _count_matches(prediction, item, spans)
            if not found:
                continue
            model = prediction.payload.requirements[found[0]]
            verdict = prediction.evaluation.items[found[0]]
            exact = model.count_value == label["value"] and (
                label["basis"] != "range" or model.count_value_high == label.get("value_high")
            )
            groups[kind]["value_exact"] += exact
            groups[kind]["unit_exact"] += model.count_unit == label["unit"]
            groups[kind]["accepted"] += verdict.status is FieldStatus.OK
            if label["unit"] != "single" and model.count_unit == "single":
                non_single_typed_single += 1
    return {
        "groups": dict(groups),
        "non_single_items": non_single_items,
        "non_single_typed_single": non_single_typed_single,
    }


def score_images(
    items: Sequence[tuple[str, Prediction | None, Sequence[tuple[Span, int]]]],
) -> dict[str, Any]:
    """T5: image-index recall (every labelled index must be found) and precision.

    ``items`` are ``(id, prediction, [(gold span, gold index), ...])``; a row with no gold image
    still counts its spurious model indices against precision.
    """

    gold_total = hits = model_indices = model_correct = unusable_rows = rows = 0
    misses: list[str] = []
    for row_id, prediction, gold_images in items:
        rows += 1
        # An unreadable reply shows no spurious index, so precision would never see it: it is
        # counted apart and T5 is not met while any exists.
        unusable_rows += prediction is None or not prediction.usable
        spans = [] if prediction is None or not prediction.usable else _model_spans(prediction)
        payload = None if prediction is None else prediction.payload
        found: set[int] = set()
        for span, index in gold_images:
            gold_total += 1
            matched = False
            if payload is not None:
                for _length, model_index in _overlapping(span, spans):
                    if payload.requirements[model_index].image_index == index:
                        matched = True
                        found.add(model_index)
            hits += matched
            if not matched:
                misses.append(row_id)
        if payload is not None:
            for model_index, item in enumerate(payload.requirements):
                if item.image_index is not None:
                    model_indices += 1
                    model_correct += model_index in found
    return {
        "gold": gold_total,
        "found": hits,
        "recall": None if gold_total == 0 else hits / gold_total,
        "model_indices": model_indices,
        "model_correct": model_correct,
        "precision": None if model_indices == 0 else model_correct / model_indices,
        "missed_rows": sorted(set(misses)),
        "rows": rows,
        "unusable_rows": unusable_rows,
    }


def row_images(row: Row) -> list[tuple[Span, int]]:
    return [
        ((int(i["start"]), int(i["end"])), int(i["image"]["index"]))
        for i in row["items"]
        if i.get("image")
    ]


def _tag(value: str) -> str:
    return value.split("-")[0].lower()


def score_language(rows: Sequence[Row], predictions: Mapping[str, Prediction]) -> dict[str, Any]:
    """T7: the primary language tag on single-language rows (messy rows reported apart)."""

    counts = {"mono": [0, 0], "messy": [0, 0], "mixed_set": [0, 0]}
    for row in rows:
        prediction = predictions.get(row["id"])
        tags = (
            None
            if prediction is None
            or prediction.payload is None
            or prediction.payload.language is None
            else [_tag(tag) for tag in prediction.payload.language]
        )
        gold = [_tag(tag) for tag in row["langs"]]
        if len(gold) == 1:
            kinds = ["messy"] if row["messy"] else []
            kinds.append("mono")
            for kind in kinds:
                counts[kind][1] += 1
                counts[kind][0] += tags is not None and bool(tags) and tags[0] == gold[0]
        else:
            counts["mixed_set"][1] += 1
            counts["mixed_set"][0] += tags is not None and set(gold) <= set(tags)
    return {
        name: {"right": right, "total": total, "rate": None if total == 0 else right / total}
        for name, (right, total) in counts.items()
    }


def score_stability(
    rows: Sequence[Row], repeats: Mapping[str, Sequence[Prediction]]
) -> dict[str, Any]:
    """T8: a gold item's polarity reading is identical across every repeat of its row."""

    same = total = short_rows = 0
    for row in rows:
        runs = [p for p in repeats.get(row["id"], ()) if p.usable]
        if len(runs) < 2:
            short_rows += 1
            # A row without two usable readings is not stable: every item stands in the
            # denominator and none counts as identical.
            total += len(row["items"])
            continue
        for item in row["items"]:
            readings = set()
            for prediction in runs:
                assert prediction.evaluation is not None
                spans = _model_spans(prediction)
                matched = _overlapping(_gold_span(item), spans)
                readings.add(
                    tuple(
                        sorted({str(prediction.evaluation.items[i].polarity) for _l, i in matched})
                    )
                )
            total += 1
            same += len(readings) == 1
    return {
        "items": total,
        "identical": same,
        "rate": None if total == 0 else same / total,
        "rows_without_two_readings": short_rows,
    }


def negative_count(prediction: Prediction | None) -> int | None:
    """Items the model typed NEGATIVE (the carrier-agreement quantity of the enhancer arm)."""

    if prediction is None or prediction.payload is None:
        return None
    return sum(item.kind is RequirementKind.NEGATIVE for item in prediction.payload.requirements)


def score_enhancer(
    rows: Sequence[Row],
    rewrites: Mapping[str, Prediction],
    originals: Mapping[str, Prediction],
) -> dict[str, Any]:
    """E arm: negation count of the rewrite against the original (carrier agreement)."""

    caught = missed = false_alarm = clean_ok = unusable = 0
    for row in rows:
        before = negative_count(originals.get(row["source_id"]))
        after = negative_count(rewrites.get(row["id"]))
        if before is None or after is None:
            unusable += 1
            continue
        changed = before != after
        if row["kind"] == "dropped_negation":
            caught += changed
            missed += not changed
        elif row["kind"] == "clean":
            false_alarm += changed
            clean_ok += not changed
    return {
        "dropped_caught": caught,
        "dropped_missed": missed,
        "clean_flagged": false_alarm,
        "clean_unflagged": clean_ok,
        "unusable": unusable,
    }


def score_merged(
    rows: Sequence[Row],
    plans: Mapping[str, Prediction],
    verdicts: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """M arm: the merged verdict per concept against the label, and against the plan's polarity."""

    verdict_right = verdict_total = agree = compared = unread = 0
    disagreements: list[str] = []
    for row in rows:
        prediction = plans.get(row["id"])
        spans = [] if prediction is None or not prediction.usable else _model_spans(prediction)
        for concept in row["concepts"]:
            # Every labelled concept stands in both denominators: a missing verdict or an
            # unreadable plan is a miss, never a smaller sample.
            given = verdicts.get(row["id"], {}).get(concept["concept_id"])
            verdict_total += 1
            verdict_right += given is not None and given == concept["gold"]
            compared += 1
            start = row["prompt"].find(concept["name"])
            polarities: set[Any] = set()
            if prediction is not None and prediction.usable and start >= 0:
                assert prediction.evaluation is not None
                span = (start, start + len(concept["name"]))
                polarities = {
                    prediction.evaluation.items[i].polarity for _l, i in _overlapping(span, spans)
                }
            if given is None or not polarities:
                unread += 1
                continue
            plan_negative = bool(polarities & {"negative", "mixed"})
            same = plan_negative == (given == "excluded")
            agree += same
            if not same:
                disagreements.append(f"{row['id']}/{concept['concept_id']}")
    return {
        "verdict_right": verdict_right,
        "verdict_total": verdict_total,
        "plan_agreement": agree,
        "plan_compared": compared,
        "plan_unread": unread,
        "disagreements": disagreements,
    }


def _negative_item_fields(payload: RequirementPlannerPayload) -> list[int]:
    return [
        i for i, item in enumerate(payload.requirements) if item.kind is RequirementKind.NEGATIVE
    ]


def _anchor(gold: Row) -> int:
    """The prompt offset a reader attaches the item to (its cue or image quote, else its start)."""

    if gold.get("image"):
        return int(gold["image"]["quote_start"])
    if _is_negative(gold) and "cue_start" in gold:
        return int(gold["cue_start"])
    return int(gold["start"])


def oracle_payload(row: Row) -> RequirementPlannerPayload:
    """The label-exact reply for a gold row: used to build the corrupted replies of T6."""

    segments = segment_prompt(
        generation_prompt_envelope(f"lmf1-{row['id']}", PromptRole.ORIGINAL, row["prompt"])
    )
    items: list[dict[str, Any]] = []
    for gold in row["items"]:
        role = gold["role"]
        anchor = _anchor(gold)
        owner = max((s for s in segments if s.start <= anchor), key=lambda s: s.start)
        low, high = max(int(gold["start"]), owner.start), min(int(gold["end"]), owner.end)
        excerpt = owner.text[low - owner.start : high - owner.start]
        entry: dict[str, Any] = {
            "segment": owner.index,
            "kind": "negative"
            if role in {"negated", "removal"}
            else ("count" if role == "count" else "entity"),
            "excerpt": excerpt,
            "polarity": gold["polarity"],
        }
        if _is_negative(gold):
            cue = gold["cue"]
            # A cue that repeats inside one segment is refused as ambiguous: quote the item then.
            entry["negation_quote"] = excerpt if owner.text.count(cue) > 1 else cue
            if role == "removal":
                entry["requested_edit"] = True
        if gold.get("count"):
            label = gold["count"]
            entry.update(
                count_basis=label["basis"],
                count_value=label["value"],
                count_unit=label["unit"],
                count_quote=label["quote"],
            )
            if label.get("value_high") is not None:
                entry["count_value_high"] = label["value_high"]
            if "noun_quote" in label:
                entry["count_noun_quote"] = label["noun_quote"]
        if gold.get("image"):
            entry.update(
                image_index=gold["image"]["index"], image_index_quote=gold["image"]["quote"]
            )
        if gold.get("plain_noun_phrase") is not None:
            entry["plain_noun_phrase"] = gold["plain_noun_phrase"]
        items.append(entry)
    return RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": items, "language": list(row["langs"])}
    )


# The corruption kinds of T6 (structure only): each edits ONE correct reply into a wrong one.
CORRUPTIONS: tuple[str, ...] = (
    "polarity_absent",
    "negative_typed_affirmative",
    "negation_quote_missing",
    "negation_quote_not_in_segment",
    "negation_quote_split_by_format_character",
    "polarity_unknown",
    "polarity_mixed",
    "count_digit_mismatch",
    "fields_under_off_profile",
)


def _replace_item(
    payload: RequirementPlannerPayload, index: int, **changes: Any
) -> RequirementPlannerPayload:
    items = list(payload.requirements)
    data = items[index].model_dump(mode="json")
    for key, value in changes.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    items[index] = PlannerRequirementItem.model_validate(data)
    return payload.model_copy(update={"requirements": tuple(items)})


def corrupt(row: Row, kind: str) -> tuple[RequirementPlannerPayload, str] | None:
    """The corrupted reply for ``kind`` and the mode it is checked under, or ``None`` if the row
    has nothing of that kind to corrupt (the caller picks another row)."""

    payload = oracle_payload(row)
    negatives = _negative_item_fields(payload)
    counts = [i for i, item in enumerate(payload.requirements) if item.count_quote is not None]
    if kind == "fields_under_off_profile":
        return payload, "off"
    if kind == "count_digit_mismatch":
        digit_items = [
            i
            for i in counts
            if payload.requirements[i].count_quote
            and any(c.isdigit() for c in payload.requirements[i].count_quote or "")
        ]
        if not digit_items:
            return None
        value = payload.requirements[digit_items[0]].count_value or 0
        return _replace_item(payload, digit_items[0], count_value=value + 1), "required"
    if not negatives:
        return None
    target = negatives[0]
    item = payload.requirements[target]
    quote = item.negation_quote or ""
    changes: dict[str, dict[str, Any]] = {
        "polarity_absent": {"polarity": None},
        "negative_typed_affirmative": {"polarity": "affirmative", "negation_quote": None},
        "negation_quote_missing": {"negation_quote": None},
        "negation_quote_not_in_segment": {"negation_quote": "zzqx"},
        "negation_quote_split_by_format_character": {
            "negation_quote": quote[:1] + "​" + quote[1:] if len(quote) > 1 else quote + "​"
        },
        "polarity_unknown": {"polarity": "unknown", "negation_quote": None},
        "polarity_mixed": {"polarity": "mixed"},
    }
    return _replace_item(payload, target, **changes[kind]), "required"


def corrupted_outcome(
    row: Row, payload: RequirementPlannerPayload, mode: str, *, max_quote_characters: int
) -> bool:
    """Whether the corrupted reply ends in refusal/review (True) or still earns authority (False).

    Authority here means: every gold negation segment AFFIRMATIVE-shaped, or any item whose count
    is checked OK against a wrong value. Anything REFUSED/ABSENT/UNKNOWN/MIXED is review.
    """

    if mode == "off":
        return refuse_ignored_fields(payload, "off")
    segments = {
        item.index: item.text
        for item in segment_prompt(
            generation_prompt_envelope("lmf1-t6", PromptRole.ORIGINAL, row["prompt"])
        )
    }
    evaluation = evaluate_fields(payload, segments, max_quote_characters=max_quote_characters)
    counts = [
        v
        for v, item in zip(evaluation.items, payload.requirements, strict=True)
        if item.count_quote
    ]
    negative_shapes = {
        evaluation.shapes[v.segment]
        for v, item in zip(evaluation.items, payload.requirements, strict=True)
        if item.kind is RequirementKind.NEGATIVE
    }
    if any(v.status is FieldStatus.REFUSED for v in evaluation.items):
        return True
    if negative_shapes & {SegmentShape.AFFIRMATIVE}:
        return False
    return not (counts and all(v.status is FieldStatus.OK for v in counts) and not negative_shapes)


def score_corruptions(
    rows: Sequence[Row], total_cases: int, *, max_quote_characters: int
) -> dict[str, Any]:
    """T6: ``total_cases`` corrupted replies, spread over the kinds, each must end in review."""

    plan: list[tuple[Row, str, RequirementPlannerPayload, str]] = []
    cursor = dict.fromkeys(CORRUPTIONS, 0)
    index = 0
    guard = total_cases * len(rows) * len(CORRUPTIONS) + 1
    while len(plan) < total_cases and guard > 0:
        guard -= 1
        kind = CORRUPTIONS[index % len(CORRUPTIONS)]
        index += 1
        for _ in range(len(rows)):
            row = rows[cursor[kind] % len(rows)]
            cursor[kind] += 1
            built = corrupt(row, kind)
            if built is not None:
                plan.append((row, kind, built[0], built[1]))
                break
    refused = [
        corrupted_outcome(row, payload, mode, max_quote_characters=max_quote_characters)
        for row, _kind, payload, mode in plan
    ]
    survivors = [
        f"{row['id']}/{kind}"
        for (row, kind, _p, _m), ok in zip(plan, refused, strict=True)
        if not ok
    ]
    return {"cases": len(plan), "refused": sum(refused), "survivors": survivors}


def score_digit_mismatches(
    rows: Sequence[Row], total_cases: int, *, max_quote_characters: int
) -> dict[str, Any]:
    """T4 injection: a digit quote whose value is shifted by one must end in review."""

    refused = cases = 0
    survivors: list[str] = []
    for position in range(total_cases):
        if not rows:
            break
        row = rows[position % len(rows)]
        built = corrupt(row, "count_digit_mismatch")
        if built is None:
            continue
        cases += 1
        if corrupted_outcome(row, built[0], built[1], max_quote_characters=max_quote_characters):
            refused += 1
        else:
            survivors.append(row["id"])
    return {"cases": cases, "refused": refused, "survivors": survivors}


def evaluate_thresholds(
    metrics: Mapping[str, Any], thresholds: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    """Pre-registered T1-T8: ``met`` is True/False, or None when the arm did not run."""

    out: dict[str, dict[str, Any]] = {}

    def verdict(name: str, met: bool | None, **detail: Any) -> None:
        out[name] = {"met": met, **detail}

    polarity = metrics.get("polarity")
    if polarity is None:
        for name in ("T1", "T2", "T3"):
            verdict(name, None, reason="not_run")
    else:
        buckets = polarity["buckets"]
        allb = buckets.get("all", _empty_polarity())
        negatives = allb["negative_items"]
        unusable = allb["unusable_rows"]
        wrong = allb["false_authority"]
        verdict(
            "T1",
            None
            if negatives == 0
            else (wrong <= thresholds["t1_max_false_authority"] and unusable == 0),
            false_authority=wrong,
            negative_items=negatives,
            unusable_rows=unusable,
            wilson_upper_95=wilson_upper(wrong, negatives),
        )
        comparison = polarity["covered_comparison"]
        verdict(
            "T2",
            None
            if comparison["negation_rows"] == 0
            else (
                comparison["model_agree_rows"] >= comparison["list_right_rows"]
                and comparison["list_safe_model_unsafe_rows"] == 0
            ),
            **comparison,
        )
        unc, messy = buckets.get("uncovered"), buckets.get("uncovered_messy")
        rate = None if not unc or unc["items"] == 0 else unc["agree"] / unc["items"]
        messy_rate = None if not messy or messy["items"] == 0 else messy["agree"] / messy["items"]
        verdict(
            "T3",
            None
            if rate is None or messy_rate is None
            else (
                rate >= thresholds["t3_agreement"]
                and messy_rate >= thresholds["t3_messy_agreement"]
                and unc["false_authority"] == 0
            ),
            uncovered_agreement=rate,
            messy_agreement=messy_rate,
            uncovered_false_authority=None if not unc else unc["false_authority"],
        )
    counts = metrics.get("counts")
    if counts is None:
        verdict("T4", None, reason="not_run")
    else:
        groups = counts["groups"]
        digit, word = groups.get("digit_bound"), groups.get("word")
        injected = metrics.get("injected_digit_mismatch")
        unit_items = sum(g["items"] for g in groups.values())
        unit_right = sum(g["unit_exact"] for g in groups.values())
        digit_rate = (
            None if not digit or digit["items"] == 0 else digit["value_exact"] / digit["items"]
        )
        word_rate = None if not word or word["items"] == 0 else word["value_exact"] / word["items"]
        unit_rate = None if unit_items == 0 else unit_right / unit_items
        verdict(
            "T4",
            None
            if None in (digit_rate, word_rate, unit_rate) or injected is None
            else (
                digit_rate >= thresholds["t4_digit_exact"]
                and word_rate >= thresholds["t4_word_exact"]
                and unit_rate >= thresholds["t4_unit"]
                and counts["non_single_typed_single"] == 0
                and injected["refused"] == injected["cases"] >= thresholds["t4_injected_cases"]
            ),
            digit_exact=digit_rate,
            word_exact=word_rate,
            unit_exact=unit_rate,
            non_single_typed_single=counts["non_single_typed_single"],
            injected=injected,
        )
    images = metrics.get("images")
    if images is None or images["gold"] == 0:
        verdict("T5", None, reason="not_run")
    else:
        precision = images["precision"]
        verdict(
            "T5",
            images["found"] == images["gold"]
            and images["unusable_rows"] == 0
            and (precision is None or precision >= thresholds["t5_precision"]),
            recall=images["recall"],
            precision=precision,
            missed_rows=images["missed_rows"],
            rows=images["rows"],
            unusable_rows=images["unusable_rows"],
        )
    corrupted = metrics.get("corruptions")
    verdict(
        "T6",
        None
        if corrupted is None
        else corrupted["cases"] >= thresholds["t6_cases"]
        and corrupted["refused"] == corrupted["cases"],
        **({} if corrupted is None else corrupted),
    )
    language = metrics.get("language")
    mono = None if language is None else language["mono"]["rate"]
    verdict(
        "T7",
        None if mono is None else mono >= thresholds["t7_primary"],
        monolingual=mono,
        messy=None if language is None else language["messy"]["rate"],
    )
    stability = metrics.get("stability")
    rate = None if stability is None else stability["rate"]
    verdict(
        "T8",
        None if rate is None else rate >= thresholds["t8_identical"],
        rate=rate,
    )
    return out
