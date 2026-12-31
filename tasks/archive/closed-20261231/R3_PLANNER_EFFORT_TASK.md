> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-PLANNER-EFFORT: planner output cap 16384, per-role Claude effort/thinking, thinking summaries, A/B (decision 540)

R-IDs: R-261, R-263. Binding: decisions 540 (option A), 539, 315, 365 (no paid call here). Status: **Step 0 only, no code yet.**

## Brief header

- **Goal:** (1) `claude.max_output_tokens` 16384 in every committed profile; (2) effort/thinking per role, thinking summaries in evidence; (3) a tracked, labelled A/B script (20 calls max, not run by me).
- **Done check:** listed under Plan. **Scope:** `claude_settings.py`, `claude_client.py`, `claude_capabilities.py`, committed `claude:` blocks, one new A/B overlay + script under `scripts/`, tests, `configs/README.md`. **Run limit:** no GPU, network, paid call, service, Git write. **Trivial:** no.

## Configuration impact (first)

| Value | Schema (new/changed) | Profile source |
|---|---|---|
| `claude.max_output_tokens` | unchanged global `StrictInt ge=1`, plus capability bound (<= snapshot 128000, `claude_capabilities.py:168`) | 16384 in 5 base profiles (`dev`, `linux-h200`, `claude-vlm.example`, `r3-gen-8gb`, `r3-gen-8gb-correction`) and the overlays that set it (`claude-escalation`, `claude-merged-escalation`, `claude-haiku-primary-arm`; see Q2) |
| Per-role `thinking_mode`, `thinking_budget_tokens`, `thinking_display`, `effort` | new `claude.role_inference`: a closed table, one row per `ClaudeCallRole` (12 roles: planner, audit, verification, prompt_enhancement, count, concept_card, merged_vlm, merged_vlm_primary, verification_primary, concept_select_primary, reference_verify_primary, model_memory_confirm); every row and field required (`ClaudeConfigModel.explicit_profile` already refuses a missing field); replaces the four global keys (no second source, no fallback) | every committed `claude:` block writes all 12 rows with today's values: `adaptive / null / omitted / null` |
| Summary storage | new `claude.thinking_evidence` (`enabled`, `max_bytes_per_call`), required | off + size in all committed profiles; on only in the A/B overlay |
| A/B window | own ledger file, `max_successful_calls: 20`, `role_limits.planner: 20`, own `evidence_directory`, `repair_attempts: 0`, `sdk_max_retries: 0` | A/B overlay (new) |

Unchanged on purpose: Gemini/Qwen/local-VLM `max_output_tokens` (other blocks), call windows, USD credits, prices.

## Step 0

### 1. Unknowns and failure modes

- **U1 Wire shape of summaries (not verified):** SDK 1.12.1 type of a `thinking` block with `display: summarized` (field name, whether `signature` is present) and whether Haiku 5.5 honours `summarized` with `json_schema` output. The snapshot lists "adaptive thinking with structured output runtime combination" as unconfirmed. I read the installed SDK source first; the one live proof is the A/B itself, so the code tolerates an absent or empty summary (records `none`) and never fails a call for it.
- **U2 Role-to-row mapping:** `request.role` is the single key at `prepare()` (`claude_client.py:634`); `usd_call()` (`:622`, also `claude_count_route.py:272`) has no role today, so the reserve must take the same row's `max_output_tokens`. I keep `max_output_tokens` global (not per role) so the reserve is unchanged in shape.
- **U3 Reserve doubling (computed, not measured):** Haiku standard output USD 0.5/Mtok gives 16384 -> about USD 0.0082 per attempt (x1.1 US multiplier, x`1 + sdk_max_retries`), against 0.0041 at 8192. The ledger prices a settled call by actual usage and only in-flight/ambiguous rows by the stored admission bound (`claude_call_ledger.py:891-943`), and old rows keep their stored 8192, so history does not move. Call windows (60, 300, 500, 1000) are call-count keyed, not USD keyed, so no window refuses earlier. The USD guard refuses only if one worst case exceeds today's allowance (`evaluate_usd`); `dev` and `linux-h200` have credit 0.0 (Claude already refused there), the others 100.0 per month. I will not claim more: a test computes, for every committed profile and window size, reserve x concurrent in-flight against the daily allowance on a fresh ledger.
- **U4 Pins:** `claude_*.py`, `config.py` and the profiles are in FLUX `IMPLEMENTATION_FILES` scope and in the digest pins (listed test suites). Expected FLUX changes: `claude_settings.py`, `claude_client.py`, `claude_capabilities.py`, and `config.py` only if the `claude` block wiring needs it (I expect none). I list the actual set in the handoff; the PM requalifies once.
- **U5 Local profiles:** git-ignored `*.local.yaml` (`claude-vlm.local.yaml`, `zz-planner-remeasure.local.yaml`) will be refused at load after the global keys go. I do not edit them; the PM regenerates them (`make_profile.py` needs the table).
- **Failure modes to test:** `max_tokens` stop still never trusted and no summary stored from it; summary text never in logs or console; oversized summary; summary containing the credential value; effort unsupported by the model for one role; `thinking_mode: disabled` with a `display` or budget.

