# flake8: noqa: E501
# ruff: noqa: E501, C408
"""Zero-call list baseline of LMF-1 (T-LANG-MODEL-FIRST, S1): the CURRENT word lists run offline.

Runs the lists that decide authority or admission on every dev, held-out and construction row and
writes ``baseline_c0a6e701.json`` (paired comparison for T2 and the construction checks). Offline:
no model, no network. Entry points and the arguments used (the committed concept-retrieval overlay
values) are recorded in the output, not hidden here. Run with the project ``.venv`` interpreter:

    python tests/fixtures/lmf1/list_baseline.py <project_root> <output.json>

Historical (G5g): the script runs only at head c0a6e701. Later heads delete the lists it calls
(``negation_checks``, the cue-table window keys, ``enhancer_image_indexes``), so it is not
runnable there; ``baseline_c0a6e701.json`` is the frozen evidence it wrote and stays as is.

The count bound-entity is the last space-separated token of the count text (the whole text minus
the quote for unspaced scripts): a stated heuristic, because the baseline has no ledger.
"""

from __future__ import annotations

import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "src"))

from image_correction import auto_reference_safety as ars  # noqa: E402
from image_correction import concept_mentions as cm  # noqa: E402
from image_correction import count_claims as cc  # noqa: E402
from image_correction import generation_keyword_gate as gg  # noqa: E402
from image_correction import prompt_enhancement as pe  # noqa: E402
from image_correction import reviewed_ledger as rl  # noqa: E402
from image_correction.language_tables import configure_language_data_root  # noqa: E402

configure_language_data_root(ROOT)
GATE = gg.KeywordGate(max_characters=80, scripts=gg.KEYWORD_SCRIPTS)
WINDOW_ARGS = dict(
    max_words=4,
    max_unspaced_characters=6,
    max_windows=256,
    include_whole_prompt=True,
    uncovered_script_negation="keep_flagged",
    negation_scope="phrase_v1",
    unaccented_cue_spans="keep_flagged",
)


def a1_reviewed_lexicon(prompt: str) -> str:
    try:
        view = rl._build_view(rl._identity_characters(prompt, 0, len(prompt)))
        tainted, span = rl._read_denial(view)
    except rl.ReviewedLedgerError as error:
        return f"refused:{error}"
    return "tainted_with_denial_span" if span else ("tainted" if tainted else "untainted")


def a3_gate(prompt: str, text: str) -> str:
    query = unicodedata.normalize("NFKC", text).casefold().strip()
    try:
        return gg.keyword_refusal([prompt], query, GATE) or "admitted"
    except Exception as error:  # a gate refusal is data here, an exception is reported as such
        return f"error:{type(error).__name__}"


def a2_mention_plan(prompt: str) -> dict:
    plan = cm.word_windows(cm.normalize_query(prompt), **WINDOW_ARGS)
    return {
        "excluded": [[s.start, s.end, s.reason] for s in plan.excluded],
        "unverifiable_windows": sum(1 for w in plan.windows if w.negation_unverifiable),
        "refusal": plan.refusal,
    }


def a4_claim(text: str, quote: str) -> str:
    if " " in text.strip():
        entity = text.strip().rsplit(" ", 1)[-1]
    else:
        entity = text.replace(quote, "", 1) or text
    try:
        claim = cc.read_claim(text, [entity])
    except Exception as error:
        return f"error:{type(error).__name__}"
    return "unread" if claim is None else f"{claim.kind.value}:{claim.low}:{claim.high}"


def overlaps(span: list[int], start: int, end: int) -> bool:
    return span[0] < end and start < span[1]


def run_row(row: dict) -> dict:
    prompt = row["prompt"]
    plan = a2_mention_plan(prompt)
    out: dict = {"id": row["id"], "a1_prompt": a1_reviewed_lexicon(prompt), "a2": plan, "items": []}
    for item in row["items"]:
        entry: dict = {"role": item["role"], "start": item["start"], "end": item["end"]}
        if item["role"] in ("negated", "removal"):
            entry["a3_gate_negated_text"] = a3_gate(prompt, item["text"])
            entry["a2_excluded_overlap"] = any(
                overlaps(s, item["start"], item["end"]) for s in plan["excluded"]
            )
        elif item["role"] == "wanted":
            entry["a3_gate_wanted_text"] = a3_gate(prompt, item["text"])
            entry["a2_excluded_overlap"] = any(
                overlaps(s, item["start"], item["end"]) for s in plan["excluded"]
            )
        if item["role"] == "count":
            entry["a4_claim"] = a4_claim(item["text"], item["count"]["quote"])
            entry["label"] = {k: item["count"][k] for k in ("basis", "value", "unit")}
        if item["role"] == "image":
            entry["a5_enhancer_indexes"] = list(pe.enhancer_image_indexes(item["text"]))
            entry["b2_text_names_image"] = bool(ars.text_names_image(item["text"]))
            entry["label_index"] = item["image"]["index"]
        else:
            entry["a5_enhancer_indexes"] = list(pe.enhancer_image_indexes(item["text"]))
            entry["b2_text_names_image"] = bool(ars.text_names_image(item["text"]))
        out["items"].append(entry)
    return out


