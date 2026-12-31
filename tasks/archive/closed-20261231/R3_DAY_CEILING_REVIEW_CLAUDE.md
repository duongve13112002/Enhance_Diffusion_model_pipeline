> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DAY-CEILING attempts 1+2 review (Claude)

- **Reviewer:** `opus-day-ceiling-rev` (`opus-qa-high`), Claude Opus 5.5, effort high. Single pass (decision 112) over `git diff a93fc227 HEAD` (73582941, fa11ddce).
- **Verdict: RETURN.** One P2 (F1). The fix is small; F2 to F6 are P3 and do not block.

## Findings

| ID | Sev | Location | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `gemini_call_ledger.py:38,325-329`; `config.py:1720` (`max_calls_per_run`), `:4077` (planner), `:4080-4082` (reference evidence), `:4162` (`max_paid_calls`) | `editor.gemini.max_calls_per_run: 1001`, or `GeminiCallLedger(image_edit_limit=1001, ...)` | Refused ("between one and 1000"). Expected: accepted, as the Claude counterparts accept any value >= 1. `GEMINI_CALL_LIMIT_SANITY_BOUND = 1_000` is labelled protocol-bound, but nothing in the protocol needs it. The ledger counts with `COUNT(*)` and compares in Python (`:776`). The report-parser bounds (`gemini_smoke.py:109,157-159,205-216`, `gemini_reference_smoke.py:546,604,709-710`) import this same constant, so the "parser limit" just repeats the config clamp. | Breaks decision 315 (no `le=SOME_CEILING` on a call cap) and misclassifies a literal (section 5). Gemini role counts are lifetime per ledger file, so a deployment can never authorize more than 1,000 image-edit, planner, reference-evidence or diagnostic calls without a source edit or a ledger reset. | Remove the upper bound from the four config fields, from `_validate_limit` and from the report fields. If a bound is still wanted, use a real protocol limit (the SQLite signed 64-bit range). The PM decides whether generator `max_calls_total` (R-223), which shares the constant, moves too. Replace `test_role_limits_refuse_invalid_values[...1001]` with an override test above 1,000. | reproduced (the implementer's passing test `test_gemini_call_ledger.py::test_role_limits_refuse_invalid_values` asserts refusal at 1001); code inspection |
| F2 | P3 | `tasks/REQUIREMENTS.md:334` (R-254); `configs/README.md` ("Still fixed by design") | n/a | R-254 states that "the one-logical-call cloud budget stay[s] fixed" as an accepted requirement. Decision 314(1) lists "cloud-budget Literal counts" among the values that become profile values. The deviation still awaits the PM's ruling (handoff open point 2). The sources column also omits 314. | A PM or implementer proposal is recorded as a user requirement (section 13). | Mark that clause "PM decision pending user review" until it is ruled, and add 314 to the sources column. | reasoned |
| F3 | P3 | `docs/note/N067-feature-configuration-matrix.md:47,99,208`; `docs/note/N069-claude-api-provider.md:141` | grep | Still states the removed ceilings: planner `(1-12)`, `max_calls_per_run (1-5)`, `max_paid_calls (1-25)`, `max_successful_calls 1..60 (safety-bound ceiling)`. | These docs contradict the code (section 13, lean delivery). | Update the four rows at acceptance. | reproduced (grep) |
| F4 | P3 | Handoff, open point 1 | Read-only scan of the 145 ignored `configs/**/*.local.yaml` in the main checkout | The list omits the attempt-1 key `claude.escalation.budget.max_calls_per_key_per_day`. Every one of the 12 local profiles with a Claude escalation block lacks it, so they fail to load. That is fail-closed and does not over-spend. Exact list below. | The PM's local-profile update would be incomplete. | Use the list below. | reproduced (scan) |
| F5 | P3 | `gemini_smoke.py:172` | Mutant C: delete `or self.image_edit_budget_used_after > self.image_edit_budget_max` | Survived (`test_gemini_smoke.py`: 24 passed). The old field bound `le=5` was the only check before; the new cross-field check has no test. | A diagnostic report claiming usage above its own budget would validate if the line regressed. | Add one refusal test (`used_before=4, used_after=5, budget_max=4`). | reproduced |
| F6 | P3 | `claude_settings.py:128-131`; `config.py` `max_seed_draws` comment | n/a | (a) The window bound `le=2**62` is justified as "the signed 64-bit SQLite integer the cutoff is bound as". The cutoff is actually the float `now - window` (`_now() -> float`, `claude_call_ledger.py:208`) compared with a `REAL` column (`:77`). (b) `max_seed_draws <= MAX_CANDIDATES_PER_JOB`: draws are not candidate indices. This is a loop bound (safety-bound), not a parser limit. (c) With a configurable window, `max_calls_per_key_per_day` and `max_calls_per_day` count per window, not per day. | Classification and comment accuracy only. Both bounds are harmless. | Correct the two comments and classes. Add one line to `configs/README.md` saying the "per day" caps count per `escalation_window_seconds`. | reasoned |

Ignored local keys for the PM (main checkout `configs/`):

- `claude.ledger.escalation_window_seconds: 86400` **and** `claude.escalation.budget.max_calls_per_key_per_day: 25` (the same 12 files): `claude-vlm.local.yaml`, `evaluation/r3-e2e-knowledge-profile.local.yaml`, `evaluation/r3-gen-8gb-e2e-correction.local.yaml`, `evaluation/r3-gen-8gb-e2e-gemini.g3.local.yaml`, `evaluation/r3-gen-8gb-e2e-gemini.local.yaml`, `evaluation/r3-gen-8gb-e2e-reference.local.yaml`, `evaluation/r3-gen-8gb-e2e.local.yaml`, `evaluation/r3-gen-8gb.local.yaml`, `evaluation/zz-2bdec-v{1-think,2-cap768,3-reppen,4-temp}.local.yaml`.
- `requirement_planner.gemini_reference_evidence_logical_call_limit: 6`: 134 files, meaning every local profile with a `requirement_planner` block (`d2-*`, `r1-*`, `r2-*`, `r3-*`, `wp8*`, `wp9*`, `wp10*`, `wp13*`, `zz-2bdec-*`). Regenerate the exact list with a YAML scan at edit time.
- `editor.gemini.max_calls_per_run`: none missing. `generation_pipeline.count_reseed.max_seed_draws`: no local profile has `count_reseed`.

## Item 2: deviation and residual clamps

| Literal | Consumer evidence | Class | Judgement |
|---|---|---|---|
| `max_planner_logical_calls: Literal[1]` (`config.py:5805`) | No consumer beyond the validators (`correction_runtime.py:190`). The planner runs "Qwen first, at most one Qwen retry, then one eligible fallback" (`requirement_planner.py:1,376`). | protocol-bound (implementation shape) | Truthful: a value above 1 would need new behaviour, and spend grows through the candidate and round counts and the ledger limits. Not a disguised cost choice. Because 314(1) names these counts, the PM or user must ratify it (F2). |
| `max_editor_logical_calls: Literal[1]` | Only `context.max_logical_calls != 1` refusals (`gemini_correction_route.py:270`, `openai_images_correction_route.py:465`, `candidate_coordinator.py:376`). Each route makes one request per candidate. | protocol-bound (implementation shape) | Same as the planner count. |
| `max_safe_transport_attempts le=3` (`config.py:5807`, repeated `candidate_coordinator.py:378-380`) | Gemini route requires `== 1`; OpenAI route requires `>= 1`. | **defect under 315** (a retry count is a listed user choice) | Residual outside G2: open a separate task. |
| `window_jobs 2..100`, `cooldown_jobs <= 100` (`claude_settings.py:167-169`) | The comment says "bounded parser limits", but no parser needs 100. | **defect under 315** for the upper bounds; the lower bound 2 is semantic (a rate needs two jobs) | Residual: separate task. |
| `repair_attempts le=1` (`claude_settings.py:84,175`) | Consumers use it as a boolean (`claude_requirement_provider.py:64,142`, `claude_escalation.py:91`). | protocol-bound (implementation supports one repair) | Acceptable; a comment or a boolean type would make it explicit. |
| Probe pins `limit_for(PLANNER) != 9` / `!= 11` (`gemini_planner_protocol_probe.py:104`, `gemini_multimodal_protocol_probe.py:203-205`) | One-off approved probes | artifact-bound | Out of G2, unchanged. |

## Coverage

| Dimension | Result |
|---|---|
| Claude day/job/success/error enforcement | Clean. `>=` checks inside `BEGIN IMMEDIATE` (`claude_call_ledger.py:404-410,332-334`) are unchanged. Every limit is `StrictInt ge=1`, required, cross-checked job <= share <= per-key ceiling. Values are compared only in Python, so a large value has no SQLite overflow. |
| Rolling window | Clean. Both window sites read the configured value. A missing field, 0 or a bool is refused (the implementer's tests). |
| `_budget_hash` / ledger reopen | Clean. The new field is excluded, so the dumped JSON is byte-identical to the old one. The escalation budget was never hashed, so a changed escalation cap or window applies live. That matches its pre-change status, the USD guard stays the spend cap, and changes to the lifetime role limits still refuse an old ledger. |
| Gemini ledger | Clean except F1. A `None` role limit is refused. Dropping the `<= 12` inactive-planner history check is needed for limits above 12 and does not spend: the reserve check at `:776` still applies. Mutant A shows the role restriction is covered. |
| Reference evidence / CLI | Clean. The configured ceiling is checked before any effect (mutant B killed). `--allow-cloud` is still checked before config load. |
| Count reseed, WP8, VLM diagnostic | Clean (F6 notes only). |
| Profiles and pins | Clean. Every tracked YAML with the parent block declares the new fields at today's values. No tracked hash pin changed. 430 profile-loading tests passed (see checks). |
| Config audit and literal classification | F1, F6 and the residual table above. Otherwise complete. |
| Tests (override and refusal per field) | Clean except F5. |
| Docs, R-254 | F2, F3. `configs/README.md`, `scripts/README.md` and `docs/generation-pipeline.md` are current. |
| Security / secrets | Clean. No secret paths touched; `.secrets/` not opened. |
| Lifecycle / cleanup | Not applicable. No processes. |

## Checks run (all through `test_slot.py`, `.venv`, `PYTHONNOUSERSITE=1`, import origin asserted)

- Profile-loading and probe tests the implementer did not run: `test_automatic_config`, `test_auto_reference_config`, `test_editor_route_profiles`, `test_edit_batching_config`, `test_fix282_policy`, `test_count_qualification`, `test_gemini_planner_protocol_probe`, `test_gemini_multimodal_protocol_probe` (`-n 2`): 430 passed.
- Hypothesis `--hypothesis-profile=explore`: `test_a_planned_round_is_inside_the_range_and_disjoint` and `test_accounting_property`: 2 passed. The latter pins its own `max_examples=30`, so the explore profile only partly applies.
- Mutants, run on a scratch copy:
  - A: inactive-history exemption for every role. Killed by `test_gemini_reference_smoke.py::test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance`; the baseline passes.
  - B: drop the reference `max_calls` ceiling check. Killed.
  - C: see F5. Survived.
- AST scan: all 144 `GeminiCallLedger(` calls pass both required keywords, except the two intended `TypeError` tests.
- `not_run`: full suite and Linux (CI is canonical), ruff and mypy (the author ran them; no suspicion), live calls.

## Process residual

The implementer ran about 13 pytest commands outside `test_slot.py` (decision 197). This is recorded as a process residual only.
