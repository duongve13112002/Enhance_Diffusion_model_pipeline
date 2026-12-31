> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PF-FALLBACK: preflight prompt check for an enhancement fallback (decisions 439 B, 442; R-261 T-prompt)

Role: implementer (dev-medium). Worktree `.tmp/worktrees/r3-pf-fallback`, branch `r3-pf-fallback-20261022`, base `20eb51fd`. Trivial: no. Status: attempt 1 implemented, awaiting review (two reviews, high-risk class). Not committed.

## Fix round 1 handoff (done; the list below is what was fixed)

Labels: **Current status:** fix round 1 implemented and self-reviewed on top of `9feca206`; not committed. **What was already done:** the class fix, tests, Ruff, mypy, mutants, smoke re-run (below). **What the next agent must do:** re-review only the delta (`_check_fallback_prompt`, new `_bind_roster_to_trim`, the two fixtures, the new tests); then the PM integrates and adds the two fields to the ignored root 439 YAML; docs once at acceptance. **What must not be repeated:** the attempt-1 mutants M1-M3, M6, M8, M10 (lines unchanged), the scopes analysis (no `src` change this round).

Changes (only `scripts/r3_e2e/preflight_check.py` and tests; `src` untouched, so the scopes answer stands: no requalification):
- `_check_fallback_prompt` reads `prompt.send_references`: it must be a strict bool equal to `bool(roster_text)` and `bool(roster ids)`, else `prompt_binding_mismatch` with field `send_references`. An absent roster (pre-change job) now passes plain only with send false, generator = original and an empty trim.
- New `_bind_roster_to_trim`: whenever `retrieval` is present it needs `bundle_sha256` and a verifying `reference_trim` (`reference_trim_problem`), and `list(roster ids) == trim.sent`, also when both are empty (else `prompt_roster_unbound`). A record with no retrieval stage binds only an empty roster. Send true with an empty `trim.sent` therefore FAILs, as does send false with a non-empty trim.
- Fixtures: `send_references` added to `good_job` (true) and `real_job` (false); `fallback_dir` sets it from the roster.
- Tests (new, in `test_r3_e2e_preflight_fallback.py`): Sonnet probe 1 and 2; Gemini F-02 (roster absent and empty) and F-03 (corrupted digest, empty roster); siblings: send false + non-empty roster, send false + non-empty trim (absent and empty roster), send true + empty roster + empty trim, roster + empty trim, retrieval without a bundle, no retrieval stage (plain passes, composed FAILs), send as `None`/`"true"`/`1`/`0`/`[]`/`{}`, pre-change plain with a non-empty trim; and the F-01 ruling test.
- PM ruling recorded (Gemini F-01, not blocking): a plain fallback is not read from the plan; it is proven by the three equal hashes (generator = `original_prompt_sha256` = request `prompt_sha256` = lineage `original_prompt_sha256`). `test_a_plain_fallback_passes_without_a_plan_only_when_the_three_hashes_are_equal` shows missing and foreign plans pass only then, and any one differing hash (or a different generator hash) FAILs `prompt_binding_mismatch`.
- Behaviour consequence (PM to read): retrieved references that the runtime did not send into the prompt (`prompt_image_index_conflict`, `roster_over_budget`, cloud references forbidden: send false, trim non-empty) now FAIL `prompt_roster_unbound`. Those jobs are also capped by the runtime.

Checks (fix round): focused tests `test_r3_e2e_preflight_fallback`, `test_r3_e2e_preflight`, `test_evidence_hash_scopes`, `test_generation_pipeline_runtime` (`-n 2`): 436 passed. `ruff check` All checks passed; `ruff format --check` 3 files already formatted; mypy (script and new test file, `--explicit-package-bases`): Success: no issues found in 2 source files (CI target `src/image_correction` is unchanged this round). Mutants on changed lines, all killed: N1 send check dropped, N2 bool type not required, N3 trim bound only for a non-empty roster, N4 absent retrieval skips the comparison, N5 absent-roster generator check dropped, N6 send order ignored (replay of M4), N7 trim digest not verified, N8 empty-roster generator check dropped (replay of M9). Smoke re-run (read-only): unchanged, FAIL only `prompt_roster_unrecorded` (pre-change job). Full suite: `not_run` (worktree rule). Configuration audit: no new configurable value this round; the two fields and their rows from attempt 1 are unchanged.

