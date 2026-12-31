> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-PLANNER-OBS: planner attempt evidence and failure attribution (2026-10-29)

Source: smoke 517 Diagnosis 2 in tasks/R3_SMOKE_517_TASK.md (root, untracked copy). Decisions 525, 526, 527; R-259, R-261, R-263; S25. Kind: code, fix 1 only (the prompt worked example is out of scope until the evidence shows the cause). Worktree `.tmp/worktrees/r3-planner-obs`, branch `r3-planner-obs-20261029`, root `68ee5de6` (planner V17 / wire-v7). No GPU, no paid call, no Git write, `.secrets/` untouched, `ANTHROPIC_BASE_URL` unset. Labels: `verified` = code read here; `reasoned` = from code; `not_run`.

## Step 0 (decision 336) - STOP for PM approval; no code edited

### Findings (verified, code read)
- `PlannerAttemptEvidence` (`requirement_ledger.py:158`) keeps outcome, `response_sha256`, two counters and closed codes; its docstring says raw prompts and replies are never stored there. `_attempt` (`requirement_planner.py:1239-1261`) computes `issues` from `resolve_planner_payload` and keeps only two counts, so codes, items and spans are dropped. `bind_merged_plan` (`:1907-1927`) does the same for the merged path.
- `PlannerIssue` (`requirement_ledger.py:690`) has `code, segment, detail`, and no item index. `detail` is prompt text for `segment_not_atomic`, `segment_uncovered`, `words_uncovered`, `excerpt_not_found` and `segment_invalid` (reply text), a fixed sentence for the others. The "item index" the brief asks for does not exist yet; the item loops know `index` (`:863`, `:928`), so it is a small addition.
- `untrusted_reason_code` (`planner_attribution.py:208-216`): rule 1 fires only when the last attempt is a non-local attempt with no ledger. A Claude attempt that returns `incomplete_coverage` is ledger-bearing, so rule 2 reads the standing ledger's diagnostics (the local 2B's). `requirement_planner.py:927-934` returns that local ledger with Claude's attempts attached. That is the defect that showed `planner_segment_not_atomic` for Haiku.
- `planner_evidence` (`generation_planning.py:123`) is the single writer of `job.json` `planner_evidence` and `planner_attribution` (`generation_pipeline.py:3271-3273`). `vlm_arm.row_arm_label` reads only `planner_provider` and `attempt_sequence` from the attribution, so new keys are safe.
- Raw reply: the only stored raw replies are `merged_reply` artifacts on the merged path (`generation_pipeline.py:3274-3287`, "purged with the prompts"). I found no decision or requirement forbidding a raw planner reply (grep of REQUIREMENTS, USER_STANDING_RULES, notes: none; `DECISIONS_INDEX` not exhaustively read, `not_run`). The only prohibition is the code docstring above, which covers the digest-bound attempt record, not artifacts. A reply echoes prompt text (a private-content class like the prompt artifact), and the planner path has no artifact plumbing from `RequirementPlanningResult` to the pipeline.
- Digests: the ledger digest excludes `planner_attempts` (`requirement_ledger.py:542`). Other holders of attempts: `reviewed_ledger.py:330` and `correction_gate.py:228` compare by equality; `reviewed_plan_lineage.py:129` and `correction_review_operator.py` store them as models (`extra=forbid`, so the new field must be optional or old records stop loading). `reasoned`; the pin suites decide.

### Unknowns and failure modes
1. A new field on `PlannerAttemptEvidence` changes every serialized attempt that carries it (lineage records, review operator, merged evidence, `job.json`); an unconditional field would move every pin. Mitigation: optional, `exclude_if` empty, so an attempt without detail serializes byte-identically.
2. Size: items and issues are bounded by the payload cap `MAX_LEDGER_REQUIREMENTS` (512) and `max_response_bytes` (profile); 4 attempts at worst-case 512 items is tens of KB in `job.json`. Truncation would be silent evidence loss, so none is applied; a total count accompanies every list.
3. Privacy: spans and enums only, no excerpt or word text, so the record stays payload-free (the prompt is bound by hash and kept as a purged artifact; spans index into it).
4. Attribution is read by `summarize_attributions`, `vlm_arm`, `run_generation_e2e.py`, and tests `test_planner_attribution_precedence`, `test_haiku_escalation`, `test_claude_arm_*`, `test_generation_degraded`, `test_r3_e2e_generation_driver`: a precedence change must keep every existing expectation for non-escalation cases.
5. The merged path also mints attempts; it must use the same builder or it would be the silent-empty hole.

### Questions (ranked)
1. **Raw reply storage?** Recommend NO now. Parsed items (kind, span, `change_kind`, `requested_edit`, plus `depends_on`, see Q2) replay `resolve_planner_payload` exactly, so the blocking code is reproducible without the reply; the only loss is the text of an excerpt that did not locate (its issue is recorded with item index and segment). Example: Haiku's item 3 `change_kind_conflict` is reproduced from the stored items. If the paid run shows a gap, add a `planner_reply` artifact (same policy as `merged_reply`, bounded by `max_response_bytes`) as a follow-up that needs a profile switch.
2. **Add `depends_on` to the item record?** Recommend YES (the brief omits it). Probes G/H of Diagnosis 2 (`binding_inference_conflict`, `binding_fan_out`) cannot be diagnosed without the reply-local binding indices. Example: relation `[0]` only versus `[0, 5]`.
3. **Profile key for the recorded-issue/item limit?** Recommend NO new key: the bound is the existing payload cap (protocol-bound) and nothing is truncated, so committed profiles do not move. If you want a profile limit, it is a new required key in every committed profile, and a missing key is refused.
4. **Reported cause when an escalation fails?** Recommend: `untrusted_reason` = the escalation's first blocking code (`planner_<code>`, same table keys, so cause stays `model`), new keys `deciding_attempt` (index), `deciding_scope`, and `standing_ledger` {`provider`, `reason`, `cause`} carrying the old local reason. Example: Haiku `change_kind_conflict` reported as the job's cause, the 2B's `planner_segment_not_atomic` under `standing_ledger`. An old record without detail falls back to `escalation_incomplete_coverage`.
5. **Where does the invariant bite?** Recommend `planner_evidence` (the single job-record writer) raising a closed `planner_evidence_incomplete` stage failure, plus a model validator on the detail. Alternative (rejected): validator on `PlannerAttemptEvidence` for all ledger-bearing outcomes, which would refuse every stored ledger and fixture.

