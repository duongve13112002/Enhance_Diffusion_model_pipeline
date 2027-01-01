# N084: R3-FIX-282 editing rounds, editor fallback and multi-kind automatic ADD

ID N084 (renumbered from N083, which another note holds); owner `opus-fix282-edit2` (R3-FIX-282-A); created 2026-10-12; status: implemented and CPU-tested (R3-FIX-282-A attempt 2, awaiting review); supersedes nothing.

## Question and purpose

Decisions 278-283 change the editing pipeline: same-editor edit rounds (deployment maximum, stated per correction profile), a separate editor fallback list, multi-kind automatic ADD, delta/total/ordinal/unquantified counts read by the VLM from the original multilingual prompt, and the D4-D8 audit fixes. Which evidence decides the language coverage, the numeral cross-check, the placement call bounds and the reuse of existing pass machinery? Used by `config.py`, `add_counts.py`, `observation_audit.py`, `audit_service.py`, `automatic_placement.py`, `reference_pass_execution.py`, `edit_rounds.py` and [tasks/archive/closed-20261231/R3_FIX282_EDIT_TASK.md](../../tasks/archive/closed-20261231/R3_FIX282_EDIT_TASK.md).

## Sources and evidence

| Source | Version | Evidence type | Relevant fact |
|---|---|---|---|
| Hugging Face card `Qwen/Qwen3.5-2B` | fetched by the PM 2026-10-12 | documentation (summary) | "Expanded support to 201 languages and dialects"; MMMLU 63.1 (56.9 non-thinking), MMLU-ProX 52.3, NOVA-63 46.4, INCLUDE 55.4, Global PIQA 69.3, PolyMATH 26.1, WMT24++ 45.8, MAXIFE 60.6; native context 262,144 tokens |
| Hugging Face card `Qwen/Qwen3.5-27B` | fetched by the PM 2026-10-12 | documentation (summary) | Same 201-language claim; MMMLU 85.9, MMLU-ProX 82.2, NOVA-63 58.1, INCLUDE 81.6, Global PIQA 87.5, PolyMATH 71.2, WMT24++ 77.6, MAXIFE 88.0; native 262,144 tokens, extensible to 1,010,000 |
| `models/qwen35-2b/` GGUF header | local artifact (base repo `Qwen/Qwen3.5-2B`, Apache-2.0) | raw inspection | No card or language list in the artifact |
| [N029](README.md) | local experiments | experiment | 2B weak outside English/Chinese |
| CPython `unicodedata` | 3.12 stdlib | documentation and source | `decimal()` is defined exactly for Nd characters (every decimal-digit script, fullwidth included); `numeric()` covers CJK, Roman and fractions non-positionally |
| Installed packages | project `.venv` | inspection | No number-word library (`icu`, `num2words`, `babel` absent), so word numerals cannot be read deterministically |
| `sam3_contracts.py:179` | base `88ce3fad` | source inspection | SAM plural candidates are bounded at 128 by the wire; profiles set 8 |
| `reference_pass_execution.py`, `reference_multipass.py` | base `88ce3fad` | source inspection | Route-owned passes already carry an edit scope, the previous source, cumulative support masks and a whole verification |

## Findings