## Fix round 1 plan (as received; PM list from the two reviews of `9feca206`)

- Class: send / roster / trim consistency unchecked when the roster is empty (Sonnet P2 = Gemini F-02..F-05). Fix: `_check_fallback_prompt` reads `prompt.send_references` (strict bool, equal to `bool(roster_text)`, else `prompt_binding_mismatch` field `send_references`); an absent roster passes plain only with send false; `reference_trim` bound whenever `retrieval` is present (digest + `list(roster ids) == trim.sent`, also when both are empty); `send_references` added to the `good_job`/`real_job` fixtures; tracked tests for both Sonnet probes, Gemini F-02/F-03 and the sibling forms.
- PM ruling (not blocking): Gemini F-01, a plain fallback is not read from the plan. When the generator hash equals `original_prompt_sha256`, which equals the request's `prompt_sha256` and the lineage's, the plain case is proven by hash binding; the plan text adds nothing and a foreign plan cannot change that result. Kept as is; one test shows a plain fallback with a missing plan passes ONLY when the three hashes are equal.
- Consequence to report: a legitimate runtime state with retrieved references that were not sent (`prompt_image_index_conflict`, `roster_over_budget`, cloud references forbidden: send false, trim.sent non-empty) now FAILs `prompt_roster_unbound` (those jobs are also capped).

## Handoff (attempt 1)

Labels: **Current status:** implemented and self-reviewed; focused tests, Ruff, mypy, 8 mutants done; the full suite was not run (worktree rule). **What was already done:** everything below. **What the next agent must do:** two fresh reviews of the diff (evidence binding), then the PM integrates, adds the two fields to the ignored root `configs/evaluation/r3-preflight-439.local.yaml`, and updates docs once at acceptance. **What must not be repeated:** Step 0 research; the scopes check; the 8 mutants unless the changed lines move.

### Fail-closed allowlist invariant

A `fallback` job's `prompt` check PASSES only when ALL hold; every other state FAILs with a named code:
1. `lineage.reason` is in `allowed_fallback_reasons` (else `prompt_fallback_reason_not_allowed`).
2. `record.caps` is a list of strings holding `CAP_ENHANCEMENT_UNAVAILABLE` (missing field: `field_missing`; cap absent: `prompt_fallback_cap_missing`).
3. `prompt.enhanced_prompt_sha256` and `lineage.enhanced_prompt_sha256` are null (`prompt_fallback_enhanced_present`).
4. Either `lineage.roster` is absent or empty and `generator == original` (`prompt_fallback_plain`; absent and generator differs: `prompt_roster_unrecorded`), or `generator == sha256(compose_prompt(original_text, roster_text))` (`prompt_fallback_composed`) where
   - `roster_text` is recomputed by `recompute_roster` from `lineage.roster` with the one `compile_generation_roster`; a basis the runtime could not write (shape, style, subject not whitespace-collapsed or with a control character or over 256 chars, empty or duplicate asset id, roster the compiler refuses) is `prompt_roster_invalid`;
   - the roster asset ids equal `retrieval.reference_trim.sent` in order and the trim digest verifies (`reference_trim_problem`), else `prompt_roster_unbound`;
   - `original_text` is the case text of the nearest `plan_file_name` copy whose UTF-8 SHA-256, taken as stored with no Unicode, line-ending or whitespace folding, equals `original_prompt_sha256`; a missing, unreadable, malformed or non-matching plan is `prompt_plan_unbound` with `reason`;
   - a generator hash that is neither is `prompt_binding_mismatch` (also an empty roster with a composed prompt, a roster with a plain prompt, a changed style).

Two codes beyond the PM list: `prompt_roster_invalid` and `prompt_roster_unbound` (needed to name the invalid-basis and trim-mismatch refusals).

### Changed files

