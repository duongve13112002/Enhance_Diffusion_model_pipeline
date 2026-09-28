# N045: WP13 Gemini V09 planner replay (model limit versus workflow limit)

**Status:** A CPU replay of stored cloud-live replies, done on 2026-09-28. No new provider call was made; the call cost was zero. This note answers the user's decision-95 question: is the WP13 granularity failure a limit of the model or of the workflow? It uses the five-case tuning fixture only. It does not inspect held-out content.

## What was run

- **Input.** The WP9 Gemini arm had already sent the planner stage once per tuning case: `runs/wp9-gemini-diagnostic/full-prompt-only/diagnostic-evidence/b42e8ca1c0f2/<case>/gemini_diagnostic/planner.json`.
  - Model: `gemini-3.1-flash-lite`, thinking level `minimal`, prompt-only JSON mode.
  - No source image; one normal call; no repair.
- **Prompt identity.** The stored prompt SHA-256 equals the current `render_requirement_planner_prompt` digest on all five cases: `REQUIREMENT_LEDGER_V09`, no image, limit 4. The prompt text is therefore identical to the V09 prompt that Qwen received in WP13 Phase B.
- **Replay.** `.tmp/wp13-gemini/replay_wp9.py` passes each stored parsed reply through the current `ledger_from_planner_payload`, with limit 4, A01 threshold 1 and fraction 0.34, and records the ledger with the WP13 runner's `_record`.
- **Scoring.** `scripts/wp13_planner_score.py` scored the rows against `tests/fixtures/planner_tuning_wp13.json`.
- **Outputs.** Both outputs are under `runs/wp13-gemini-replay/`, which is git-ignored. The replay script is also git-ignored.

  | File | SHA-256 |
  |---|---|
  | `planner-run-wp13-v1.json` | `8c9f88a4bac13e9a3ad941985bd5235790e428fd206223fef4ea312b6d5d3e6b` |
  | `score.json` | `28ef485c68aa3d927a6ceef210a7031522a8a56032ba77c7bd6fd781d197da98` |
  | `.tmp/wp13-gemini/replay_wp9.py` | `56f4c72911657feabe6aa7fe048110216907784259c85c7e094a7e2fcc818f95` |

## Result

| Arm | Effective complete | Strict complete | Gold items matched | Invented |
|---|---|---|---|---|
| Qwen3.5-2B V09 (WP13 Phase B, with repair) | 0/5 | 0/5 | 4/31 | 10 |
| Gemini 3.1 Flash-Lite V09 replay (normal only) | 1/5 (`tags-mug`) | 1/5 | 15/31 | 11 |

Qwen collapses whole phrases or clauses into single items. Examples:
- `zh-mug` becomes one entity spanning the whole sentence;
- in `tags-mug`, `white ceramic mug` becomes one entity and `red handle` one attribute.

Gemini splits comma-separated tags exactly as the gold does. It also splits most Chinese attributes (`蓝色`, `陶瓷`, `杯子`). Its remaining misses follow a consistent pattern:
- **Head noun and modifier compounds kept as one entity:** `cốc sứ`, `bàn gỗ`, `木桌`, `white house`, `mountain lake`, `woman in a raincoat`.
- **Relation spans that include the subject:** `杯子放在木桌上` against the gold `放在木桌上`, and `white house by a mountain lake` against `by a mountain lake`.
- **One duplicated `umbrella` entity.**

The workflow marked all five Gemini ledgers `complete`, including the four that miss gold items. The A01 `coverage_verdict` flagged two of them (`vi-mug` and `zh-mug`) as `needs_review`.

## Interpretation

- **Mostly a model limit for Qwen.** With the identical prompt, a stronger model decomposes far better: 15/31 gold items against 4/31, and one fully correct case against none. Qwen's failures, such as a whole clause as one entity, are not reproduced by Gemini.
- **A residual workflow and contract limit, even with the stronger model.**
  1. The V09 instructions do not say whether a compound noun phrase such as `bàn gỗ` or `white house` is one entity or an entity plus an attribute. The in-prompt illustration even uses the modifier-inclusive attribute excerpt `red car`.
  2. The gold accepts one relation span per case, and a reasonable alternative span fails.
  3. The ledger's `complete` status checks binding and mechanical coverage only, so compound entities pass unnoticed.
  4. As recorded in N044, the wire has no `depends_on`, so a standalone attribute cannot carry an explicit binding.
- **Caveats.**
  - The replay has no source image and no repair; Qwen's run had both.
  - Gemini ran with thinking `minimal`.
  - Five cases are a small sample.
  - A live Gemini arm, allowed by decision 95 with at most 10 calls, would add the image and repair loop. It is not needed to answer the model-versus-workflow question for these prompts, and it has not been run: the user accepted skipping it in decision 97.

## Decision impact

No runtime or prompt change follows from this note by itself. It supports the conclusion that V09 stays for Qwen, and that the remaining gap requires either a stronger planner model or a contract change: explicit compound-noun rules, alternative relation spans in gold, and a wire `depends_on` field. Changing Qwen's prompt alone does not close it. Any such change needs a user decision.
