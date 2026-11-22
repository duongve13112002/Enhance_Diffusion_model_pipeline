# R3 CI fix 2026-11-22: four red guard tests of batch CI run 44965956438

Branch r3-ci-fix-1122 (= r3-batch-20261011 75fdd4f1). R-IDs: R-261. Decisions 648, 651, 652, 457.

## Step 0

- Unknowns: (1) is any of the five `le=` caps backed by a model, wire or storage source? Answered by reading code: no for the two `MAX_EMBEDDING_IMAGE_*`. No question needs the user.
- Plan: classify the three cosine caps (row each); drop the two image ceilings (defect, decision 457); hoist two lazy test-module imports; add `encoding="utf-8"` to 18 bare calls. Finish line: the four guard tests green, one run of each tree scanner, focused tests green, ruff and mypy once, two mutants killed.

## Root cause per failure

| # | Offending lines | Introduced by | Why not caught then |
|---|---|---|---|
| 1a | `KnowledgeImageChannelSettings.min_cosine`, `AutoCandidateScores.image_cosine`, `ImageChannelThresholds.min_cosine` (`le=1.0`) | `ff79a6fb` 2026-11-04 (T-VL-EMBED) | Cap ratchet scans the whole `src/`; targeted test sets did not include it. Cosine range is a mathematical bound: rows added (protocol-bound). |
| 1b | `MAX_EMBEDDING_IMAGE_BYTES` (256 MiB), `_PIXELS` (64 Mpx) as `le=` on `max_image_bytes`/`max_image_pixels` | constants `339e4a75` 2026-10-07 (R3-E2), used as `le=` by `ff79a6fb` | Same. The comment called them "bounded parser limits", but nothing in `src/` parses with them: they only clamp a deployment value. The real limits (embedding `max_request_bytes`, knowledge `import_limits`) are profile values already cross-checked in `config.py::_validate_embedding_image_limits`. Defect (decision 457): ceilings removed. |
| 2 | `tests/unit/test_vlm_gaps_1a_enhancement.py:661,737` function-level imports of `test_prompt_enhancement_modes` and `test_generation_enhancement` | `c40c8bd6` 2026-11-05 (T-VLM-GAPS-1A) | Guard exists since `b8806595` 2026-10-30; it scans every test file, targeted runs skipped it. No import cycle (neither module imports the edited one). |
| 3 | 18 bare `read_text()`/`write_text()` in four `tools/agent-workflow/tests/` files | `5698efb2` 2026-10-29 (brief_lint), `fe3a7565` 2026-11-08 (codex_hooks), `2bcc821b` 2026-11-08 (v8), `6e74b8bf` 2026-11-21 (c7) | Guard (`08e8f077` 2026-10-11) scans `tools/` from the start; only the full run sees it. |

The PM hypothesis (targeted-only local runs, full CI the only tree scan) fits all four; I did not re-read older CI logs to confirm whether earlier runs were already red.

## Configuration impact

Removes two source ceilings on user values. `knowledge.image_channel.max_image_bytes`/`max_image_pixels` stay required profile keys (every field required, absent key refused); the embedding `max_image_bytes`/`max_image_pixels` likewise. No profile changes needed: committed values are far below the old ceilings (checked by the profile sweeps, green).

## Configuration audit

| Item | Config key | Override test | Refusal test |
|---|---|---|---|
| Image channel byte bound | `knowledge.image_channel.max_image_bytes` | `test_a_non_default_value_is_stored`, `test_the_image_bounds_have_no_source_ceiling` (2**40 accepted) | `test_a_missing_key_is_refused`, INVALID rows (0, True) |
| Image channel pixel bound | `knowledge.image_channel.max_image_pixels` | same | INVALID rows (0, -1) |
| Embedding image bounds | `embedding.engine.max_image_bytes`/`_pixels` | existing config tests | `test_gemma_profile_rejects_invalid_family_values` rows `max_image_bytes: 0`, `max_image_pixels: 0` |

## Literal classes (changed path)

`le=1.0` x3 cosine: protocol-bound (mathematical range). `ge=1` / `< 1` bounds: protocol-bound (positive count). Removed `MAX_EMBEDDING_IMAGE_BYTES`/`_PIXELS`: were defect, deleted. Inventory: 303 -> 306 rows, protocol-bound 239 -> 242; markdown table regenerated with `render_markdown`.

## Checks

- Guards: `test_le_cap_ratchet`, `test_no_lazy_given_test_imports`, `test_text_encoding_guard` plus `test_image_channel_config`, `test_embedding_gemma2_config`, `test_vlm_gaps_1a_enhancement`, `test_config_key_effect`, `test_tracked_config_sweep`: 352 passed (2 workers, one command). `tools/agent-workflow/tests` test_brief_lint, test_c7_contract, test_owned_process_tree_v8: 123 passed. Bare-call scan over the whole tree: empty.
- Ruff check clean on changed files; mypy on the two `src` modules: no issues. `ruff format --check`: changed files clean except `test_codex_hooks.py` lines 451 and 903, an over-long line that was already unformatted (not reformatted to keep the diff small).
- Mutants (scratch copy): `max_image_bytes < 1` -> `< 0` killed; `max_image_pixels < 1` -> `< 0` killed.
- `not_run`: `test_codex_hooks.py` (one-argument change, heavy file; the push CI runs it), full suite (decision 651).
- Observed, not mine: the worktree shows `.secrets/README.md` as deleted (cause unknown; I never opened or touched `.secrets/`); the PM should not commit that deletion.
- Scratch `.tmp/cifix/` removed.