- `src/image_correction/generation_prompt_composition.py` (new): `compose_prompt`, `roster_basis`, `recompute_roster`, `RosterBasisError`, `ROSTER_LINEAGE_KEY`. Imports only `generation_references`; `compile_generation_roster` is called with `GenerationReferenceRecord.model_construct(roster_index, subject)` stand-ins (the compiler reads only those two attributes).
- `src/image_correction/generation_pipeline_runtime.py`: `compose` uses `compose_prompt`; `_prepare_prompt` records `lineage["roster"] = {style, sent: [{reference_asset_id, subject}]}` (empty `sent` when `send` is false). Record only: the generator prompt is unchanged (tests assert it).
- `scripts/r3_e2e/preflight_check.py`: `allowed_fallback_reasons`, `plan_file_name` (required), `check_prompt(job, config, job_dir)`, `_check_fallback_prompt`, `_plan_original_text`; `CAP_ENHANCEMENT_UNAVAILABLE` imported from `generation_pipeline`.
- `configs/evaluation/r3-preflight.example.yaml`: the two fields. The ignored root `r3-preflight-439.local.yaml` is NOT edited: `StrictModel` forbids extra keys, so the root runner (old code) would refuse it until the PM merges. It needs `allowed_fallback_reasons: [candidate_ledger_structured_incomplete]` and `plan_file_name: plan.json` (the verified scratch copy: `.tmp/r3-pf-fallback/preflight-439-smoke.yaml`).
- Tests: new `tests/unit/test_r3_e2e_preflight_fallback.py` (83 tests incl. the attack catalogue and two Hypothesis properties); `test_r3_e2e_preflight.py` (config text, four expectations moved from `prompt_unenhanced` to `field_missing`/`prompt_fallback_reason_not_allowed` because the old fallback record has no `caps` field); `test_generation_pipeline_runtime.py` (+5 roster-record tests).

### Scopes and GPU requalification

There is no `scopes.py`; the evidence scopes are the source-hash lists (`qwen21_qualification`, `flux2_private_http`, `images_edit_served_evidence`, `gemini_reference_smoke`) checked by `tests/unit/test_evidence_hash_scopes.py`. `generation_references.py` is in all four, so it was left untouched: the new helper is a separate module outside every closure, and `generation_pipeline_runtime.py` is in none. `test_evidence_hash_scopes.py` passed (554-test run). The runtime change is record-only. **No scope hash changes, so no GPU requalification follows.** Jobs written before this change carry no `lineage.roster` (composed ones FAIL `prompt_roster_unrecorded`, known).

### Checks (actual)

| Check | Result |
|---|---|
| New file, 83 tests | 83 passed |
| `test_r3_e2e_preflight`, `generation_pipeline_runtime`, `evidence_hash_scopes`, `generation_pipeline_gemini(_evidence)`, `flux2_generation_a2`, `generation_prompt_budget` (`-n 2`) | 554 passed, 3 failed before I moved the three stale expectations; the failed three plus the related tests re-run: pass (100 passed in the last focused run) |
| Ruff | `ruff check` All checks passed; `ruff format --check` 6 files already formatted |
| mypy (project config, `src` modules) | Success: no issues found in 2 source files; the script and the new test file checked with `--explicit-package-bases` (outside the CI target): clean after one test typing fix |
| Smoke verdict (read-only, `req-gen-08`) | FAIL, only `prompt` = `prompt_roster_unrecorded` (was `prompt_binding_mismatch`); allowlist, cap and null-enhanced rows passed; `references`, `arm_window`, `route_a` pass. Verdict file `.tmp/r3-pf-fallback/smoke-verdict.json`. A probe confirmed the generator hash equals `sha256(plan text + "\n" + "Image 1 shows the áo tứ thân.")` (style `image_n`), so a rerun records a roster that passes. |
| Mutants (8, scratch copy, focused tests) | M1 allowlist inverted, M2 cap check dropped, M3 lineage enhanced hash ignored, M4 send order ignored, M6 subject collapse check dropped, M8 plan hash compare dropped, M9 empty-roster check dropped, M10 runtime records unsent references: all killed |
| Full suite | `not_run` (worktree rule; the Ubuntu CI is canonical) |

### Configuration audit