### Record shape (proposal; `PlannerAttemptDetail`, optional field `detail` on `PlannerAttemptEvidence`, `extra=forbid`, frozen)
- Attempt level (already on the attempt, projected into the job record): provider_id, model_id, `attempt` kind, `escalation_trigger`, plus a derived `attempt_index` and `attempt_label` in {first, repair, escalation, escalation_repair}, computed from kind and trigger in `planner_evidence` (no new stored state).
- `detail.items[]`: `index`, `segment`, `kind`, `start`/`end` offsets into the original prompt (`null` if unlocated), `change_kind`, `requested_edit`, `depends_on` (list or `null`).
- `detail.issues[]`: `code` (`PlannerIssueCode`), `blocking`, `item` (reply item index or `null` for a segment-level issue), `segment`, `start`/`end` (when the issue has a span).
- `detail.uncovered[]`: spans of uncovered word runs per segment (`uncovered_alnum_spans`, which exists in `prompt_segments.py`), plus `segment` and unit count.
- Totals: `item_count`, `issue_count`, `blocking_issue_count`. Validator: `blocking_issue_count > 0` iff outcome `incomplete_coverage`; `item_count == len(items)`; spans inside the prompt length (checked at write against the prompt in `_attempt`); no text field exists.
- `PlannerIssue` gains `item: int | None = None` (last field, defaulted; positional callers and prompt rendering unchanged, so prompt digests stay).

### Fail-closed invariant
Every attempt that parsed a payload (`succeeded`, `incomplete_coverage`, `domain_failure`) carries `detail`, built by one function used by `_attempt` and `bind_merged_plan`. The builder raises on any inconsistency (span outside the prompt, count mismatch, blocking issues without `incomplete_coverage`). `planner_evidence` raises `planner_evidence_incomplete` for such an attempt without detail; it never emits an empty list as "no issues". Attempts that parsed nothing (provider, schema, deadline) keep their existing closed codes and have no items by construction.

### Configuration impact
- New operational values: none. Bounds are protocol-bound (payload cap 512, `max_response_bytes` profile key, `PLANNER_ATTEMPT_PROTOCOL_LIMIT` 4). Committed profiles do not move; no profile key added (Q3). If Q3 is answered "profile", one required key `requirement_planner.evidence_*` in every committed profile, its override test and refusal test.
- Literals classified in the changed path: `MAX_EVIDENCE_ATTEMPTS` 8 / `MAX_EVIDENCE_DIAGNOSTICS` 8 (`protocol-bound`, existing); attempt label names (`protocol-bound` wire names); new `PlannerAttemptDetail` bounds (`protocol-bound`, derived from the payload cap).
- Existing settings that must still take effect: `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction`, `max_attempts`, `max_response_bytes` (a non-default override test that the recorded issues follow the configured thresholds).

### Digest impact (reasoned, pins to prove)
- Ledger digest: unmoved (excludes attempts). Planner prompt, merged contract, request digest, profile dump: unmoved (no prompt text, no config change; `PlannerIssue.item` is not rendered).
- Attempt serialization: unmoved when `detail` is absent (`exclude_if`); moved only for newly minted attempts, i.e. lineage and `job.json` of new runs. `job.json` `planner_evidence` / `planner_attribution` gain keys (additive; job-record schema pin test decides). Committed profiles: unmoved.

### Class test sets (named in the brief)
`rg -l "configs/" tests` sweep, `test_config_key_effect`, `test_evidence_hash_scopes` (`requirement_planner`/`planner_*` module lists at `:184-201`; a new module, if any, must be listed), `test_json_depth`, digest-pin suites (planner prompt, merged contract, request digest, profile dump, job-record schema), all tests importing `requirement_ledger`, `requirement_planner`, `planner_attribution`, `generation_planning`, `merged_vlm_service`, plus the 15 tests naming `PlannerAttemptEvidence` and the attribution tests above. Hypothesis property: every `PlannerIssue` from a random payload maps to a detail issue with the same code, and spans lie inside the prompt.

### Mutants planned (about 8, changed lines only, focused tests, at most 2 workers)
Drop blocking flag; off-by-one span end; omit `depends_on`; builder returns empty `issues` on blocking outcome; `planner_evidence` skips the missing-detail check; attribution still prefers the standing ledger; `standing_ledger` omitted; merged path skips the builder.

### High-risk (evidence binding)?
**Yes, moderate.** It changes durable evidence shape (attempt records shared with lineage and review) and the cause that S25 and the arm labels read, and it adds a fail-closed write rule. No authorization, no secrets, no GPU or process lifecycle. So: pre-mortem by a fresh other-family agent (decision 130) and two reviewers (CLAUDE.md section 13). Bug classes to catalogue: span offsets under Unicode (Vietnamese combining marks, NFC vs NFD versus byte vs code-point offsets), duplicate-span merging (`bound.setdefault`), negative items whose kind is dropped, repair-vs-first attempt indexing, escalation-repair labelling, stored-ledger round trip.

### Finish line (checkable)
1. Every parsed attempt in a unit-built `job.json` record has detail with codes, item indices, segments, spans, uncovered spans, items; a test fails if one is empty while the outcome is blocking.
2. A scripted Haiku-escalation failure after a failing 2B reports the escalation's code as `untrusted_reason`, `standing_ledger` holds the local one, `deciding_attempt` is the escalation (and the repair when that decided).
3. Existing attribution precedence tests unchanged and green; pin suites show the digests above unmoved; committed profiles byte-identical (git diff empty on `configs/`).
4. Ruff format/check and mypy once; focused tests, then the named sets; mutants 8/8 killed or explained; docs once at acceptance (planner note, R3 smoke note index, `scripts/r3_e2e/README.md` record keys).
5. Not in scope and recorded `not_run`: the V18 prompt/worked example, any Haiku live behaviour.

### Paid diagnostic after the fix (needs your go; inside decision 525's remaining 6 smoke calls)
- **Planner alone, no GPU:** `scripts/r3_a0/planner_only.py` (A0 harness, Claude-primary planner chain, CPU) on the single registered Vietnamese prompt of `gen-vn-02`: 1 call, at most 2 with a repair. It shows Haiku's real blocking codes, item indices and spans. It does not exercise the 2B-then-escalation attribution path (that needs the 2B on the GPU); that path is covered by the scripted test above. I have not read the script's output options yet (`not_run`): I will check that it prints `planner_evidence` before asking for the go.
- A full smoke job (GPU) is not needed for the diagnosis; it is needed only to confirm the end-to-end record, a later decision.

## Build, attempt 1 (PM answers Q1-Q5 as recommended; pre-mortem adopted)

