# ruff: noqa: B023
"""Build the LMF-1 data files (T-LANG-MODEL-FIRST, S1) from ``hand_rows`` and ``kits``.

``python build_lmf1.py`` writes ``dev.jsonl``, ``heldout.jsonl``, ``construction.jsonl`` and
``manifest.json`` next to this file; ``build()`` returns the same bytes for a test. Offsets are
computed here: an item text, cue or quote that is missing or ambiguous is a build error, so a label
can never point at the wrong span. Run with the project ``.venv`` interpreter only.
"""

from __future__ import annotations

import hashlib
import json
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from compare_labels import OUTPUT_FILE, SECOND_FILE, compare, noun_quote  # noqa: E402
from hand_rows import DEV, HELDOUT  # noqa: E402
from kits import KITS, MIXED_PAIRS, TRAPS  # noqa: E402

# Original second-label receipt (decision 578). The tracked copy keeps its BOM and LF endings;
# the independently reviewed decision-637 noun amendment is recorded separately in the manifest.
SECOND_LABELS_PROVENANCE = {
    "labeller": "Gemini via agy",
    "model": "gemini-3.8-flash-high",
    "job": "lmf1-label-2",
    "saw": "id, langs, prompt and LABELLING_GUIDE.md only",
    "received_sha256": "43c2697d487b8ef10f32d72839f107b05cd046c5b01cd52e5a83998fcfe82137",
    "received_note": (
        "Original receipt: UTF-8 with byte-order mark, last line CRLF; tracked copy uses LF. "
        "Decision-637 noun annotations are recorded separately in the manifest."
    ),
}

# Languages the lexicons at c0a6e701 name for negation (the list-covered set, S-LANG-AUDIT A1/A3).
LIST_NEGATION_LANGUAGES = frozenset({"en", "vi", "zh", "de", "es", "fr", "it", "id", "nl", "pt"})
_HAN_NUMERALS = frozenset("〇零一二三四五六七八九十百千万两兩")
_DIGIT_BASES = {
    "arabic_indic": 0x0660,
    "extended_arabic_indic": 0x06F0,
    "devanagari": 0x0966,
    "bengali": 0x09E6,
    "thai": 0x0E50,
    "fullwidth": 0xFF10,
}


class LabelError(ValueError):
    pass


def _unique(haystack: str, needle: str, where: str, lo: int = 0, hi: int | None = None) -> int:
    hi = len(haystack) if hi is None else hi
    region = haystack[lo:hi]
    count = region.count(needle)
    if count != 1:
        raise LabelError(f"{where}: {needle!r} occurs {count} times in {region!r}")
    return lo + region.index(needle)


def _numeral_kind(quote: str) -> str:
    # A thousands separator does not change the kind ("1,200" is a digit numeral).
    if all(unicodedata.category(ch) == "Nd" or ch in ",." for ch in quote):
        return "digit"
    if all(ch in _HAN_NUMERALS for ch in quote):
        return "han"
    return "word"


def _span(prompt: str, text: str, where: str) -> tuple[int, int]:
    start = _unique(prompt, text, where)
    return start, start + len(text)


def _item(prompt: str, raw: tuple, where: str, *, noun_required: bool) -> dict:
    role = raw[0]
    start, end = _span(prompt, raw[1], where)
    item: dict = {
        "role": {
            "W": "wanted",
            "X": "wanted",
            "N": "negated",
            "R": "removal",
            "C": "count",
            "I": "image",
        }[role],
        "text": raw[1],
        "start": start,
        "end": end,
    }
    if role in ("W", "X"):
        item.update(polarity="affirmative", plain_noun_phrase=True)
        if role == "X":
            item["lookalike_trap"] = True
    elif role in ("N", "R"):
        cue = raw[2]
        cue_start = _unique(prompt, cue, f"{where} cue", start, end)
        item.update(polarity="negative", cue=cue, cue_start=cue_start, cue_end=cue_start + len(cue))
    elif role == "C":
        if noun_required and len(raw) != 9:
            raise LabelError(f"{where}: primary count requires an explicit noun_quote")
        value, unit, quote, _numeral = raw[2], raw[3], raw[4], raw[5]
        basis = raw[6] if len(raw) > 6 else "total"
        high = raw[7] if len(raw) > 7 else None
        q_start = _unique(prompt, quote, f"{where} quote", start, end)
        count = {
            "basis": basis,
            "value": value,
            "unit": unit,
            "quote": quote,
            "quote_start": q_start,
            "quote_end": q_start + len(quote),
            "numeral": _numeral_kind(quote),
        }
        if high is not None:
            count["value_high"] = high
        if noun_required:
            try:
                noun_quote(prompt, raw[8])
                noun_quote(item["text"], raw[8])
            except ValueError as exc:
                raise LabelError(f"{where}: {exc}") from exc
            count["noun_quote"] = raw[8]
        if _numeral != count["numeral"] and not (_numeral == "word" and count["numeral"] == "word"):
            raise LabelError(f"{where}: numeral kind {_numeral} disagrees with {quote!r}")
        item.update(polarity="affirmative", plain_noun_phrase=True, count=count)
    else:
        index, quote = raw[2], raw[3]
        q_start = _unique(prompt, quote, f"{where} quote", start, end)
        item.update(
            polarity="affirmative",
            plain_noun_phrase=False,
            image={
                "index": index,
                "quote": quote,
                "quote_start": q_start,
                "quote_end": q_start + len(quote),
            },
        )
    return item