### 2. Questions (ranked)

1. **Per-role table replaces the four global keys.** All 12 call roles required in every committed profile; admitted or not, every row is capability-checked at load. Proposed: yes. Alternative (global baseline plus optional per-role overrides) leaves a hidden default and breaks decision 315's "missing field is refused".
2. **Byte-pinned overlays.** `claude_settings.py:167-173` says the overlays of windows 412/429/439/451 are byte-pinned. I have not found which files. If `claude-haiku-primary-arm.example.yaml` (sets `max_output_tokens: 8192`, overrides the base) is one of them, I cannot edit it without moving a pin and would keep 8192 there and report it. Proposed: I check at step 1 and list the files; if pinned, you decide whether to re-pin (decision needed) or keep 8192 for those windows.
3. **`thinking_display: summarized`** only in the A/B overlay (proposed), `omitted` everywhere else. Reason: summaries are model-written text about the user's prompt (privacy), cost nothing extra in tokens (billing is the full thinking either way, scout report), but add evidence bytes and a parse path on every production call. Alternative: all profiles. Proposed: A/B overlay only.
4. **Where summaries go:** a separate file next to the call evidence, `runs/<evidence_directory>/claude-<commit_token>.thinking.json` (schema `claude-thinking-summary-v1`: `call_id`, `role`, `request_sha256`, `response_sha256` of the answer text, `summary_sha256`, `summary_text` capped at `max_bytes_per_call`, `truncated`, `block_count`, `redacted_blocks`). The existing `claude-call-evidence-v1/v2` record gains only the `summary_sha256` and a count (small, hash-bound), so the existing evidence schema stays content-free. Written through the same `xb` exclusive path and `run_non_abandonable_thread`; never logged; skipped (not an error) when absent. Proposed: yes. Is a separate file acceptable, or must the summary be inside the evidence record?
5. **A/B decision rule (fixed before the run, below).** Is `low` adopted only for the planner role, and is "no drop" read as paired per prompt? Proposed: yes, both.

### 3. A/B plan (`scripts/planner_effort_ab.py`, labelled live, default dry run, `--live` plus `--max-calls 20`)

