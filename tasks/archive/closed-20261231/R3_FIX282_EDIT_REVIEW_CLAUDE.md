> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-A attempt 1: independent review (opus-fix282-edit-rev)

Reviewer: `opus-fix282-edit-rev` (Claude Opus 5.5, effort high). Scope: `git diff 88ce3fad 18146cae` in worktree `r3-fix282-edit-rev`. Single-pass review (decision 112); bug-class discipline (decision 130).

**Verdict: RETURN.** Two P1 wrong-authorization defects (F1, F2) in the count cross-check, three P2 violations of user decisions (F3 D4 not built, F4 sequential/multipass gets no rounds, F5 kinds-per-request cap), P2 evidence binding (F6 two new modules missing from every hash scope) and P2 regressions (F7 78 tracked tests fail that pass at base, WP9 tool broken on dev). Everything else reviewed is clean or P3. Status: final.

## Findings

### F1 (P1, wrong authorization) A digit-free span authorizes any count even when the prompt cites a digit

- **Where:** `src/image_correction/add_counts.py:162-183` (`reading_supported`), used by `observation_audit.validate_placement` (reading branch, `observation_audit.py:3855`).
- **Probe (`reproduced`, `.tmp/rev/p1.py`, plus reviewer property `test_a_digit_free_span_never_overrides_a_prompt_digit`):**
  - prompt `add 3 mugs`, reading DELTA 50, span `mugs` -> `True`;
  - prompt `add 3 mugs`, reading UNQUANTIFIED 7, span `mugs` -> `True`;
  - expected `False` for both: the prompt states 3 and the reading cites no numeral.
- **Impact:** the VLM's invented count authorizes the edit. `objects_to_add` gives 50 (or 7); 50 is under the 64-box reply bound, so the placement is accepted. Under G17 the job ends `completed_unverified`, so nothing automatic catches the wrong count. The cross-check is the only deterministic count guard (N083 "never the sole count authority"), and it is bypassed simply by citing the noun instead of the number.
- **Bug class:** cross-check bypass through span choice. The invariant should be "every numeral of the prompt is accounted for", but the code checks only "every numeral of the cited span equals the value".
- **Siblings probed:**
  - full-width `add ３ mugs` with span `mugs`: accepted (same defect);
  - CJK `加三个杯子` with span `杯子`: accepted;
  - word numeral `add three mugs` with span `three mugs` and DELTA 50: accepted. This one is inherent (there is no word-numeral reader) and is the residual the implementer already records.
- **Minimal fix:** in reading mode, refuse (fail closed) unless every numeral run of the original prompt lies inside exactly one kind's cited span. With that rule, a digit-free span or an UNQUANTIFIED reading is valid only when the prompt has no numeral outside the other kinds' spans. Check it in `_cross_kind_refusal`/`finalize_placements`, where all kinds are known, and add the property as a tracked Hypothesis test.

### F2 (P1, wrong authorization, same class) A span may cut a numeral run

- **Where:** `add_counts.py:175` (`span not in _comparable(original_prompt)` is a plain substring test).
- **Probe (`reproduced`, `.tmp/rev/p2.py`, plus reviewer property `test_a_span_never_cuts_a_numeral_run`):** each of these returns `True`; expected `False`.

  | Prompt | Reading | Span |
  |---|---|---|
  | `add 12 mugs` | value 2 | `2 mugs` |
  | `add 25 mugs` | value 5 | `5 mugs` |
  | `add 120 mugs` | value 2 | `2` |
  | `加十一个杯子` | value 10 | `十` |
  | `加十一个杯子` | value 1 | `一` |