Progress and results (attempt 1, 2026-10-30):
- Done, code: `requirement_ledger.py` (`PlannerIssue.item`, `PlannerReplyTrace`, `resolve_planner_payload_traced`, models `PlannerAttemptDetail`/`PlannerDetailItem`/`PlannerDetailIssue`/`PlannerDetailUncovered`/`PlannerDetailTruncation`, `analyse_planner_reply` -> `PlannerReplyAnalysis` (outcome, `evidence_fields`), `require_attempt_evidence`, `unparsed_domain_reason`, `PlannerEvidenceIncompleteError`; `PlannerAttemptEvidence.detail` and `.no_detail_reason`, both omitted when absent); `requirement_planner.py` (`_attempt`, `bind_merged_plan`, `_record_attempt`); `merged_vlm_service.py` (both refusal seams, `_record_attempt`); `prompt_enhancement.py`; `planner_attribution.py` (`attempt_label`, `StandingLedger`, deciding attempt, reason from the deciding attempt's detail); `generation_planning.py` (`planner_evidence`: index, label, detail, fail-closed); `generation_pipeline_runtime.py` (`_planner_record` -> `StageFailureError("planner_evidence_incomplete")`).
- Done, tests: `test_planner_attempt_detail.py`, `test_planner_attribution_deciding.py`, `test_planner_attempt_detail_merged.py`, fixture `tests/fixtures/planner_obs/pre_detail_attempts.json`; two existing tests updated (`test_generation_planner` builds a real analysed attempt; `test_planner_attribution_precedence` expects the escalation's own code).
### Pre-mortem answers (Gemini REVIEW.md; each item is a tracked test or a stated reason)

Tests: D = `test_planner_attempt_detail.py`, A = `test_planner_attribution_deciding.py`, M = `test_planner_attempt_detail_merged.py`, P = `test_planner_attribution_precedence.py`.

| Item | Answer |
|---|---|
| 1.1, 1.2 | A `test_a_failed_escalation_is_reported_as_the_escalations_cause`, `test_the_escalation_repair_replaces_the_fallback_reason` (deciding attempt 2 / 3; the repair's code replaces the fallback's) |
| 1.3 | A `test_an_escalation_with_untrusted_coverage_is_attributed_to_claude` |
| 1.4 | A `test_a_primary_arm_attempt_is_the_first_one_and_has_no_standing_ledger`. Difference from the review: `deciding_scope` is `escalation`, not `claude`: `attempt_scope` already maps every `escalation_trigger` (including `primary_vlm_route`) to `escalation` and `vlm_arm.row_arm_label` reads that, so changing it would move arm labels. |
| 1.5 | D `test_merged_binding_records_the_same_detail_as_the_standalone_path` (same detail and outcome from one builder); the attribution is the same function for both |
| 1.6 | `deciding_provider` (the last attempt's provider id) is in the record; `planner_provider` keeps its author meaning. A `test_a_failed_escalation_...` |
| 1.7 | A `test_a_budget_refusal_keeps_the_standing_local_reason` |
| 1.8 | A `test_a_repair_that_drops_a_requirement_decides_with_its_own_code` (the dropped-requirement diagnostic is on the returned ledger, so the existing diagnostics rule applies) |
| 2.1 | D `test_a_parsed_attempt_without_detail_or_reason_is_refused`, `test_the_record_refuses_a_parsed_attempt_that_lost_its_detail`, `test_a_domain_failure_after_parsing_still_records_its_detail` |
| 2.2 | M both seams; `_record_attempt` in `merged_vlm_service` refuses a parsed attempt without detail or closed reason |
| 2.3 | D `test_an_attempt_that_parsed_nothing_is_never_refused_and_has_no_detail` (no `detail` key, a detail on such an attempt is refused) |
| 2.4 | D `test_a_provider_refusal_records_its_code_and_no_detail`; A `test_a_budget_refusal_...` (`escalation_failure_code` kept) |
| 2.5 | A `test_a_deadline_keeps_every_completed_attempt_with_its_detail` |
| 2.6 | D `test_a_bound_overrun_...` (two tests): `truncation` with omitted counts, outcome `domain_failure`, ledger untrusted. No new closed code `planner_payload_too_large`: the existing `domain_failure` outcome is the closed code. |
| 3.1, Gap 2 | The record is evidence, not a replay input: an unlocated excerpt keeps length and sha256 only (PM ruling), so an exact re-run of `resolve_planner_payload` from the record is not possible for those items; their `excerpt_not_found` / `segment_invalid` issue is recorded with item index and segment. D `test_an_unlocated_excerpt_keeps_only_a_length_and_a_hash`. The Step 0 sentence "replays exactly" is withdrawn for unlocated items. |
| 3.2 | D `test_vietnamese_spans_slice_the_prompt_in_either_normal_form` (NFC and NFD; offsets are code-point indices) |
| 3.3 | D `test_the_planner_issue_keeps_its_three_positional_fields` (no tuple unpacking of `PlannerIssue` exists in `src`: it is a dataclass) |
| 3.4 | D `test_items_keep_reply_numbering_and_flag_a_merged_duplicate` (`duplicate_of`, `depends_on` in reply numbering) |
| 3.5 | D `test_the_declared_change_kind_and_edit_flag_are_kept_as_declared` (declared values; the lifting rule is deterministic from `kind`) |
| 3.6 | `depends_on` is recorded sorted and unique (the model refuses otherwise); the resolver's internal set tuples are not recorded. D validators |
| 4.1, 4.2, 4.3 | D `test_no_three_character_prompt_substring_reaches_the_record` (checkpoint 1), `test_uncovered_words_are_spans_...`, `test_the_item_model_has_no_text_field` |
| 4.4 | No diagnostic message is added; the new fields carry codes only. |
| 5.1 | D `test_stored_attempts_without_the_new_fields_still_load_and_keep_their_bytes` with the committed fixture `tests/fixtures/planner_obs/pre_detail_attempts.json` (a ledger dumped in the pre-detail shape) |
| 5.2 | No exact key-set pin of `planner_evidence` exists in the changed suites (the wide run is the proof); the consumers (`vlm_arm`, `run_generation_e2e.py`, `summarize_attributions`) read named keys only: A `test_the_new_keys_do_not_disturb_the_summary` |
| 5.3 | D `test_the_repair_prompt_never_renders_the_item_index` |
| 5.4 | D `test_the_ledger_digest_ignores_the_attempts_and_their_detail` |
| 5.5 | No profile key; `git diff -- configs contracts prompts` is empty |
| 6.1 | D `test_a_maximal_detail_stays_under_the_stored_json_depth` (512 items, depth at most 16, loads under `MAX_STORED_JSON_DEPTH`) |
| 6.2 | Not changed: `plan()` builds a fresh attempt list per call and a resumed job restores the stored plan instead of re-planning; the (provider, kind) uniqueness validator is untouched. |
| 6.3 | D `test_the_same_reply_serialises_to_the_same_bytes`; the builder sorts explicitly and uses no set ordering; the model refuses a non-canonical order |
| 6.4 | A `test_concurrent_plans_keep_separate_attempts` |
| Gap 1 | Resolved by option 2: the service returns the local ledger (`_review_ledger(base=ledger)`), so the attribution reads the deciding attempt's own detail; Claude's diagnostics are not copied. |
| Gap 3 | D `test_advisory_words_leave_the_outcome_succeeded`; the outcome is tied to `BLOCKING_PLANNER_ISSUES`, enforced by the evidence validator |
| Gap 4 | M; also `prompt_enhancement.py` (third direct site) and the provider-error sites of the merged service |
| Checkpoints 1-5 | 1: D scan test; 2: A first test; 3: pin suites in the wide run; 4: `git diff configs` empty; 5: D `test_the_record_refuses_a_parsed_attempt_that_lost_its_detail` |

Review note: the reason literal `provider_domain_error` of Step 0 became `provider_reported` (a provider error can carry any outcome, one test double uses `incomplete_coverage`).

### Configuration audit (CLAUDE.md section 5)

No configuration key is added, removed or read differently, so the per-user-value columns (validated config, example profile, override test, refusal test) are `None`: the task adds no user or deployment choice. Reason: every new bound is derived from an existing cap, and `git diff -- configs contracts prompts` is empty.

| Row | Value in the changed path | Class | Evidence |
|---|---|---|---|
| Detail item bound | `DETAIL_MAX_ITEMS` = `MAX_LEDGER_REQUIREMENTS` (512) | protocol-bound (the reply parser's own cap) | D bound tests |
| Detail issue / uncovered bound | `DETAIL_MAX_ISSUES`, `DETAIL_MAX_UNCOVERED` = 4 x 512 | protocol-bound (evidence-schema size; over it: `truncation` + `domain_failure`, never silent) | D `test_a_bound_overrun_*` |
| Reply size | `requirement_planner.max_response_bytes` (existing profile key) | configurable, unchanged | existing tests |
| Coverage thresholds | `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction` (existing profile keys) | configurable, unchanged; recorded issues follow them (every test builds the service with `UNITS` = 4 / 2 / 0.34, the smoke profile values differ per profile) | A, D service tests |
| Attempt cap | `max_attempts` 4 / `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | configurable / protocol-bound, unchanged | existing `test_planner_attempt_cap` |
| `MAX_EVIDENCE_ATTEMPTS` / `MAX_EVIDENCE_DIAGNOSTICS` | 8 / 8 | protocol-bound, unchanged | existing |
| Attempt labels, absence reasons | `first`, `repair`, `reevaluation`, `fallback`, `escalation`, `escalation_repair`; `no_plan_requested`, `identity_mismatch`, `provider_reported` | protocol-bound wire names | D, A |
| Issue codes / blocking table | `PlannerIssueCode`, `BLOCKING_PLANNER_ISSUES` (moved, not changed) | protocol-bound | existing + A table test |
| Retries, deadlines, paths, models, devices | untouched | n/a | n/a |

- `scripts/r3_a0/planner_only.py` already printed `planner_evidence` through `describe()`, so `detail` and the new attribution keys reach `results.json`. Added `detail_view(prompt, evidence)` (each issue, item and uncovered run read against the case prompt, diagnostic only) and `row["detail_view"]`; tested in `test_r3_a0_scripts.py`.

### Checks (commands run in the worktree through the test-slot limiter, `-n 2`, CPU)

| Check | Result |
|---|---|
| New tests (`test_planner_attempt_detail*.py`, `test_planner_attribution_deciding.py`) + `test_generation_pipeline_runtime`, `test_r3_a0_scripts`, `test_generation_planner`, `test_planner_attribution_precedence`, `test_generation_planner_identity` after the fixture fix | 372 passed |
| Class set A: 199 files that import a changed module, plus the pin suites (`test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_requirement_pins`, `test_runtime_pins`, schema/pin files) | first run 17869 passed, 8 failed, all in `test_generation_pipeline_runtime.py`: hand-built parsed attempts without detail, now refused by design. Fixed in the fixtures (`parsed_evidence`); the file re-run passes (372 above). The other 198 files: not re-run after the fix (no code change touched them since); `not_run`, reason: unchanged bytes. |
| Class set B: `rg -l "configs/" tests` minus set A, minus `tests/integration` (340 files) | 17384 passed, 91 skipped, 4 errors. The 4 errors are collection of `tests/fixtures/precision_entrypoint_probe.py` and `precision_followup_probe.py` (probe scripts that the `configs/` grep listed; they parse argv at import, not tests, untouched by this task). |
| `tests/integration` | `not_run`: the brief names no integration set; CI runs the full suite. |
| `ruff format --check src scripts tests` | `1509 files already formatted` |
| `ruff check src scripts tests` | `All checks passed!` |
| `mypy` (7 changed source files, `--no-incremental`, strict from `pyproject.toml`) | `Success: no issues found in 7 source files` |
| `eol_check.py` | `clean` |
| `git diff --stat -- configs contracts prompts` | empty (no profile moved) |
| Digests | ledger digest ignores attempts (D test); repair prompt unchanged by the item index (D test); the planner prompt, merged contract, request digest and profile pin suites are in set A/B and pass; no pin file changed |

### Mutants (scratch copy `.tmp/planner-obs/mut`, never in place; focused tests = the three new files; `-x`, 2 workers)

| Mutant | Result |
|---|---|
| M1 first issue instead of first blocking issue decides | KILLED |
| M2 item span end off by one | KILLED |
| M3 `depends_on` dropped from the detail | KILLED |
| M5 `planner_evidence` skips the evidence check | KILLED |
| M6 the standing ledger's diagnostics decide again | KILLED |
| M7 `standing_ledger` omitted | KILLED |
| M8 merged refusal seam drops the detail | KILLED |
| M12 `_attempt` forgets the detail | KILLED |

8 of 8 killed. Replays of old mutants: none (new code).

### Not done / `not_run`
- Docs (README, `docs/`, planner note, `scripts/r3_e2e/README.md` record keys): at acceptance, per decision 113.
- No paid call, no GPU, no model; `ANTHROPIC_BASE_URL` unset; no `.secrets/` access; no Git write.
- Live Haiku behaviour and the V18 prompt example: out of scope.
- Review round (decision 130 pre-mortem was adopted above; the code reviewers are the PM's).

## T-PLANNER-OBS review 1 (reviewer 2 of 2, Claude Sonnet 5.5; `git diff db7645e0..0e98c189`; decision 112 single pass)

Setup: project `.venv`, `PYTHONPATH` = worktree `src` (import origin asserted), `ANTHROPIC_BASE_URL` unset, CPU, no paid call, no source edit, no Git write. Probes and mutants ran from `.tmp/planner-obs-rev2/` (scratch copy for mutants, removed after).

### Findings (most severe first)

**F1 - P1 - three ratchet tests fail: new caps/defaults are unclassified (CLAUDE.md section 5 "unclassified literal fails the task"; CI red).** Evidence `reproduced`:
`pytest tests/unit/test_le_cap_ratchet.py tests/unit/test_bound_scope_ratchet.py` -> 3 failed, 16 passed.
- `test_le_cap_ratchet::test_every_cap_is_classified` and `::test_counts_match`: `requirement_ledger.py::PlannerDetailItem::excerpt_length::MAX_LEDGER_TEXT` (`le=`) has no row (302 rows vs 303 found).
- `test_bound_scope_ratchet::test_every_bound_is_classified`: `default-number::...PlannerDetailTruncation::omitted_items|omitted_issues|omitted_uncovered::default=0`.
Expected: green (the author's audit says "unclassified literal: none"; the author's sets A and B did not include these two ratchets). Bug class: the changed-path literal inventory was not run against the scanners that own it. Sibling forms probed: `max_length=DETAIL_MAX_*` and `ge=` are not scanned (only `le`/`maximum`/numeric defaults); no other new row is missing.
Minimal fix: drop `default=0` on the three `PlannerDetailTruncation` fields (every constructor passes all three) or add three rows; add one `protocol-bound` row to `tests/support/le_cap_inventory.json` (`ge=1`, total 303, `by_class.protocol-bound` 239). Then re-run both ratchets.

**F2 - P2 - `standing_ledger` is wrong on the merged route: it names the final review code, not the 2B attempt, and the wrong provider.** Evidence `reproduced` (`probe_merged.py`, attempts built with the real `analyse_planner_reply`, ledger from the real `merged_review_ledger` exactly as `merged_vlm_service._outcome` calls it, `standing=None`):
- Input: 2B attempt `incomplete_coverage` (blocking `segment_not_atomic`), Haiku `fallback` `incomplete_coverage` (blocking `segment_uncovered`).
- Observed: `untrusted_reason=planner_segment_uncovered` (right), `standing_ledger={"provider":"claude_haiku","reason":"merged_vlm_unavailable","cause":"unclassified"}`.
- Expected: `{"provider":"local","reason":"planner_segment_not_atomic","cause":"model"}`, the 2B's own code, which its detail holds.
Root cause: `attribute_ledger` judges the local attempts with `_reason_of(ledger, local)`, which reads `ledger.diagnostics`; on the merged route the ledger is the structured base plus the wrapper `merged_vlm_unavailable`, not the 2B's ledger, and `planner_provider_label(ledger)` falls back to the last ledger-bearing attempt (Haiku). Same wrong result when Haiku ends with a refusal or a failed attempt after a 2B `incomplete_coverage` on the merged route. The planner-service route is right (local ledger stands). No test covers 2B-then-Haiku on the merged route (the merged tests assert the detail only). Impact: the new field this task adds misattributes exactly the case the paid diagnostic should explain; `untrusted_reason` itself is correct.
Minimal fix: when the last local attempt carries detail with a blocking issue and the ledger is not authored by a local provider (`_authored_by`), use `planner_<first blocking code>` and the label `local` for `standing_ledger`; add a merged-route attribution test (2B then Haiku, and 2B then Haiku refusal).

**F3 - P3 - `DETAIL_MAX_ISSUES` / `DETAIL_MAX_UNCOVERED` are not "derived from the payload cap"; a long real prompt overruns them.** `reproduced` (`probe_bounds.py`): a 49,289-character prompt of 2,100 sentences and a one-item reply -> `issue_count=2100`, `omitted_issues=52`, outcome `domain_failure`; base gives `incomplete_coverage`. Segment-level issues scale with prompt segments, not with the 512-item reply cap. Still fail-closed (`truncation` recorded, untrusted, never silent, no pass changes), but the path differs from base (no repair feedback for such a prompt) and the audit row's reason "protocol-bound, derived from the payload cap" is inaccurate. Fix: restate the row (bound by the prompt character limit) or size the issue bound from the segment count; decide whether a prompt that large should still repair.

**F4 - P3 - `planner_only.detail_view` writes prompt text into `results.json`** (`scripts/r3_a0/planner_only.py` `detail_view`: `prompt[start:end]` for every issue, item and uncovered run). The brief's invariant is that no prompt text reaches the `planner_only.py` output. Mitigations: the prompt is the registered A0 case text the script already holds, and `describe()` already writes `excerpts` (ledger excerpts = prompt text) to the same row before this change, so no new class of content; the unlocated items show only `unlocated_length`. PM ruling needed: keep (diagnostic, registered prompts) or add an explicit opt-in flag; either way document it, because the task text and the privacy claim say "payload-free". `describe()` also lets `PlannerEvidenceIncompleteError` turn the whole case into `status=error` (the paid reply is lost); intended fail-closed, worth a note before the paid run.

**F5 - P3 - untested guard.** Mutant MA (`_authored_by` guard in `planner_attribution._reason_of` forced true -> blocking code always decides) survived the three new test files (128 passed). The branch where the escalated ledger is authored by the last attempt (2B schema failure, then Haiku `incomplete_coverage`; `ledger = escalated`) has no test pinning that diagnostics decide. Add one or remove the guard.

**F6 - P3 (judgement, no defect) - `deciding_scope` stays `escalation` for the Haiku primary route.** Accepted: `vlm_arm.row_arm_label` reads `attempt_scope` semantics and `attempt_label` already says `first` for that attempt, so the record is not ambiguous. Cheap improvement: record `deciding_label` (the attempt's label) beside `deciding_scope`; not needed to fix.

### Verified clean (no finding)
- **Privacy:** probe `probe_privacy.py` (Vietnamese NFC and NFD, English, Thai, Chinese; located head, unlocated excerpt echoing the prompt plus a typo, a whole-prompt non-atomic excerpt, a dependency) -> no 3-character prompt or excerpt substring in any key or value of the dumped detail except enum-word coincidences (`ing`/`nde`/`und` inside `depends_on`, `excerpt_not_found`); the unlocated item holds `excerpt_length` and `excerpt_sha256` only; all spans inside the prompt and slice correctly in both normal forms. A lone surrogate in an excerpt is refused by the payload model before the hasher (`probe_surrogate.py`). No exception message built here carries text. The sha256 of an unlocated excerpt is a PM ruling (a dictionary attack on a short hash is the only theoretical channel).
- **Fail-closed:** all 17 constructor sites of `PlannerAttemptEvidence` in `src` checked: parsed outcomes go through `analyse_planner_reply`/`bind_merged_plan` or carry a closed `no_detail_reason`; `_record_attempt` (planner and merged) and `planner_evidence` both refuse; mutant MC (domain failure exempt from `require_attempt_evidence`) KILLED. Truncation -> `truncation` + `domain_failure`, no ledger (probe F3). No path changes trusted/untrusted: the truncation path is untrusted like the base; `candidate_ledger_from_reply` returns `None` for it.
- **Attribution:** 2B only (`local`, no standing), 2B then Haiku on the planner service (Haiku code decides, 2B under standing), escalation repair, budget refusal, Haiku primary route (`first`, no standing) match the tests and code; merged route decides right but standing wrong (F2).
- **Compatibility:** old attempts load and keep bytes (committed fixture test passes); resume restores the stored plan with `evidence=None`, so `planner_evidence` is not called on old stored attempts (`generation_pipeline.py:2943`); ordering is canonical (validator-enforced; mutant MK flipping the issue sort key KILLED); `depends_on` and `duplicate_of` use pre-dedup reply indices (`resolve_planner_payload_traced`, `analyse_planner_reply`).
- **Config (decision 315):** `git diff db7645e0..0e98c189 -- configs contracts prompts` empty; no new key, no `Literal` pin, no `le=` on a deployment value (the one new `le=` is a text bound, see F1 for its missing row).
- **Digests/pins:** no digest or manifest pin file moved (only `tests/fixtures/planner_obs/pre_detail_attempts.json` is new under fixtures); `MANIFEST.json` is a Sprint 6 record, not checked here. The two ratchet inventories are the only pins the change breaks (F1). Ledger digest still ignores attempts (author test).
- **Hypothesis:** the new property tests ran under `--hypothesis-profile=explore` inside the 254-test delta run: pass.
- **The "4 collection errors" in `tests/fixtures/`:** predate the change. `precision_entrypoint_probe.py` and `precision_followup_probe.py` are argv-parsing scripts (collection raises `AssertionError: -o` / `case`); the diff touches no file there except the new JSON; last change of those files is 50ca2801. I reproduced two of the four; the other two names were not run.

### Commands and results
| Command | Result |
|---|---|
| delta: `test_planner_attempt_detail*.py`, `test_planner_attribution_deciding.py`, `test_planner_attribution_precedence.py`, `test_r3_a0_scripts.py`, `--hypothesis-profile=explore`, `-n 2` | 254 passed |
| `test_le_cap_ratchet`, `test_bound_scope_ratchet`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` | 285 passed, **3 failed** (F1) |
| `probe_privacy.py`, `probe_bounds.py`, `probe_merged.py`, `probe_surrogate.py` | see F2, F3 and the clean list |
| `tests/fixtures/precision_*_probe.py` collection | 2 errors reproduced, unrelated |

### Mutants (scratch copy, focused: the four planner/attribution test files, `-x`, 2 workers)
| Mutant | Result |
|---|---|
| MA `_authored_by` guard always true | **SURVIVED** (F5) |
| MC `require_attempt_evidence` exempts `domain_failure` | KILLED (`test_a_parsed_attempt_without_detail_or_reason_is_refused[domain_failure]`) |
| MK issue sort key flipped (`item is not None`) | KILLED (`test_a_detail_with_inconsistent_counts_or_a_text_field_is_refused`) |

### Not run
Full suite, integration tests, `ruff`/`mypy` (author's once), the other pin suites of set A that the author ran (not repeated, no change to them), GPU, paid calls, real Haiku behaviour.

### Verdict
Blocks on F1 (P1, CI red) and F2 (P2, wrong standing record on the merged route). F3-F6 non-blocking. A delta re-review needs: both ratchets green, a merged-route standing test, F5 resolved or the guard removed.

## Fix 1 (attempt 2: the deduplicated review list of attempt 1; fresh worker, 2026-10-30)

Setup: project `.venv`, `PYTHONPATH` = worktree `src`, `ANTHROPIC_BASE_URL` unset, CPU, no paid call, no Git write, no `.secrets/`. Tests through the slot limiter, `-n 2`.

| Finding | Fix | Test |
|---|---|---|
| F1 (P1) ratchets | `PlannerDetailTruncation` counts required (no `default=0`); one `protocol-bound` row for `PlannerDetailItem.excerpt_length` (`le=MAX_LEDGER_TEXT`) in `tests/support/le_cap_inventory.json` (total 303, protocol-bound 239); `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` regenerated with `render_markdown` (the ratchet compares it byte for byte; row numbers shift by one, hence the larger diff). No ratchet relaxed. | `test_le_cap_ratchet`, `test_bound_scope_ratchet` green; `test_a_truncation_record_refuses_a_missing_count[3]` |
| F2 (P2) standing ledger | `planner_attribution._standing_reason` and `_attempt_provider_label`: the provider is bound to the last local attempt (the producer); the reason is read from that attempt (first blocking code, else its outcome code) when the returned ledger is not authored by it and is not COMPLETE. An authored or COMPLETE ledger keeps the diagnostics reading, so the planner-service route is unchanged. Covers Gemini finding 2 (zero requirements). | new `test_planner_attribution_standing.py`: merged 2B then Haiku (reviewer probe: `{local, planner_segment_not_atomic, model}`), merged 2B then Haiku refusal, merged 2B schema failure (`local_schema_failure`), review ledger without requirements, service ledger without requirements, COMPLETE ledger without requirements (`coverage_not_trusted`) |
| F3 (P3) bound audit row | Comment at `DETAIL_MAX_*` restated: the issue and uncovered bounds are chosen as 4 x the item cap, not derived from a payload limit; segment-level issues scale with the prompt, so a very long prompt (about 49k characters, 2100 sentences; reviewer probe) overruns them. Class `protocol-bound` (evidence-record size bound). Behaviour kept: `truncation` + `domain_failure`, untrusted, never silent. The difference from base for such a prompt (no repair feedback) is stated here, not changed. | existing `test_a_bound_overrun_*` |
| F4 (P3) | PM ruling written into the `planner_only.py` docstring (local diagnostic of our pre-registered prompts; unlocated items `text: None`). No code change. | existing `test_r3_a0_scripts` |
| F5 (P3) guard | Kept (live branch) and pinned: an escalation-authored ledger whose diagnostics differ from the first blocking code. Mutant MA killed. | `test_diagnostics_decide_when_the_escalation_authored_the_returned_ledger` |
| F6 | Accepted as is. | n/a |

Configuration audit delta: no key, profile or contract changed (`git diff -- configs contracts prompts` empty). Rows changed: `DETAIL_MAX_ISSUES` / `DETAIL_MAX_UNCOVERED` = `protocol-bound` with the corrected reason above; `PlannerDetailItem.excerpt_length` `le=MAX_LEDGER_TEXT` = `protocol-bound` (the parser already caps an excerpt at that length); the three `default=0` fields are removed, so no unclassified literal remains in the changed path.

Sibling sweep (decision 130, bug class "the standing record taken from the returned ledger"): planner-service 2B then Haiku (`test_a_failed_escalation_is_reported_as_the_escalations_cause`, unchanged result), Haiku primary (`..._has_no_standing_ledger`), budget refusal (`test_a_budget_refusal_keeps_the_standing_local_reason`), merged 2B then Haiku, merged 2B then refusal, merged 2B failure without detail, requirement-less review and service ledgers, COMPLETE ledger, escalation-authored ledger (MA). Sibling form probed and left: the merged wrapper code `merged_vlm_unavailable` is not in `WRAPPER_DIAGNOSTICS`, so it still shows as the top-level `untrusted_reason` when the deciding attempt is local and has no blocking detail. That is unchanged and outside this brief; noted for the PM.

Checks: standing, deciding, precedence, detail and merged tests, both ratchets, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the pin suites and the importers of the changed modules (24 files): 1486 passed. `ruff format --check src scripts tests`: `1510 files already formatted`. `ruff check src scripts tests`: `All checks passed!`. mypy (planner_attribution, requirement_ledger): `Success: no issues found in 2 source files`. `eol_check`: clean.

Mutants (scratch copy, focused: standing, deciding, precedence tests): MA authored guard always true KILLED; M1 standing ignores authorship KILLED; M2 provider = ledger label KILLED; M3 provider = deciding attempt KILLED; M4 COMPLETE clause dropped SURVIVED at first, then KILLED by `test_a_complete_standing_ledger_keeps_its_coverage_reason_without_requirements`; M5 no-detail fallback returns `None` KILLED; M6 attempt code instead of blocking code KILLED; M7 `default=0` restored KILLED. 8 of 8 killed (M4 after a test was added).

`not_run`: full suite and `tests/integration` (CI), files of set A that do not import a changed module (unchanged bytes), GPU, paid calls, docs (at acceptance, decision 113).

## T-PLANNER-OBS re-review 1 (reviewer 2, Claude Sonnet 5.5; `git diff 0e98c189..21a29259`; decision 112 step 4, delta only)

Setup: HEAD `21a29259`, project `.venv`, `PYTHONPATH` = worktree `src`, `ANTHROPIC_BASE_URL` unset, CPU, no paid call, no Git write. Probes in `.tmp/planner-obs-rev2/`; mutants on a scratch copy (removed).

**Verdict: PASS.** No P0-P2 finding. Two P3 notes.

| Finding | Status | Evidence |
|---|---|---|
| F1 (P1) ratchets | fixed | `PlannerDetailTruncation` counts are required (`requirement_ledger.py:301-303`); one `protocol-bound` row for `PlannerDetailItem.excerpt_length` (303 rows, protocol-bound 239); `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` regenerated (the ratchet compares it byte for byte). `test_le_cap_ratchet` and `test_bound_scope_ratchet` green in my run. |
| F2 (P2) merged `standing_ledger` | fixed | `probe_merged.py` replayed: `standing_ledger={"provider":"local","reason":"planner_segment_not_atomic","cause":"model"}`; `untrusted_reason=planner_segment_uncovered` unchanged; Haiku-only still `standing_ledger: null`. Code: `_standing_reason` and `_attempt_provider_label` (`planner_attribution.py`): provider bound to the last local attempt, reason from its detail unless the ledger is authored by it or COMPLETE (planner-service route unchanged; its tests unchanged and green). |
| F3 (P3) bound row | fixed | comment at `DETAIL_MAX_*` restated; `probe_bounds.py` replayed: unchanged behaviour (2100 sentences -> `truncation` + `domain_failure`), now documented. |
| F4 (P3) | fixed as ruled | `planner_only.py` docstring only; `unlocated` items show `text: None`. |
| F5 (P3) guard | fixed | new `test_diagnostics_decide_when_the_escalation_authored_the_returned_ledger`; mutant MA now KILLED. |
| F6 | accepted | n/a |

No regression in the changed lines: delta + ratchets + `test_config_key_effect` + `test_evidence_hash_scopes` + `test_json_depth` + `test_r3_a0_scripts` + the five planner test files (`--hypothesis-profile=explore`, `-n 2`): **552 passed**. `git diff 0e98c189..21a29259 -- configs contracts prompts`: empty. No pin file moved.

Mutants (scratch copy, focused: standing, deciding, precedence tests): MA killed; NB (`_standing_reason` drops the blocking-code branch) killed; **L0** (`_standing_reason` reads `local[0]` instead of `local[-1]`) **SURVIVED** (94 passed).

**P3-a (test gap, non-blocking):** no test has two local attempts with different blocking codes before an escalation, so reading the first local attempt instead of the last (L0) goes unnoticed. The merged route allows a 2B normal attempt plus a repair/reevaluation. Fix: one test, 2B `segment_not_atomic` then 2B repair `segment_uncovered`, then Haiku; expect standing reason from the repair.

**P3-b (the implementer's open note; judgement: acceptable, P3, not a P0-P2):** `merged_vlm_unavailable` is not in `WRAPPER_DIAGNOSTICS`, so on the merged route a *local* last attempt decides through the ledger diagnostics. `probe_merged_local.py`: 2B-only merged failure with blocking detail -> `untrusted_reason=merged_vlm_unavailable`, `untrusted_cause=unclassified` (also for a 2B schema failure, where `local_schema_failure` is more specific). Why it is not a blocking wrong result for this task: (1) identical to the base behaviour (not a regression of the fix); (2) the paid diagnostic (`planner_only.py`) runs `RequirementPlannerService`, whose wrapper `trusted_ledger_incomplete` is already excluded, so it never produces this reason; (3) the attempt list still carries the 2B's blocking code in `detail`, and the escalation cases (the smoke 517 shape) are correct. It does leave `untrusted_cause=unclassified` instead of `model` for merged 2B-only failures in job records, so fix it before a merged-route smoke is read by cause: either add `merged_vlm_unavailable` to `WRAPPER_DIAGNOSTICS` and let a local last attempt with a non-authored ledger use its first blocking code (as `_standing_reason` does), with a precedence test for the merged shape.

Not run: full suite, `tests/integration`, ruff/mypy (author's), GPU, paid calls.

## Fix 2 (round 2: the two P3 items of re-review 1; implementer, 2026-10-30)

Setup: project `.venv`, `PYTHONPATH` = worktree `src` (origin asserted), `ANTHROPIC_BASE_URL` unset, CPU, no paid call, no Git write.

| Item | Change | Test (`test_planner_attribution_standing.py`) |
|---|---|---|
| P3-a (L0) | No source change; one test with two local attempts (2B `segment_not_atomic`, 2B repair `segment_uncovered`) then a Haiku budget refusal: standing reason is the repair's. | `test_the_standing_reason_is_the_last_local_attempts_not_the_first` |
| P3-b | `planner_attribution._reason_of`: a local last attempt with an incomplete reply and a blocking detail now decides with its own first blocking code when the returned ledger is not authored by it **and** carries the merged review marker (`MERGED_REVIEW_DIAGNOSTIC` = `merged_vlm_unavailable`); shared helper `_unowned_blocking_reason` (also used by `_standing_reason`). `merged_vlm_unavailable` stays the reason only where no local attempt names a blocking code (schema failure) and is now in `LEDGER_CAUSE_TABLE` as `prompt_or_system`. Trust and pass/fail are untouched (only the reason/cause strings of an untrusted ledger change). | reviewer probe `probe_merged_local.py` as `test_merged_route_local_attempt_with_a_blocking_detail_decides_with_its_code` (`planner_segment_not_atomic`, `model`, no standing) and `test_merged_route_local_schema_failure_keeps_the_review_marker_with_an_explicit_cause`; also `test_the_last_local_attempt_decides_on_the_merged_route`, `test_the_merged_review_marker_is_the_services_wire_name_and_is_in_the_table`, `test_the_attribution_never_changes_the_trust_of_a_merged_ledger` |

Decisions to confirm (PM): (1) the marker gate. The re-review suggested adding the marker to `WRAPPER_DIAGNOSTICS`; the brief keeps it as the reason for the schema-failure shape, so it is not added. The blocking-code reading is gated on the marker because the planner-service route pins the other behaviour (`test_a_deadline_after_a_local_attempt_keeps_that_attempts_cause`: local incomplete plus a deadline diagnostic gives `local_incomplete_coverage`); my first, ungated version failed that test and was narrowed. (2) The explicit cause of `merged_vlm_unavailable` is `prompt_or_system` ("the planning step was unavailable"): it blames neither the model nor a prompt, but a 2B schema failure behind it is a model-side event whose own code `local_schema_failure` stays visible in `attempt_sequence`. A one-line change to `_UNCLASSIFIED` or `_MODEL` in the table if the PM prefers.

Configuration audit delta: none (no key, profile or contract; `git diff -- configs contracts prompts` empty). New literal: `MERGED_REVIEW_DIAGNOSTIC = "merged_vlm_unavailable"`, `protocol-bound` (wire name of the merged service's review marker; a test pins equality with `MERGED_VLM_UNAVAILABLE`).

Sibling sweep: planner-service local-only incomplete plus deadline (unchanged, `precedence` test), planner-service escalation shapes (`deciding` tests, unchanged), merged 2B-only (new), merged 2B repair (new), merged schema failure (new), merged 2B then Haiku and refusal (fix 1 tests, unchanged).

Checks: standing, deciding, precedence, detail, merged tests, ratchets, config/digest/depth suites, pin suites and the importers of the changed modules (24 files): 1492 passed. `ruff format --check src scripts tests`: `1510 files already formatted`; `ruff check`: `All checks passed!`; mypy (`planner_attribution.py`): `Success: no issues found in 1 source file`; `eol_check`: clean.

Mutants (scratch copy, focused: standing, deciding, precedence tests): L0 first local attempt KILLED; N1 marker gate removed KILLED (by the planner-service deadline test); N2 local attempts not read on the merged route KILLED; N3 marker classed `model` KILLED; N4 local decider reported as non-local (spurious standing) KILLED; N5 authorship guard dropped KILLED. 6 of 6 killed.

`not_run`: full suite and `tests/integration` (CI), files that do not import a changed module (unchanged bytes), GPU, paid calls, docs (at acceptance).

## Fix 3 (PM round 3: merged-route parity with the standalone route, pre-mortem 1.5; implementer, 2026-10-30)

Setup: project `.venv`, `PYTHONPATH` = worktree `src`, `ANTHROPIC_BASE_URL` unset, CPU, no paid call, no Git write.

Change (`planner_attribution._reason_of`): behind the merged review marker, a local last attempt that did not succeed no longer reads the marker as its reason; the marker is skipped in the diagnostics reading, so the existing precedence falls to the attempt (`local_<failure code or outcome>`), exactly what the standalone route's wrapper-free reading gives. The marker (cause `prompt_or_system`, round 2) stays the reason only with no attempt, a succeeded local attempt, or an escalation that left no blocking code. A local attempt with a blocking detail still reports its first blocking code (fix 2). Trust and pass/fail untouched: only the reason and cause strings of an already untrusted ledger change.

Tests (`test_planner_attribution_standing.py`): `test_merged_route_local_failure_reads_like_the_standalone_route` for 10 local outcomes (schema, domain/identity_mismatch, response with no code, response `service_unavailable`, response `truncated_response`, provider failure, deadline, rate limited, safety blocked, incomplete without detail), each comparing code, cause, scope and standing against the same attempts behind the standalone wrapper `trusted_ledger_incomplete` and against `LEDGER_CAUSE_TABLE` (schema and domain are `model`); `test_the_merged_marker_stays_the_reason_with_no_local_attempt`, `..._when_the_local_attempt_succeeded`, `..._when_an_escalation_left_no_blocking_code`. The fix-2 schema-failure test (which pinned the marker) was replaced by the parity cases.

Configuration audit delta: none (no key, profile or contract; no new literal).

Sibling sweep: planner-service local-only and deadline shapes (`precedence` tests, unchanged and green), escalation shapes (`deciding` tests), merged 2B-only with blocking detail, 2B repair, 2B then Haiku and refusal (fix 1 and 2 tests), standing reasons (`_standing_reason` unchanged).

Checks: standing, deciding, precedence, detail and merged tests, ratchets, config/digest/depth suites, pin suites and the importers of the changed modules (24 files): 1504 passed. `ruff format --check src scripts tests`: `1510 files already formatted`; `ruff check`: `All checks passed!`; mypy (`planner_attribution.py`): `Success: no issues found in 1 source file`; `eol_check`: clean.

Mutants (scratch copy, focused: standing, deciding, precedence tests): P1 marker always a reason KILLED (parity case `local_rate_limited`); P2 succeeded local attempt skips the marker KILLED; P3 escalation read through the marker SURVIVED at first (the test used a succeeded escalation), then KILLED after the test used an incomplete escalation without detail; P4 marker always skipped KILLED (no-attempt case). 4 of 4 killed.

`not_run`: full suite and `tests/integration` (CI), files that do not import a changed module (unchanged bytes), GPU, paid calls, docs (at acceptance).