- **Prompts (10, from the pre-registered plans; languages en/vi/zh/ko; 2 quoted-text):** `gen-vn-02` (vi, 20 words), `e2e-027` (en, `'BAKERY'` quoted), `extra-gen-15` (vi, quoted `"Phở Bò Gia Truyền"`), `gen-neg-03` (vi, negation), `gen-cnt-02` (vi, count), `gen-rel-03` (en, relations), `e2e-022` (en, 31 words), `extra-gen-21` (vi, 24 words, two-person binding), `extra-gen-22` (zh), `extra-gen-24` (ko). Sources: `r3-vast-generation-plan.json`, `r3-e2e-generation-plan.example.json`, `r3-vast-set-extra-generation-plan.json` (I assume the last is pre-registered; please confirm). The case list is pinned by a manifest digest in the script.
- **Arms:** `medium` and `low` for the `planner` row only; `max_output_tokens` 16384, `thinking_mode: adaptive`, `display: summarized`. 20 calls, one per (prompt, arm), order fixed by a seed written in the manifest (alternating arm order per prompt), `repair_attempts 0`, own ledger window capped at 20 by `max_successful_calls` and `role_limits.planner`, plus the script's hard cap. Reuses the remeasure path (`plan_generation_prompt`, `is_trusted_generation_ledger`, `planner_evidence`, `resolve_planner_payload` replay).
- **Metrics per call:** `trusted`, `coverage_verdict`, uncovered-unit count, requirement count, `stop_reason`, `output_tokens`, latency, summary sha and size.
- **Decision rule (fixed now):** adopt `low` for the planner iff (a) trusted count at `low` >= trusted count at `medium` and no prompt trusted at `medium` is untrusted at `low`; (b) `complete` coverage count at `low` >= at `medium`; (c) zero `max_tokens` stops at `low`; (d) median `output_tokens` at `low` < median at `medium`. Any other result: keep `medium`. n = 10 and one sample per cell is a screening, not a qualification, and is reported so; the script prints the rule's verdict, it does not change a profile.

### 4. Plan and finish line

1. Read SDK 1.12.1 `ThinkingBlock` source and the effort docs (research evidence rows; U1).
2. Schema: `role_inference` + `thinking_evidence`, per-role validator (moved from `coherent_profile`), capability check per row; `claude_client.prepare()` and `usd_call(role, ...)` use the row.
3. Evidence: summary extraction in `_response_text` path (separate helper; answer text and `max_tokens` handling unchanged), file write, hash binding.
4. Profiles: 16384 and the 12-row table in 5 base blocks, overlays per Q2, A/B overlay, `configs/README.md`, `scripts/planner_effort_ab.py` with a dry-run test.
5. Tests, mutants (3-10 on changed lines), ruff, ruff format --check, flake8, mypy once; Configuration audit table; task-file handoff.

**Finish line:** every listed suite green with `-p no:randomly`; refusal tests for a missing/invalid row, a missing `thinking_evidence`; non-default override test (planner `low` reaches the request, other roles unchanged); unsupported effort refused for a role; summary file stored, bound to `response_sha256`, size-capped, absent from logs; `max_tokens` still `OUTPUT_TRUNCATED` with no summary file; reserve test at 16384 across all committed profiles; digest pins updated with a decision-540 comment; FLUX file list stated; A/B dry run test passes with no network.

## PM GO (answers 1-6 accepted; see the brief). Findings at step 1

- **Byte-pinned files** (`tests/unit/test_call_limit_null.py:797 PINNED_FILES`, `test_vlm_provider_neutral.py:430 PINNED_OVERLAY_SHA256`): overlays `claude-haiku-primary-arm` (412), `claude-haiku-primary-verifier` (439), `route-a-measurement` (451), `route-a-generation`, `merged-concepts`, plus job manifests. Only `claude-haiku-primary-arm` sets `claude.max_output_tokens` (8192); it is NOT edited, so every stack that includes it keeps 8192 (the 439 stack = merged-concepts + arm + verifier, `test_vlm_provider_neutral.stack_439`). The 439 verifier overlay itself does not set `max_output_tokens`.
- **439 re-pin report:** (a) window identity is `authorizing_decision` + manifest sha + `ArmLimits` limits sha (`claude_call_ledger.py:125-155`, `arm_window_store.py`), none of which contains `max_output_tokens` or `role_inference` (ledger `_budget_hash` hashes `ClaudeLedgerSettings` only), so a re-pin does not move the window identity or recorded receipts; (b) it moves two file pins (`PINNED_FILES`, `PINNED_OVERLAY_SHA256`) and `runtime_config_sha256` of any stack (which moves anyway through the new table); (c) minimal re-pin = change the single line `max_output_tokens: 8192` to `16384` in `configs/overlays/claude-haiku-primary-arm.example.yaml` and update those two pins. Alternative without touching a pinned file: a new unpinned last overlay carrying only `claude.max_output_tokens: 16384`. PM asks the user; nothing done.
- Not edited and unaffected: overlays of 439/451 carry no `max_output_tokens`/thinking key.
- Edited overlays (not pinned): `claude-escalation.example.yaml`, `claude-merged-escalation.example.yaml` -> 16384.
- `ledger._budget_hash` and the settle receipt allowlist (`claude_call_ledger.py:1027`) are unchanged; the summary binding lives in the separate file (request hash + answer hash), so no ledger change.
- **Local profiles that will break** (git-ignored, not edited): `configs/claude-vlm.local.yaml`, `configs/evaluation/zz-planner-remeasure.local.yaml` (and any other `*.local.yaml` with a `claude:` block; PM regenerates with the new keys).