- **Impact:** a wrong count passes the digit cross-check for any multi-digit or structural Han numeral. Multi-kind plans make it worse: `spans_overlap` only compares cited spans, so two kinds can cite `1` and `2` out of `12`.
- **Bug class:** substring match without token boundaries. The sibling in `spans_overlap` (containment, task residual) has the same root.
- **Minimal fix:** match the span at numeral boundaries. Every occurrence of the comparable span in the comparable prompt must have no Nd digit and no Han-numeral character immediately before or after a numeral at the span's edge. Refuse the span if no occurrence qualifies. Add the property test.

### F3 (P2, decisions 278 and 282f) D4 placement chunking is not built

- **Where:** `observation_audit.py:3870-3874` (`to_add > MAX_ADDED_INSTANCES` -> `automatic_add_reply_bounds`); the task file Q3 and N083 confirm it.
- **Input:** `add 100 cups to the shelf` (DELTA 100).
  - Observed: refused `automatic_add_reply_bounds` ("one reply carries at most 64 new boxes").
  - Expected: chunked placement calls, as the audit proposed: at most 64 per call, with accepted boxes fed back as existing, until the count is met or the area/feasibility check refuses.
- **Why it blocks:** decision 282f approved "D4-D8 fixed as the audit proposed", and the plan assigned D4 to A. A per-reply bound is a protocol bound of one call, not of the request (audit D4). The refusal therefore remains a product cap on a user quantity.
- **Fix:** implement chunking, or get an explicit user deferral recorded as a decision. Implementer Q3 ("once a real >64 case exists") is not a user decision.

### F4 (P2, decisions 282b and 282c) A multipass result, including sequential multi-kind, gets no edit rounds

- **Where:**
  - `openai_images_correction_route.py:580-593` and `gemini_correction_route.py:~466-479`: `run_reference_passes` returns the multipass result before `run_edit_rounds` is reached;
  - `edit_rounds.py:76`: `round_scope` refuses `result.multipass` anyway.
- **Input:** a profile with `multi_kind_mode: sequential`, and `add a cup and a plate` where the plate pass fails visual verification.
  - Observed: the job ends NOT_COMPLETED after one attempt; no round re-edits the plate.
  - Expected: decision 282b says "a missing kind is retried alone in the next round, keeping the present ones", and 282c says rounds re-edit the missing part with the same editor.
- **Same root:** a reference-overflow multipass job (more references than the route accepts) also never gets rounds.
- **Siblings:**
  - `sent_resize` set: `round_scope` returns None silently, with no reason code. Contrast the automatic-reference case, which records `edit_round_scope_unsupported`.
  - The silent `sent_resize` exit should at least name its reason (P3).
- **Fix:** a per-pass round scope (re-run the failed pass from the previous final, keeping earlier pass masks), or an explicit user decision accepting the residual. Until then, record `edit_round_scope_unsupported` on multipass and resize results instead of returning silently.

### F5 (P2, decision 278) Object kinds per request are refused by a product cap

- **Where:**
  - `observation_audit.py:875` (`MAX_PLACEMENT_GROUPS = 8`, labelled "protocol ceiling");
  - `config.py:6194` (`max_placements_per_audit le=8`);
  - `observation_audit.py:3167-3174` and `:3970`: LIMIT_EXCEEDED "3 object kinds per audit; 4 kinds requested";
  - `configs/dev.yaml:1340` (3), `configs/linux-h200.yaml` (4).
- **Input:** on dev, `add a cup, a plate, a fork and a spoon to the table`.
  - Observed: every kind is refused `placement_limit_exceeded`, and the detail names a configured count.
  - Expected (278): refuse only for a real, named capability or feasibility limit. Here the actual limit is the planning-stage time budget (`kinds × (1+repairs) × call timeout ≤ planning_timeout_seconds`), and the refusal should say so.
- **Why 8 is not a protocol bound:** no wire protocol fixes 8. `additional_reply_payloads max_length=7` and `boxes ≤ 64×8` are consequences of the constant, not reasons for it.
- **Fix:**
  - Derive the kind limit from the configured planning budget, so the time-budget feasibility bound is the reason given in the refusal detail.
  - Make the hard ceiling a named record or schema bound with a stated reason, or remove it.
  - Alternatively, the PM obtains a user decision that a profile kind count is acceptable. The implementer already marked dev 3 / H200 4 as "PM decision pending user review".