- The cards claim 201 languages for both sizes, but the 2B scores far below the 27B on every multilingual benchmark (for example MMMLU 63.1 vs 85.9, PolyMATH 26.1 vs 71.2) and N029 measured it weak outside English/Chinese. Coverage is a vendor claim, not per-language count-reading evidence, so dev `automatic_add.count_reading: vlm_reading` stays provisional (D8). The served context is the runtime profile's, not the card's native window.
- The VLM reading is never the sole count authority. A cited span must be anchored on whole prompt tokens; DELTA and TOTAL need at least one numeral token in the span, all equal to the value; a digit-free span supports only UNQUANTIFIED (VLM-chosen, recorded) or ORDINAL (adds at most 1). A reading is refused when a prompt numeral lies outside every numeral-bearing span of the plan. Counts above 999 (`COUNT_VALUE_MAX`, parser bound) refuse by name.
- One reply holds at most 64 boxes (frozen reply bound). A count-reading kind above it is placed by chunk calls of exactly 64 (the last one the rest); each chunk repeats the same reading and visible count, carries every earlier box as reserved, and the merged boxes are validated together. The call count is bounded by 64 plan kinds x ceil(999 / 64) chunks.
- Kinds are not capped by a setting: the count-reading planner batches kinds into one call while their context fits `max_placement_context_bytes`, splitting into further calls otherwise. Before each call after the first, a call (plus its repairs) that would not fit the remaining `planning_timeout_seconds` is refused as `placement_deadline_exceeded`.
- The SAM plural bound of 128 is a protocol bound; 8 in the profiles was a product cap (D5).
- Same-editor rounds reuse the pass machinery: a round re-edits a pass whose only failed mandatory requirements belong to its own edits, with the same editor and from the failed candidate, up to the effective round maximum.

## Decision impact and tradeoffs

- `execution.max_edit_rounds` counts same-editor rounds, not routes, and every correction profile must state it; the candidate window must cover every round. `candidate_policy.fallback_service_ids` is the editor fallback list (dev empty, FLUX.2 only).
- Decision 283a's H200 chain (FLUX.2, Qwen-Image-2.1, SDXL) is blocked, not dropped: the H200 profile runs automatic review, which refuses evaluation-only routes, and the chain needs a job budget covering three candidate stages. The fallback stays empty until both routes qualify live on H200.
- An automatic placement job runs its bound route only; the store refuses re-dispatch, so placement never falls back. A configured chain beyond that route is recorded as `fallback_not_applicable_to_placement` (timeline and disposition), never skipped silently.
- Rounds apply to single-pass and both multipass modes; every retry-shaped result left without a round names why (`edit_rounds_exhausted`, `edit_round_scope_unsupported`, `edit_rounds_not_applicable_resized`, cancel/deadline codes).
- Residual (RR4, open, not deterministically fail-closed): the numeral cross-check is plan-wide, so a numeral-bearing span may cite a numeral that belongs to another noun's clause in the same prompt. Two kinds citing the same span are refused (`TARGET_AMBIGUOUS`, overlapping spans), so "add 2 cups and 3 plates" read as 3 cups is refused. Two forms pass the deterministic checks: a swapped reading (cups cite "3 plates", plates cite "2 cups") and one kind citing a context numeral ("add 3 mugs next to the 5 plates" read as 5). The final count binds to the read value, so only the VLM visual check of the plan requirements stands behind them. Binding a numeral to its own noun needs per-language syntax the project cannot verify; a possible language-neutral follow-up (not verified) requires each reading's span to lie inside its own kind's ledger source span (R3-FIX-282-A rereview 3, R3-1).
- Residual (RR5): chunk replies are checked for the same reading, visible count, host and negation conflict as the first reply; their scene and existing boxes jitter between VLM calls, so the merged validation keeps the first call's.
- Residual: pixels edited in an earlier round lie inside the cumulative support of later rounds and may drift; each round verifies every requirement and the whole verification checks the final image against the original source.
- D6 bounds keep and must-not-appear context by UTF-8 bytes (4096 provisional); there is no load-time token cross-check because the bytes-per-token ratio of the served VLM is unknown, so an over-context request fails closed at the VLM.
- Rejected: a fixed bound of about 10 for unquantified counts (contradicts decision 282f); word-numeral parsing without a library (cannot be proven per language).
- Decisions are recorded in `implementation-notes.md` at acceptance.

## Validation still required

CPU unit, property and configuration tests are in the task file. Live VLM count reading per language, FLUX.2 round quality on the 8 GB GPU and H200 fallback behaviour are `not_run`.