## Steps

1. Schema (`claude_settings.py`): `CLAUDE_CALL_ROLES`, `ClaudeRoleInference`, `ClaudeRoleInferenceTable` (12 rows), `ClaudeThinkingEvidenceSettings`; four global keys removed; coherent_profile checks budget < max_output_tokens per row and `thinking_evidence.enabled` iff a row is `summarized`.
2. Capabilities (`claude_capabilities.py`): every row checked against the snapshot (thinking type, effort level, disabled+xhigh/max), role named in the refusal.
3. Client (`claude_client.py`): request build takes the role's row; `_thinking_summary` + `claude-<token>.thinking.json` written next to the evidence record (schema `claude-thinking-summary-v1`, request/response hashes, cap on stored text only, credential-bearing summary withheld, none on a non-`end_turn` stop). `count_qualification.py` route identity binds the count row (`client.inference`); scripts updated (`concept_route_claude.py`, `negation_vlm_spike.py`, `claude_vlm_smoke.py`).
4. Profiles: 5 base `claude:` blocks rewritten (16384, 12 rows, `thinking_evidence` off/32768) via a scratch script (deviation: a script, not Edit, wrote the tracked YAML); two unpinned overlays 16384.
5. Tests so far: `test_claude_config.py` reworked (146 pass), `test_claude_client.py` effort case, `test_claude_count_route.py` route digest, new `test_claude_role_inference.py` (written, not yet run).

6. A/B: overlay `configs/overlays/planner-effort-ab.example.yaml`, manifest `configs/evaluation/planner-effort-ab-20261030.json` (sha256 `3f906c03b86adb15e80357d047af600f46a9af03553d45b20288cacb75a19b9c`, pinned in the script), `scripts/planner_effort_ab.py` (dry run by default; `--live` needs `--max-calls` 1..20; **not run**), `tests/unit/test_planner_effort_ab.py` (25 pass).
7. `tests/unit/test_claude_output_cap_profiles.py` (8 pass): 16384 in every committed claude block except the pinned 412 arm overlay; reserve x attempts fits credit/31 for every full profile with a credit.
8. Docs: `configs/README.md`, `docs/generation-pipeline.md`, `docs/note/N069`, `N070`.

## Progress (context checkpoint)

- Done: items 1-8 above; broad test groups run (A: 1864 pass, 36 fail -> 29 were pins; B: 10760 pass, 6 fail). Fixed: `test_claude_usd_all_calls` (credit 12 -> 24), `test_haiku_escalation`, `test_token_limit_config`, `test_claude_arm_report` (sweep list + script stamps `vlm_arm`), `test_r3_gen_8gb_profile`, pins in `test_call_limit_null` (9+9, reversal proof checked with scratch `pins_cln.py`: all 18 old pins reproduce), `test_vlm_provider_neutral` (8+8, `_revert_decision_540`), `test_attest_listing_paths` (1).
- Still open when this was written: `test_auto_reference_off_golden` (4 pins, dev + linux-h200: same reversal), `test_config_key_effect` (12 `ClaudeRoleInferenceTable` rows need a `_mapping` row in `tests/support/config_effect_allowlist.py`; `thinking_evidence.max_bytes_per_call` is read only inside `_write_evidence`, so the tracker calls it evidence-only: move the cap read into `_thinking_summary`), re-run those suites, mutants (`.tmp/planner-effort/mutate.py`, M0 baseline first), ruff/format/flake8/mypy once more on touched files, FLUX list: `claude_capabilities.py`, `claude_client.py`, `claude_settings.py`, `count_qualification.py` (`config.py` unchanged), cleanup `.tmp/planner-effort`, final reply (12 lines).
- mypy: `src/` clean; test-file errors exist only for annotations in tests (fixture `claude_fixtures.py` had them before; mypy config covers `src/` only).

