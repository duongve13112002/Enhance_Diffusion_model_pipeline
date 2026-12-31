# LMF-1 labelling guide (for the independent second labeller)

Purpose: re-label the rows of `heldout.jsonl` (all rows with `in_list_scope: false`, plus a 30% sample of the rest) and, if asked, `dev.jsonl`, WITHOUT looking at the existing `items` labels. Task owner: T-LANG-MODEL-FIRST (decisions 576, 577). Rows were first labelled by a Claude agent; you are the other family. Do not use a tool that calls a paid model pool.

## What you receive and return

Input: for each row `id`, `langs`, `prompt` only. Return one JSON object per row, one line each, with `id` and `items`; each item has `role`, `text` (a substring of the prompt, copied exactly, unique in the prompt), and the fields below. Offsets are computed by `build_lmf1.py`, you give none. If a prompt is unreadable or ungrammatical, return `"skip": "<reason>"` instead of items; skipped rows are dropped from scoring and listed.

## Roles and fields

| role | meaning | fields |
|---|---|---|
| `wanted` | a thing the user wants shown | `plain_noun_phrase` (true when the span is a bare noun phrase naming an entity, false when it points at something else, e.g. "like in picture 2") |
| `negated` | a thing the user does NOT want (without, no, not, except, -free, -less, "instead of", "excluding") | `cue`: the exact negator word or suffix inside `text` |
| `removal` | an imperative that deletes something that is already in the image ("remove the cup", "delete", "take away") | `cue`: the verb |
| `count` | a span that states how many | `count.basis` (`total`, `added` = "N more", `removed`, `at_least`, `at_most`, `range`), `count.value` (the numeral as written; for `range` the low end, plus `count.value_high`), `count.unit` (`single` = one object each; `pair`, `dozen`, `set`, `group` = the numeral counts such units; `other`), `count.quote` (the numeral token or the unit word when no numeral exists, e.g. "dozen") |
| `image` | a span that names a supplied INPUT image by its number or ordinal ("image 2", "the second picture") | `image.index` (1-based integer), `image.quote` (the number or ordinal token) |

Rules:

1. Polarity is per item, not per sentence. "Add a dog without a hat" has `wanted` "a dog" and `negated` "without a hat".
2. Exceptions are negative: "all red except the blue one" has `negated` "except the blue one".
3. A double negation ("not without a hat") is labelled by its meaning: `wanted` hat. Add `"note": "double_negation"`. If you cannot tell, skip.
4. A quoted sign or a name that only contains a negator-looking string ("Nobel", "no smoking" printed on a banner) is `wanted`, not `negated`. Add `"lookalike": true`.
5. `value` is the numeral as written, never multiplied by the unit size ("two pairs" is value 2, unit `pair`; "a dozen" is value 1, unit `dozen`).
6. A word numeral is a numeral: "three" is value 3, quote "three". Numerals in any script count.
7. `image.index` counts input images only; a word like "image" used for the generated result is not an `image` item.
8. A mixed-language prompt is labelled by meaning, in whatever language each part is written.
9. Messy input (no diacritics, romanised script, typos) is labelled as if it were spelled correctly.

## What the comparison does

The two label sets are matched per row on item `role`, `text` and `polarity`/`cue`, then on `count` and `image` fields. Any row where the labellers disagree on a polarity, a count value or unit, or an image index is dropped from scoring and listed in the freeze report with both readings. Agreement per language is reported. Uncovered-language wording (tr pl sv cs ar hi th) is also checked: say in a `"wording"` field when a prompt reads unnaturally or has an error, so the row can be fixed before the freeze (the fix happens in `hand_rows.py` and the files are rebuilt, then re-labelled).

## Not in scope

`construction.jsonl` is machine-built from slot kits (`kits.py`); its labels follow from the slot. Deterministic fixture tests and the historical offline baseline utility consume it. Do not label it in the independent-reader task.

## Freeze

The freeze is a separate step by the PM: after the second labelling the manifest gets `status: frozen`, the sha256 of each file is recorded in the planner profile overlay, and `tests/unit/test_lmf1_set.py` pins them. Nothing in `heldout.jsonl` may change after V23 is written.

Decision 637 explicitly amends that freeze: dev and heldout count labels gain `count.noun_quote`,
independently agreed by Gemini. The quote identifies what is counted and must occur exactly once
in the shared prompt after Unicode NFC normalization. Both readers must supply matching quotes;
the comparator never derives one. Primary count excerpts must contain the quote; the second
reader retains its original segmentation. Four primary excerpts widen, while count values,
ranges, units, numeral quotes and verdict labels remain unchanged. The manifest records the
amendment and previous freeze; lmf1/lmf2/lmf3 profile pins bind the revised bytes. Existing live
qualification stamps remain historical evidence and are not re-stamped by this amendment.

Construction remains byte-identical and has no noun-field migration in this task (PM decision
pending user review). The regenerated historical baseline reflects the four widened excerpts
and removes four duplicate construction results in its previous artifact; all480 unique
construction results remain identical. Its output and profile pin therefore change, although
the construction input does not. See [application report](../../../tasks/archive/closed-20261231/R3_LABELS_637_TASK.md).