### P3 (nonblocking)

- P3-1 `add_counts.COUNT_VALUE_MAX = 999`:
  - "add 1000 mugs" is refused by the parser bound;
  - this is moot while F3 holds (64 per reply) and becomes reachable after D4;
  - classify it then as a protocol-bound parser limit with a named refusal.
- P3-2 The reading form is not checked: "a second mug" read as DELTA 2 adds 2. This is an inherent VLM-authority residual; final count verification is G17 unverified. Record it in N083 residuals.
- P3-3 `ExecutionSettings.max_edit_rounds` keeps the source default `default=2` (`config.py:5035`).
  - Every tracked profile declares the value, so the default never acts.
  - Prefer required, to match the generation-correction field (`config.py:6610`).
- P3-4 Several example profiles keep `max_edit_rounds: 1`: external-sglang-qwen-image-2-1, external-vllm-omni-flux2-klein(-9b), r1-c06, r1-gemini, r1-white-mug. This is explicit and valid; note it in configs/README as "rounds off" so it is not read as the 282c default. dev `generation_pipeline.correction.max_edit_rounds: 1` (mode off) has the same issue.
- P3-5 The total reading with visible ≥ value goes to review rather than to nothing. This is fail-closed and consistent with 282e for ordinals; the wording is acceptable.
- P3-6 Placement jobs run only route 0 (`candidate_coordinator._eligible_routes`, `correction_review_operator` `routes[:1]`), so automatic ADD never uses `fallback_service_ids`.
  - This behaviour predates the change and does not matter while every profile has an empty fallback list.
  - Document it beside the fallback key.
- P3-7 N083 collides with implementer B (`N083-generation-n-batching-negation-scripts.md` on `r3-fix282-gen-20261012`). The PM renumbers one (for example A -> N084) at integration and fixes both index rows.
- P3-8 Task Q6 and Q7 are wording-only reason codes. The implementer's proposals are fine.

## Answers to the brief's questions

| Q | Answer |
|---|---|
| Q1 Qwen3.5 language coverage | Open. Correct to keep `vlm_reading` provisional (D8). The PM fetches the cards. |
| Q2 D6 bytes vs tokens | Bytes are acceptable: deterministic, named refusal `placement_context_limit_exceeded`, configurable 256..262144, and the VLM's real context is the feasibility limit. |
| Q3 D4 | Not acceptable as is; see F3. |
| Q4 dev job budget vs 3 kinds | Validation is correct: the job budget uses `route_chain` (`config.py:7436`), and the candidate stage covers support + rounds × max editor + cleanup. A three-route dev variant must raise `job_timeout_seconds` or plan fewer kinds. That is explicit config, not a defect. |
| Q5 sequential gets no rounds | Not compliant with 282b and 282c; see F4. |
| Q8 H200 fallback `[]` | Acceptable: fail-closed, visible PM decision pending user review, no implied route. |
| Q9 `allow_partial_result: Literal[False]` | Acceptable and truthful: only `false` validates, it keeps `policy_sha256` of stored records, and no code path offers partial results. |

## Cap and limit classification (decision 278)