## Final checks (supersedes "Still open" above)

- Fixed after the checkpoint: `test_auto_reference_off_golden` pins (dev, linux-h200), `config_effect_allowlist.py` row for the 12 table fields, `max_bytes_per_call` cap read moved into `_thinking_summary` (a real behavioural read), `test_r3_gen_8gb_profile`. Last runs: group C 1393 pass; config/role-inference/pin re-run 369 pass. No failing test remains in the listed sets. Not run: the other ~270 test files that only mention `configs/` (not a Claude/count module); the full suite (CI is canonical).
- Lint (once): `ruff check` All checks passed; `ruff format --check` printed `24 files already formatted`; flake8 `--max-line-length 100` no output; mypy (`src` files plus the A/B script) `Success: no issues found in 5 source files`. Test-only mypy errors in `claude_fixtures.py`, `test_claude_role_inference.py`, `test_planner_effort_ab.py` are not gated (project mypy covers `src/`); `claude_fixtures.py` was not touched.
- Mutants (10, scratch copy `.tmp/planner-effort/mut`, focused tests; 4 failures of the unmutated copy are `test_claude_count_route` script tests that need git/real files, excluded by diffing the failure sets): M1 summarized check inverted, M2 credential withhold off, M3 cap +1 byte, M4 budget `>=`->`>`, M5 evidence switch coherence, M6 count route identity row dropped, M7 capability loop one role, M8 median `<`->`<=`, M9 lost-prompt check dropped, M10 role row pinned to planner. **All 10 killed** by new tests.
- A/B script `scripts/planner_effort_ab.py`: not run (dry run only through the tests); no network, no paid call, no Git write.
- FLUX `IMPLEMENTATION_FILES` / evidence-hash scopes (`qwen21_qualification.py`, `images_edit_served_evidence.py`) that list changed files: `claude_capabilities.py`, `claude_client.py`, `claude_settings.py`, `count_qualification.py`; `config.py` unchanged. PM requalifies once after merge.
- Disclosed deviations: a scratch script (`rewrite_profiles.py`) rewrote the 5 tracked base YAML profiles instead of Edit; one early `cd` to the original repo root was corrected; the first full-list pytest run was stopped and replaced by grouped runs.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Output cap | `claude.max_output_tokens` | `StrictInt ge=1`, `<=` snapshot max (capabilities) | 16384 in 5 base profiles + 2 unpinned overlays + A/B overlay; the pinned 412 overlay kept 8192 until decision 543 (below) | `test_claude_output_cap_profiles`, `test_claude_role_inference::test_committed_wire_unchanged`; refusal in `test_claude_config` leaf sweep | configurable |
| Thinking mode / budget / display / effort per role | `claude.role_inference.<12 roles>.{thinking_mode,thinking_budget_tokens,thinking_display,effort}` | closed table, every row and field required, coherent per row, capability-checked per row, budget < `max_output_tokens` | all 12 rows in 5 base profiles | `test_claude_role_inference` (per-role request, planner `low` leaves others), `test_claude_config` (per-field override and refusal, unknown/missing row, old global keys refused), capability mismatch per role | configurable |
| Summary storage switch and cap | `claude.thinking_evidence.{enabled,max_bytes_per_call}` | required; `enabled` iff a row is `summarized`; cap `ge=1` | off + 32768 (base); on in the A/B overlay | cap and coherence tests in `test_claude_role_inference`, leaf sweep in `test_claude_config` | configurable |
| Count-route identity | `claude_route_identity` binds the `count` row | n/a | n/a | `test_the_count_roles_inference_row_changes_the_route_digest_and_no_other_row_does` | protocol-bound |
| A/B arms, cases, order, call cap, rule | manifest + overlay (ledger path, caps, `repair_attempts 0`, `sdk_max_retries 0`) | digest-pinned manifest, `check_arm_settings`, `1 <= --max-calls <= 20` before any file | manifest, overlay | `test_planner_effort_ab` (tamper, cap, other-call profiles refused, rule scenarios) | artifact-bound (manifest digest), test-only none |
| Literals kept | `.thinking.json` suffix, schema `claude-thinking-summary-v1`, `"\n\n"` block join, UTF-8 boundary cut | n/a | n/a | `test_claude_role_inference` | protocol-bound (file/schema names, join), safety-bound (credential withheld) |