| Row | Value | Class | Config + example | Override test | Refusal test |
|---|---|---|---|---|---|
| `allowed_fallback_reasons` | reasons a fallback may pass with | configurable | `PreflightConfig` required; example + 439 copy list `candidate_ledger_structured_incomplete` | `test_the_fallback_reason_allowlist_is_a_configured_value` (`operator_reason`, empty list) | `test_a_missing_fallback_field_is_refused`, `test_an_invalid_fallback_field_is_refused` (duplicates, empty, str, int), `test_config_refusals` |
| `plan_file_name` | plan copy name in the arm dir | configurable | required; example `plan.json` | `test_the_plan_file_name_is_a_configured_value` (`driver-plan.json`) | missing, `../plan.json`, `dir/plan.json`, empty, int refused |
| `enhancement_unavailable` cap | runtime constant | protocol-bound | imported `CAP_ENHANCEMENT_UNAVAILABLE`, not retyped | cap-missing tests | n/a |
| `"fallback"` status token | wire token of the enhancer lineage | protocol-bound | `FALLBACK_STATUS` next to `ACCEPTED_STATUS` | n/a | n/a |
| roster lineage key and field names | wire schema | protocol-bound | `ROSTER_LINEAGE_KEY`, exact key sets | malformed-basis tests | `test_a_malformed_roster_record_is_invalid` |
| subject length 256 | `GenerationReferenceRecord.subject` bound | protocol-bound | `_MAX_SUBJECT_CHARACTERS` | subject tests | `h`*257 refused |
| roster styles | no new choice; `binding.roster_style` is recorded, not decided | configurable (existing profile) | `ROSTER_STYLES` reused | all four styles pass | unknown style refused |

No hidden material default, ignored setting or unclassified literal remains in the changed path (`defect`: none).

### Open points for the PM

1. The root `r3-preflight-439.local.yaml` needs the two fields at integration (see above).
2. The existing smoke job stays FAIL `prompt_roster_unrecorded`; the next rerun of `req-gen-08` is the first that can PASS the composed arm.
3. Terminal `caps` are not cross-checked against `record.caps` (record only).
4. `plan_sha256` of the plan copy is not verified: the text is bound by its own hash to `original_prompt_sha256`, which the plan hash would not strengthen.

## Step 0 (decision 336)

### Evidence read (read-only, root checkout smoke job `runs/r3-gpu4/20261022-w439/arms/439b-req-gen-08/req-gen-08`)

| Needed | Where it is today | Bound? |
|---|---|---|
| Original prompt text | Arm dir `arms/439b-req-gen-08/plan.json` (`plan.cases[].prompt`; parent of the job dir, found like `arm_file_name` by `_find_arm_file`). Its UTF-8 SHA-256 equals `original_prompt_sha256` (`aa94c80f...`, checked). `job.json` holds only the hash and `prompt_characters`. | Yes, by the hash. No `src` change. |
| Sent-reference send order and asset ids | `record.retrieval.reference_trim.sent` (digest-bound to `bundle_sha256`, equal to `terminal.json`), already read by `check_references`. | Yes. |
| Sent-reference subjects (the nouns in the roster lines) | Only in the in-memory `GenerationReferenceRecord.subject` (bundle, from the trusted ledger keyword). Not in `job.json`, `terminal.json`, the store copy, the plan or the run dir (grep of the whole `20261022-w439` run for `"subject"` and `shows the`: no hit). The store copy gives the concept name (`Áo tứ thân`), which is not the ledger display noun, so it cannot be used as a proxy. | No. |
| Roster style | `binding.roster_style` (profile `roster_style.flux2` etc.); not in the record. `ProfileView` does not expose it. | Not in the record. |

Conclusion: the plain-prompt arm and the structure of the check are possible without `src`. The composed arm ("exactly `compile_generation_roster` of the references actually sent") is NOT provable without a `src` change, because the subjects and the style are unrecorded.

### Smallest `src` change (proposal)

In `generation_pipeline_runtime.py` `_prepare_prompt`, record the composition basis on the lineage next to `prompt_budget`: `lineage["roster"] = {"style": binding.roster_style, "sent": [{"reference_asset_id", "subject"} in send order]}` (empty list or key absent when `send` is false). Also factor the line builder of `compile_generation_roster` into a pure `compile_roster_text(subjects, style)` that `compile_generation_roster` calls (same output), so the preflight recomputes with the src function and never retypes the join. The join `f"{candidate}\n{roster_text}"` moves to one shared helper used by `compose` and the preflight.