| Quantity | Limit | Refusal | Class | Verdict |
|---|---|---|---|---|
| Count per kind | 64 per reply (`MAX_REPLY_BOXES`) | `automatic_add_reply_bounds` | protocol bound per call, but no chunking | product cap per request (F3) |
| Count value | 999 (`COUNT_VALUE_MAX`) | reading unsupported | parser bound | P3-1 |
| Kinds per request | profile 3/4, ceiling 8 | `placement_limit_exceeded` | presented as protocol-bound | product cap (F5) |
| Autonomous groups, closed grammar | 1 (I1) | review | safety-bound (lexicon-free parser cannot prove distinct kinds) | OK |
| D5 plural candidates | 128 | `plural_candidate_limit_exceeded` | SAM wire bound (`sam3_contracts.py:72`), user-approved D5 | OK |
| D6 keep/forbidden | 4096 bytes (configurable) | `placement_context_limit_exceeded` naming the bound | feasibility (VLM context), provisional | OK (Q2) |
| D7 references | `min(route max, request)`, request default None | `reference_limit_exceeded` | route capability | OK |
| Edit rounds | request ≤ deployment ≤ 100 | admission refusal naming both values | configurable plus parser bound | OK |

## Coverage

| Dimension | Result |
|---|---|
| 1 Disguised caps (278) | F3, F5 (P2); P3-1 |
| 2 Edit rounds | Request max is honoured end to end: admission at `correction_runtime.py:1846-1852`, plus `effective_edit_rounds`. Same editor; re-edits only the owner edits of violated mandatory requirements. Present requirements stay protected through the union mask and the whole-request re-verification. Deadline, cancel and exhaustion are named. Fallback is a separate validated list (unique, disjoint from the order, `single` forbids it). Gap: F4. |
| 3 ADD semantics and authorization | Delta/total/ordinal/unquantified math matches 281d/e and 282e (0 visible -> review, 1 -> add 1, >1 -> nothing). Nd scripts read correctly: Arabic-Indic, Devanagari, Thai, full-width, math bold, Mongolian. Mixed-script runs, Roman, circled numerals and ranges are refused. Han structural numerals are read; listed digits are refused. One call reads text plus image per kind. F1, F2 (P1). The cross-kind residual (one kind's count cited for another) is reached through F2. |
| 4 Multi-kind modes | `one_pass`: kinds are accepted only together; cross-kind span and box overlap is refused; reserved boxes travel only in reading plans; single-kind bytes are unchanged; a failed kind gets a round alone. `sequential`: config validation (multipass enabled, `max_passes ≥ kinds`, `vlm_reading`) and one pass per kind with whole verification. Gap: F4. |
| 5 D5-D8, 203a, Q9 | D5 128 in all 11 profiles; D6 bytes; D7 `reference_budget`; D8 provisional comments. H200 SDXL is `deterministic_composite` with `inner_feather_px 0` as on dev, and `candidate_color_metadata: undeclared` is truthful. Q9 OK. Clean. |
| 6 Evidence binding | F6 (P2); stale routes listed below. |
| 7 Configuration audit | Keys validated with override tests; F5 literal is a defect; F7 validator fallout; P3-3. |
| 8 Docs | `docs/editors.md:294` matches the code (dev FLUX only, empty fallback, rounds not a route count). configs/README states the budget formula. N083 is accurate, including D4 "not implemented"; there is a collision (P3-7). |
| 9 Tests | F7 (P2); explore reproduces F1/F2; M2 survived (P3-9). |

## Evidence binding

- **Hash-scoped changed files** (in all five top scopes: served micro-batch, capacity-one, flux-http, qwen-http, Gemini reference): `audit_plan.py`, `audit_service.py`, `auto_reference_synthesis.py`, `auto_references.py`, `automatic_placement.py`, `candidate_coordinator.py`, `config.py`, `contracts.py`, `correction_pipeline.py`, `correction_production.py`, `correction_review_operator.py`, `correction_runtime.py`, `gemini_correction_route.py`, `observation_audit.py`, `openai_images_correction_route.py`, `placement_authority.py`, `reference_pass_execution.py`, `requirement_runtime.py`, `reviewed_placement.py`, `support_assembly.py` (20 files).
- **Missing from every scope:** the new `add_counts.py` and `edit_rounds.py` (F6). The changed `evaluation_cases.py`, `wp8_evaluation.py` and `wp8_grounding.py` are outside the closure, correctly.
- **Stale routes:** FLUX.2 (flux-http and served), Qwen-Image-2.1 (qwen-http and served), the capacity-one served evidence and the Gemini reference smoke. Only FLUX.2 may be requalified on dev (decision 280); Qwen-Image-2.1 and Gemini stay reported unqualified/stale until their own hosts run.

## Configuration audit summary

New keys (`max_edit_rounds`, `fallback_service_ids`, `count_reading`, `multi_kind_mode`, D5 plural limit, D6 byte bound, `max_placements_per_audit`, H200 `deterministic_composite` block) are validated, present in every relevant profile and have non-default override or refusal tests (`test_automatic_add_config.py`, fallback tests in 7 files, `test_fix282_*`). Literals: `MAX_REPLY_BOXES` 64 protocol-bound per call (but see F3); `COUNT_VALUE_MAX` 999 protocol-bound parser limit (P3-1); `MAX_PLACEMENT_GROUPS` 8 labelled protocol-bound but is a `defect` (F5); `MAX_AUTONOMOUS_PLACEMENT_GROUPS` 1 safety-bound (I1); `max_edit_rounds default=2` hidden source default that never acts (P3-3). The new I1 and candidate-budget validators are correct in intent but break dev-derived tooling (F7).

### F6 (P2, evidence binding) `add_counts.py` and `edit_rounds.py` are missing from every hash scope

- **Where:** `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `CAPACITY_ONE_IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`. Both modules are imported at module level by `observation_audit.py:36` and the two correction routes.
- **Probe (`reproduced`):** `tests/unit/test_evidence_hash_scopes.py` -> 15 failed: `test_top_scope_equals_full_project_import_closure` for capacity-one, flux-http, gemini-reference, qwen-http and served, and `test_closure_equality_rejects_mutated_manifest` ×10, each `{'missing': ['add_counts.py', 'edit_rounds.py']}`. Expected: 0 failures (both pass at base).
- **Impact:** a later edit to the count cross-check or the round loop would not make qualification evidence stale, so evidence could certify code it never ran; the tracked guard also fails CI.
- **Bug class:** new module added to an import closure without updating the scope lists. Sibling sweep: the other three changed non-scoped files are outside the closure (no miss).
- **Fix:** add both files to all five lists.

### F7 (P2, regressions) 78 tracked tests fail that pass at base; the WP9 diagnostic profile tool is broken on dev

- **Probe (`reproduced`):** the touched-module run (below) versus the same files at `88ce3fad` (only 3 base failures). New failures by root cause:

  | Cause | Tests |
  |---|---|
  | I1 validator `config.py:7156-7162` ("max_placements_per_audit above 1 requires enabled automatic ADD with count_reading vlm_reading") rejects dev-derived variants that disable ADD or change the reader | `test_wp9_diagnostic_script.py` ×35 (`wp9.main(['profile','--base','configs/dev.yaml',...])` returns 2), `test_vlm_diagnostic_config.py` ×3, `test_claude_escalation.py` ×1, `test_claude_roles.py` ×2, `test_flux2_generation_a2.py` ×2 |
  | Candidate-stage budget validator `config.py:~7595` | `test_wp8_live_process.py::test_production_facts_preserve_the_configured_candidate_window` |
  | Settings and off-mode gate bytes changed; golden pins not re-pinned | `test_auto_reference_a9::test_retry_digest_changes_only_in_auto_mode` ×8 profiles, `test_auto_reference_off_golden::test_off_mode_profile_digests_include_explicit_verifier_trust` ×8, `test_off_mode_gate_bytes_equal_the_base_bytes` (b2397d5e… vs 22ec156e…) |
  | `round_scope` assumes a result object; the test's composer double returns `"probed"` -> `AttributeError: 'str' object has no attribute 'status'` (`edit_rounds.py:74`) | `test_openai_images_production_and_geometry.py::test_edit_guard_times_out_when_transport_capacity_stays_exhausted` |
  | Stale test of the old plural limit (expects refusal at 9; D5 raised it to 128) | `test_support_preview_operator.py::test_preview_zero_and_cap_never_register_or_reserve[9]` |

- **Impact:** a user diagnostic tool (WP9 profile derivation from dev) fails; off-mode gate bytes changed, which must be either an intended, documented re-pin or an unintended off-mode behaviour change (the off-mode golden exists to prove the latter does not happen).
- **Bug class:** implementer ran only the changed test files (bt-mk13), not every test importing a touched module. Sibling sweep: all 289 importing files were run (below).
- **Fix:** make derived profiles valid (derive `max_placements_per_audit: 1` when ADD/reading is off, or have the tools set it), fix the budget test or validator, explain and re-pin the digests deliberately (or restore off-mode bytes), update the route test double and the D5 stale test.

## Tests

Environment: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src` (import origin asserted: `.../r3-fix282-edit-rev/src/image_correction/__init__.py`), all through `test_slot.py`, `-n 2 -p no:cacheprovider`, distinct basetemps under `.tmp/rev/`, `ANTHROPIC_*` unset.

| Run | Command scope | Result |
|---|---|---|
| Touched modules | the 289 test files from `rg -l` on every touched module (excluding `tests/fixtures/*probe.py`) | 81 failed, 19146 passed, 67 skipped, 4 errors in 3252.92 s. The 4 errors are collection of `tests/fixtures/precision_*_probe.py` (excluded by the brief). |
| Base comparison | the 12 failing files at `88ce3fad` (`git archive` extract) | 3 failed, 535 passed: `test_auto_reference_a9[configs/dev.yaml]`, `test_auto_reference_off_golden[configs/dev.yaml]`, `test_r3_gen_8gb_profile` (base failure, not counted). 78 new failures -> F6 (15), F7 (63). |
| Hypothesis explore | `test_fix282_numerals.py`, `test_fix282_count_reading.py`, reviewer probe `.tmp/rev/test_rev_probe.py`, `--hypothesis-profile=explore` | 90 passed (tracked properties hold), 2 failed (reviewer properties): `test_a_span_never_cuts_a_numeral_run` falsified at `number=11, keep=1` (F2); `test_a_digit_free_span_never_overrides_a_prompt_digit` at `cited=1, read=2` (F1). |
| `test_evidence_hash_scopes.py` | included in the touched run | 15 failed (F6). |

Mutants (scratch copy `.tmp/rev/mut`, verified byte-identical to worktree `src` before applying; focused tests, `-x`):

| Mutant | Change | Tests | Result |
|---|---|---|---|
| M1 | `add_counts.py:175` `if span not in _comparable(original_prompt):` -> `if False:` | numerals, count_reading, multi_kind | killed (1 failed, 41 passed) |
| M2 | `edit_rounds.py:86` drop `or not violated.issubset(owned)` | fix282_edit_rounds | **survived** (19 passed). P3-9: no test has a violated mandatory requirement owned by no plan edit (e.g. a preservation requirement); the guard is correct but untested. Add a tracked test that such a result returns `None`. |
| M3 | `observation_audit.py:3987` drop `*second.protected` | multi_kind, count_reading | killed (2 failed, 10 passed) |

Scratch probes (`.tmp/rev/p1.py`, `p2.py`, `test_rev_probe.py`) were deleted at handoff; each finding gives its exact inputs, and the two properties are a single `reading_supported(CountReading(form=CountForm.DELTA, value=v, span=s), prompt)` assertion, ready to promote to tracked Hypothesis tests.

`not_run`:

- Ruff and mypy: author and PM own them (decision 111); no concrete suspicion.
- Full suite: worktree rule (Ubuntu CI is canonical); the touched set already covered 289 files.
- Live GPU, VLM, provider and network checks: forbidden by the brief.