Reserve (computed): about USD 0.0082 per Haiku attempt at 16384 (x1.1, x attempts), twice the 8192 reserve; windows are call-count keyed, so no window refuses earlier.

## Decision 543 (T-PLANNER-EFFORT-543): re-pin `claude-haiku-primary-arm` to 16384

Kind code; R-261, R-259. User answer to `q-20261030-439-output-cap`: "1. Ok nha" = option A.

**Step 0 (brief fully specified, nothing unknown):** unknowns none; plan = one value in the overlay, recompute every pin that binds it, update the two "8192 exception" tests and two doc sentences; finish line = the listed test sets green and the 439 window, call limits and evidence untouched.

**Why:** at 8192 the planner's adaptive thinking cut the e2e-027 reply (`max_tokens` stop). Decision 540 raised every base profile and unpinned overlay to 16384 and left this byte-pinned overlay at 8192 until the user decided. The finished 412/429/451 windows are not rerun; the overlay comment records this.

**Changed:** `configs/overlays/claude-haiku-primary-arm.example.yaml` (`claude.max_output_tokens` 8192 -> 16384 plus a decision-543 comment; nothing else). The window (`authorizing_decision`, `arm_id`, `max_window_calls` 60, `repair_attempts`, job manifest and its digest), the day, job and API-error caps, the USD block and every other pinned overlay are byte-unchanged; `max_output_tokens` is not part of the ledger window identity or the `ArmLimits` limits hash, so recorded receipts and the 439 window key do not move.

**Pins moved (old -> new, first 8 hex; full values in the tests):**

| Pin | Old (540) | New (543) |
|---|---|---|
| overlay file sha256 (`PINNED_FILES`, `PINNED_OVERLAY_SHA256`) | 0b7d0a04 | 0bcd0d37 |
| call_limit_null RESOLVED 412 / 429 / 439 / 451 | d38a553f / 00ce8371 / 91636976 / f849b01c | 4ca004e0 / 93ca9389 / bd9828e9 / 2b7703cd |
| RESOLVED 439-attest / 451-attest | 13ca6d8b / 7e45310d | ec12fe6c / 4c4ad780 |
| PRE_UNTRUSTED 412 / 429 / 439 / 451 | 5a00f9c0 / 7652aa52 / c8676bc9 / f7031c47 | 5a1bce14 / 2da9d600 / 6b22957a / d7b564e6 |
| PRE_UNTRUSTED 439-attest / 451-attest | dd520d9e / 609b5a12 | 55ed1030 / 3eee0904 |
| vlm_provider_neutral MERGED arm412 / base439 / pc_r1 / pc_r2 / linux-h200+arm412 | e209d9e4 / 0dbd4c6e / 095303d1 / 864d3836 / aca3a958 | 524180ce / 0d315fdf / f3b61a35 / ddeefa07 / 787023a6 |
| PRE_UNTRUSTED arm412 / base439 / pc_r1 / pc_r2 / linux-h200+arm412 | 7a855f0e / a5d1ed08 / 454a933f / d9554ec9 / 815474b2 | 0eaf518f / 6213d9e5 / e162b67e / e49b6886 / 12dc8800 |

