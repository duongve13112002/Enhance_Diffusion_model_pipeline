# N043: WP13 planner excerpt-unit diagnosis

**Status:** CPU/static diagnosis, 2026-09-27. The WP9 records were read from the main checkout's ignored `runs/wp9-gemini-diagnostic/full-schema-fixed/` directory. No new model call was made. The PM will add the research-note index row.

The held-out fixture was frozen first at `tests/fixtures/planner_heldout_wp13.json`, SHA-256 `c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799`. This diagnosis used only the earlier WP9 tuning cases.

## Recorded Qwen replies and local validation

| Case and arm | Excerpts in `diagnostic-evidence/e56786a6d5cf/<case>/<arm>/planner.json` | Application result in `wp9-manifest.json` | Why |
|---|---|---|---|
| vi-mug, thinking off | One `entity` excerpt: `Một chiếc cốc sứ màu xanh dương đặt trên bàn gỗ.` | Incomplete, `segment_not_atomic` | `excerpt_units` counts 11 units against the configured limit of 4. It covers the sentence but supplies no atomic excerpt. |
| vi-mug, thinking on | `Một chiếc cốc sứ` (4), `màu xanh dương` (3), `đặt trên bàn gỗ` (4) | Complete | The shorter excerpts pass the mechanical atomicity gate. This is structural coverage evidence, not a semantic gold score. |
| zh-mug, thinking off | One `entity` excerpt: `一个蓝色的陶瓷杯子` (5) | Incomplete, `segment_not_atomic` | The only excerpt exceeds 4 units. |
| zh-mug, thinking on | One `global` excerpt: `一个蓝色的陶瓷杯子放在木桌上` (7) | Incomplete, `segment_not_atomic` | The catch-all still exceeds 4 units; its kind also collapses distinct obligations, independently of the mechanical issue. |
| json-lake, thinking off | `white house` (2), `mountain lake` (2), `snowy winter day` (3) | Complete | Both JSON value segments have atomic coverage. |
| json-lake, thinking on | Only `house` (1) in segment 0 | Incomplete, `segment_uncovered` | The model gave no requirement for the second JSON value segment. The failure is omission, not an excerpt-unit mismatch. |

The evidence records label all six model replies schema-valid. `ledger_complete` and blocking issue codes come from the manifest's application check, not the records' schema-validation field. The source prompts are in the ignored `configs/evaluation/wp9-diagnostic-cases.yaml` of the main checkout. The selected WP9 manifest reports 3/5 complete for each Qwen thinking arm; thinking changes which finding fails. See [N029](N029-vlm-multilingual-weakness-and-runtime-settings.md) for the broader WP9 protocol.

## A06 assessment

`requirement_planner.py` V09 tells Qwen to use at most `{max_units}` **words**, and its `segment_not_atomic` feedback repeats **words**. `prompt_segments.excerpt_units` instead counts non-wide alphanumeric runs and roughly two East Asian wide characters per unit. `requirement_ledger.py` applies that function to each located excerpt; `configs/dev.yaml` sets `planner.max_atomic_excerpt_units: 4`. This confirms the instruction/validator mismatch in [N042 A06](N042-astra-pipeline-audit-1.md) by code inspection and measured local unit counts.

The mismatch plausibly contributes to the vi/zh catches, but the saved replies cannot prove it is the sole cause. In particular, a complete but semantically incomplete ledger could still pass the mechanical check. The json-lake thinking-on omission has a separate cause in the recorded reply. Phase B must use the frozen gold fixture and compare both structural completion and gold mandatory coverage, while preserving the one-repair bound.