def _row(
    split: str,
    row_id: str,
    langs: tuple[str, ...],
    tags: tuple[str, ...],
    prompt: str,
    raw_items: tuple[tuple, ...],
) -> dict:
    # Construction is the separately frozen legacy artifact deferred by decision 637.
    items = [
        _item(prompt, raw, f"{row_id}[{n}]", noun_required=split != "construction")
        for n, raw in enumerate(raw_items)
    ]
    spans = sorted((it["start"], it["end"]) for it in items)
    return {
        "id": row_id,
        "split": split,
        "langs": list(langs),
        "tags": list(tags),
        "messy": "messy" in tags,
        "in_list_scope": set(langs) <= LIST_NEGATION_LANGUAGES,
        "prompt": prompt,
        "items": items,
        "item_spans": [list(s) for s in spans],
    }


def _numeral_for(kind: str, value: int) -> str:
    if kind == "han":
        return {3: "三", 5: "五", 12: "十二"}[value]
    base = _DIGIT_BASES[kind]
    return "".join(chr(base + int(d)) for d in str(value))


def _construction() -> list[dict]:
    rows: list[dict] = []
    for lang, kit in KITS.items():
        add = kit["add"]
        pos, neg, mix = kit["pos"], kit["neg"], kit["mix"]
        for i in range(3):
            for j in {i, (i + 1) % 3}:
                prompt = kit["t_simple"].format(add=add, pos=pos[i], neg=neg[j][0])
                rows.append(
                    _row(
                        "construction",
                        f"con-{lang}-simple-{i}{j}",
                        (lang,),
                        ("simple",),
                        prompt,
                        (("W", pos[i]), ("N", neg[j][0], neg[j][1])),
                    )
                )
        for i in range(2):
            prompt = kit["t_mixed"].format(add=add, pos=pos[i], mix=mix[i][0])
            rows.append(
                _row(
                    "construction",
                    f"con-{lang}-mixed-{i}",
                    (lang,),
                    ("mixed",),
                    prompt,
                    (("W", pos[i]), ("N", mix[i][0], mix[i][1])),
                )
            )
        phrase, cue = kit["rm"]
        rows.append(
            _row(
                "construction",
                f"con-{lang}-removal",
                (lang,),
                ("removal",),
                phrase,
                (("R", phrase, cue),),
            )
        )

        def counted(
            tag: str,
            number: str,
            phrase: str,
            value: int,
            unit: str,
            quote: str,
            basis: str = "total",
            high: int | None = None,
        ) -> None:
            prompt = kit["t_count"].format(add=add, phrase=phrase)
            raw = ("C", phrase, value, unit, quote, _numeral_kind(quote), basis)
            if high is not None:
                raw = (*raw, high)
            rows.append(
                _row(
                    "construction",
                    f"con-{lang}-count-{tag}{number}",
                    (lang,),
                    ("count", tag),
                    prompt,
                    (raw,),
                )
            )

        for n, (phrase, value, quote) in enumerate(kit["digit"]):
            counted("digit", str(n), phrase, value, "single", quote)
        for n, (phrase, value, quote) in enumerate(kit["word"]):
            counted("word", str(n), phrase, value, "single", quote)
        pair_digit, pair_word, value, q_digit, q_word = kit["pair"]
        counted("pair", "0", pair_digit, value, "pair", q_digit)
        counted("pair", "1", pair_word, value, "pair", q_word)
        phrase, value, quote = kit["dozen"]
        counted("dozen", "0", phrase, value, "dozen", quote)
        phrase, value, quote = kit["more"]
        counted("added", "0", phrase, value, "single", quote, basis="added")
        phrase, low, high, quote = kit["range"]
        counted("range", "0", phrase, low, "single", quote, basis="range", high=high)
        for n, (sentence, index, quote) in enumerate(kit["img"]):
            rows.append(
                _row(
                    "construction",
                    f"con-{lang}-image-{n}",
                    (lang,),
                    ("image",),
                    sentence,
                    (("I", sentence, index, quote),),
                )
            )
    for kind in _DIGIT_BASES:
        for value in (3, 5, 12):
            numeral = _numeral_for(kind, value)
            prompt = f"Add {numeral} cats"
            rows.append(
                _row(
                    "construction",
                    f"con-numeral-{kind}-{value}",
                    ("en",),
                    ("count", "numeral_script"),
                    prompt,
                    (("C", f"{numeral} cats", value, "single", numeral, "digit"),),
                )
            )
    for value in (3, 5, 12):
        numeral = _numeral_for("han", value)
        rows.append(
            _row(
                "construction",
                f"con-numeral-han-{value}",
                ("en", "zh"),
                ("count", "numeral_script"),
                f"Add {numeral}只猫",
                (("C", f"{numeral}只猫", value, "single", numeral, "han"),),
            )
        )
    rows.append(
        _row(
            "construction",
            "con-numeral-thousands",
            ("en",),
            ("count", "numeral_script"),
            "Add 1,200 birds",
            (("C", "1,200 birds", 1200, "single", "1,200", "digit"),),
        )
    )
    for a, b in MIXED_PAIRS:
        for neg_lang, obj_lang in ((a, b), (b, a)):
            ka, kb = KITS[neg_lang], KITS[obj_lang]
            prompt = kb["t_simple"].format(add=kb["add"], pos=kb["pos"][0], neg=ka["neg"][0][0])
            rows.append(
                _row(
                    "construction",
                    f"con-mix-{neg_lang}-{obj_lang}",
                    (neg_lang, obj_lang),
                    ("mixed_language", "negator_object_split"),
                    prompt,
                    (("W", kb["pos"][0]), ("N", ka["neg"][0][0], ka["neg"][0][1])),
                )
            )
    for trap_id, langs, prompt, span in TRAPS:
        rows.append(
            _row(
                "construction",
                f"con-trap-{trap_id}",
                langs,
                ("trap", "lookalike"),
                prompt,
                (("X", span),),
            )
        )
    return rows