More than the brief's "1 line + 2 pins": the stack digests of the six stacks (and five compositions) that include the overlay moved too. Unmoved: claude-escalation, dev, linux-h200, dev+bare, dev+local, linux-h200+bare (verified, same digests). Proof: in each new dump `claude.max_output_tokens` set back to 8192 reproduces the decision-540 pin of all 6 + 6 stacks and all 5 + 5 compositions (scratch script, run once before the edits to the tables).

**Tests adjusted:** `test_token_limit_config` (`CLAUDE_LIMITS` exception removed), `test_claude_output_cap_profiles` (`PINNED_AT_8192` removed; the arm overlay must now carry the cap), decision-543 comments above the pin tables. Two failures found in the arm/config sets came from the decision-540 A/B overlay, not from this change, and were fixed with test-only edits: `test_claude_arm_config` (the A/B overlay has `escalation: {enabled: false}` and no `roles`) and `test_r3_config_499` (`planner-effort-ab.example.yaml` added to `CLOUD_OPT_IN_FILES`, it states `allow_cloud: true`).

**Docs:** `configs/README.md` and `docs/generation-pipeline.md` sentences ("keeps 8192") now say the overlay was re-pinned by decision 543.

**Cost:** reserve about USD 0.0082 per Haiku attempt (doubles, as for the base profiles); windows are call-count keyed.

**Tests (all through `test_slot.py`, `-p no:randomly`; `-n 2` except `test_evidence_hash_scopes` alone with `-n 0`):** `test_call_limit_null`, `test_vlm_provider_neutral`, `test_attest_listing_paths`, `test_token_limit_config`, `test_claude_output_cap_profiles`, `test_auto_reference_off_golden` 760 passed; `test_claude_arm_config` 85 passed + 1 fixed (rerun 312 passed together with `test_json_depth` and `test_r3_config_499`, which also had 1 fixed); `test_measurement_day_caps` 12; `test_pcr2_measure` 197; `test_reply_excerpt_profiles` 43; `test_route_a_config` 102; `test_route_a_runtime` 11; `test_config_key_effect` 24; `test_evidence_hash_scopes` 96 passed (13 min, slow by nature; two earlier `-n 2` runs were stopped by the background time limit and their processes stopped by PID, not a failure). No failing test remains.
**Lint:** `ruff check` on the 6 changed test files: `All checks passed!`; `ruff format --check`: `6 files already formatted`. mypy: no `src` Python changed (only tests; project mypy scope is `src/`), a mypy run on two test files was stopped and is `not_run`. Mutants: `not_run` (no logic changed, only one config value, pins and test constants; the pin tests are the proof).
**Not run:** a full configs sweep beyond the files that name the overlay or its stacks; full suite (CI is canonical). No Git write, no network, no paid call.

## AUTO PROGRESS 2026-10-30T22:39:03+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort):
  - `## r3-planner-effort-20261030`
  - `M configs/overlays/claude-haiku-primary-arm.example.yaml`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\configs\overlays\claude-haiku-primary-arm.example.yaml`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tasks\R3_PLANNER_EFFORT_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\.tmp\planner-effort\mutate.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tests\unit\test_claude_role_inference.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tests\unit\test_claude_config.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\.tmp\planner-effort\groupC.txt`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tests\unit\test_auto_reference_off_golden.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tests\support\config_effect_allowlist.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\src\image_correction\claude_client.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-effort\tests\unit\test_r3_gen_8gb_profile.py`
- last assistant text: T-PLANNER-EFFORT is done and nothing is committed: 16384 cap, per-role effort and thinking, thinking summaries in evidence, and the A/B harness are all in the worktree. Tests, lint and mypy pass; the A/B script was not run. - **What changed:** 'claude.max_output_tokens' is 16384 in the 5 base profiles and the 2 unpinned overlays. Thinking and effort come from a required 12-row 'claude.role_inference' table; the old global keys are refused. Summaries go to 'claude-<token>.thinking.json' and are only on in 'planner-effort-ab.example.yaml'. - **Pinned files:** the pinned overlays are 'claude-haik ...