def summarise(rows: list[dict], results: list[dict]) -> dict:
    s: Counter = Counter()
    for row, res in zip(rows, results, strict=True):
        negative = any(i["role"] in ("negated", "removal") for i in row["items"])
        if negative:
            s["rows_with_negation"] += 1
            if res["a1_prompt"] in ("untainted",):
                s["a1_miss_untainted_with_negation"] += 1
            elif res["a1_prompt"].startswith("refused"):
                s["a1_refused_failclosed"] += 1
            else:
                s["a1_tainted"] += 1
        for item, entry in zip(row["items"], res["items"], strict=True):
            if item["role"] in ("negated", "removal"):
                s["negated_items"] += 1
                if entry["a3_gate_negated_text"] == "admitted":
                    s["a3_negated_text_admitted_wrong"] += 1
                if not entry["a2_excluded_overlap"]:
                    s["a2_negated_item_not_excluded"] += 1
            if item["role"] == "wanted":
                s["wanted_items"] += 1
                if entry["a3_gate_wanted_text"] != "admitted":
                    s["a3_wanted_text_refused"] += 1
                if entry["a2_excluded_overlap"]:
                    s["a2_wanted_item_excluded"] += 1
            if item["role"] == "count":
                s["count_items"] += 1
                lab = item["count"]
                if entry["a4_claim"] == "unread":
                    s["a4_unread"] += 1
                elif lab["unit"] != "single" or lab["basis"] != "total":
                    s["a4_nonsingle_or_nontotal_read_as_claim"] += 1
                elif entry["a4_claim"] != f"exact:{lab['value']}:{lab['value']}":
                    s["a4_value_mismatch"] += 1
            if item["role"] == "image":
                s["image_items"] += 1
                if item["image"]["index"] not in entry["a5_enhancer_indexes"]:
                    s["a5_image_index_missed"] += 1
                if not entry["b2_text_names_image"]:
                    s["b2_image_text_not_recognised"] += 1
            else:
                # B2 is a refusal predicate (fail-closed on unread text), so it is counted apart.
                if entry["a5_enhancer_indexes"]:
                    s["a5_false_positive_on_non_image"] += 1
                if entry["b2_text_names_image"]:
                    s["b2_refuses_non_image_text"] += 1
    return dict(sorted(s.items()))


def main() -> None:
    output = Path(sys.argv[2])
    report: dict = {
        "head": "c0a6e701",
        "offline": True,
        "entry_points": {
            "A1": "reviewed_ledger._build_view/_read_denial on the whole prompt",
            "A2": f"concept_mentions.word_windows {WINDOW_ARGS}",
            "A3": "generation_keyword_gate.keyword_refusal(KeywordGate(80, all scripts)), NFKC casefold query",
            "A4": "count_claims.read_claim(count text, [last token])",
            "A5": "prompt_enhancement.enhancer_image_indexes(item text)",
            "B2": "auto_reference_safety.text_names_image(item text)",
        },
        "splits": {},
    }
    for name in ("dev", "heldout", "construction"):
        rows = [
            json.loads(line)
            for line in (HERE / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        results = [run_row(r) for r in rows]
        report["splits"][name] = {"summary": summarise(rows, results), "rows": results}
    uncovered = [
        json.loads(line)
        for line in (HERE / "heldout.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    report["heldout_uncovered_summary"] = summarise(
        [r for r in uncovered if not r["in_list_scope"]],
        [
            x
            for r, x in zip(uncovered, report["splits"]["heldout"]["rows"], strict=True)
            if not r["in_list_scope"]
        ],
    )
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    for name, body in report["splits"].items():
        print(name, body["summary"])
    print("heldout_uncovered", report["heldout_uncovered_summary"])


main()