Effect: the lineage gains a key and the prompt-lineage digest, if any code hashes the whole lineage, changes. I have not yet checked `scopes.py` (which scope owns `generation_pipeline_runtime.py`/`generation_references.py`); expectation: it is a runtime-prompt-path change, so GPU requalification of the 439 arm for the touched scope is likely, but a requalification is only needed if `scopes.py` lists these files in a qualified scope. I will read `scopes.py` before any edit, not guess.

Preflight side (after approval): bind `roster.sent[].reference_asset_id` equal to `reference_trim.sent` in order, recompute the roster with the src helper, require `sha256(original_text + "\n" + roster) == generator_prompt_sha256`, with `original_text` from the arm `plan.json` (hash-checked against `original_prompt_sha256`; case chosen by that hash, so a wrong case cannot pass).

### Unknowns and failure modes

- Subjects are VLM-derived (Haiku ledger), so an unrecorded value cannot be re-derived: hence the `src` field.
- `plan.json` missing or its prompt not hashing to the original: FAIL (no pass on "not provable"); distinct code.
- `lineage.roster` absent on an old job record: FAIL closed `prompt_binding_mismatch` detail `roster_unrecorded` (never PASS).
- Unicode: NFC/whitespace normalisation lives in `_subject_noun`; recomputing with the same function avoids drift. Hypothesis property on the check (recorded subjects round-trip).
- Hooks/CI read `allowed_fallback_reasons`: example YAML, 439 local YAML, `R3_RUN_PREFLIGHT_TASK.md`, `tests/unit/test_r3_e2e_preflight.py` fixtures.

### Questions (ranked, each with a proposed answer)

1. May I make the `src` change above (record `lineage.roster`, factor `compile_roster_text`)? Proposed: yes; without it only the plain-prompt fallback can be proven and the composed one stays FAIL.
2. If no `src` change is allowed: accept a weaker composed check (generator = original + "\n" + lines matching the roster grammar `<style tag N> shows the <noun>.` for N = 1..len(sent), subjects unproven)? Proposed: no; it is not "proven".
3. Original text source: arm `plan.json` located via the existing parent search, hash-matched. Proposed: yes, add a required config field `plan_file_name` (default value in the example/439 YAML `plan.json`) rather than a source literal.
4. Distinct codes: `prompt_fallback_reason_not_allowed`, `prompt_fallback_cap_missing`, `prompt_fallback_enhanced_present`, `prompt_roster_unrecorded`, `prompt_plan_unbound`; `prompt_binding_mismatch` stays for neither-matches. Proposed: yes.
5. Cap constant: import `CAP_ENHANCEMENT_UNAVAILABLE` from `generation_pipeline`. Overrun reasons (`CAP_ENHANCEMENT_TIMEOUT`) stay out of scope. Proposed: yes.

### Plan and finish line

1. Read `scopes.py`; decide requalification need (report).
2. `src`: lineage roster record + `compile_roster_text` + shared compose helper (behaviour-neutral for the prompt text; focused tests on generation_references/runtime prompt).
3. Preflight: config fields `allowed_fallback_reasons`, `plan_file_name` (required); `check_prompt` fallback branch; example + 439 YAML.
4. Tests: plain pass, composed pass, reason not allowlisted FAIL, cap missing FAIL, neither FAIL, enhanced hash non-null FAIL, missing field refused, non-default override, Hypothesis on composed recompute.
5. Run the fixed check read-only on the smoke job and paste the verdict; Ruff, mypy once; mutate 3-6 changed lines; Configuration audit rows; clean scratch.

Done check: the smoke job's `prompt` check returns PASS with `prompt_fallback_composed` (or `prompt_fallback_plain` for a job without a reference). NOTE: the existing smoke job was produced before the `src` change, so it has no `lineage.roster`; it can only PASS the composed arm after a rerun, so the read-only verdict on it will be FAIL `prompt_roster_unrecorded` unless the PM accepts a different binding (question 2).

Configuration impact: new required fields `allowed_fallback_reasons`, `plan_file_name` in `PreflightConfig` (+ example and 439 YAML); `src` records roster style/subjects (evidence only, no deployment choice).