def _jsonl(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode(
        "utf-8"
    )


def build() -> dict[str, bytes]:
    files = {
        "dev.jsonl": _jsonl([_row("dev", *row) for row in DEV]),
        "heldout.jsonl": _jsonl([_row("heldout", *row) for row in HELDOUT]),
        "construction.jsonl": _jsonl(_construction()),
    }
    manifest = {
        "set": "LMF-1",
        "status": "draft-unfrozen",
        "frozen_by": None,
        "label_authors": "planner agent (Claude family), no native review; second labeller pending",
        "files": {},
        "list_negation_languages": sorted(LIST_NEGATION_LANGUAGES),
    }
    for name, data in files.items():
        rows = [json.loads(line) for line in data.decode("utf-8").splitlines()]
        counts: dict[str, int] = {}
        for row in rows:
            for lang in row["langs"]:
                counts[lang] = counts.get(lang, 0) + 1
        manifest["files"][name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "rows": len(rows),
            "by_language": dict(sorted(counts.items())),
        }
    files["manifest.json"] = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode()
    return files


def with_second_labels(manifest: dict, directory: Path) -> dict:
    """Add the second labeller's pins to ``manifest`` (the files are read from ``directory``).

    ``label_comparison.json`` must already be rebuilt from the current ``dev.jsonl`` and
    ``heldout.jsonl``. The status stays ``ready-to-freeze``: the PM's freeze step sets ``frozen``.
    """

    second = (directory / SECOND_FILE).read_bytes()
    report = (directory / OUTPUT_FILE).read_bytes()
    document = json.loads(report)
    manifest["status"] = "ready-to-freeze"
    manifest["label_authors"] = (
        "first: planner agent (Claude family), no native review; "
        "second: Gemini via agy (decision 578), blind to the first labels"
    )
    manifest["files"][SECOND_FILE] = {
        "sha256": hashlib.sha256(second).hexdigest(),
        "rows": len(second.decode("utf-8-sig").splitlines()),
    }
    manifest["files"][OUTPUT_FILE] = {
        "sha256": hashlib.sha256(report).hexdigest(),
        "agreed_rows": document["agreed_rows"],
        "dropped_rows": document["dropped_rows"],
    }
    manifest["second_labels"] = SECOND_LABELS_PROVENANCE
    return manifest


def main() -> None:
    files = build()
    for name, data in files.items():
        if name != "manifest.json":
            (HERE / name).write_bytes(data)
            print(name, len(data))
    report = compare()
    (HERE / OUTPUT_FILE).write_bytes(report)
    print(OUTPUT_FILE, len(report))
    manifest = with_second_labels(json.loads(files["manifest.json"]), HERE)
    data = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    (HERE / "manifest.json").write_bytes(data)
    print("manifest.json", len(data))


if __name__ == "__main__":
    main()
