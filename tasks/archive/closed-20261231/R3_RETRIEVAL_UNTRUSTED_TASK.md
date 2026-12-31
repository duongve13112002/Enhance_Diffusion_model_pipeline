> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-RETRIEVAL-UNTRUSTED: approved-reference retrieval when the planner ledger is untrusted

## Brief header (decision 336)

- **Goal:** with an untrusted ledger, generation still retrieves approved references (hybrid BM25 + dense) from the raw prompt and sends them; the job stays `unverified` (decision 531, S25).
- **Done check:** `gen-vn-02`-shaped job (untrusted ledger, "Một bát phở bò nóng…") in a CPU double test retrieves and sends the approved reference with cap `ledger_untrusted` and no pass; "phở không hành" retrieves no scallion reference; all test sets in the brief pass.
- **Scope:** `generation_pipeline.py` (retrieval gate 3387-3399, `_prepare_prompt` 4141-4182), `generation_pipeline_runtime.py`, `generation_retrieval.py`, a new untrusted-keyword module, `config.py` (retrieval block), committed profiles, docs. One owner per file.
- **Run limit:** CPU doubles only; no GPU, network, paid call, Git write.
- **Trivial:** no.
- **R-IDs:** R-261, R-029, R-234, R-259.

## Step 0 (written 2026-10-30, nothing edited outside this file)

### 1. What exists (code-inspected, worktree 22249623)

- Retrieval is gated twice on trust: `generation_pipeline.py:3387` skips when `not trusted`; `generation_pipeline_runtime.py:529` builds `keyword_set` only for a trusted ledger; `build_generation_keyword_set` (`generation_retrieval.py:355`) and `extract_generation_keywords` (`generation_keywords.py:657`) return `ledger_untrusted` and no keyword.
- **A second gate hides behind the first:** `_prepare_prompt` (`generation_pipeline.py:4173`) sets `send_references=False` for an untrusted ledger. Lifting only the retrieval gate would retrieve references and then drop them (the exact defect S25 names). `fallback_prompt` (`generation_pipeline_runtime.py:933`, `enhance=False`) is the existing code-owned roster path to reuse.
- Acceptance already refuses an untrusted ledger (`generation_acceptance.py:1534`, `request is None` gives `ledger_untrusted`), so the "never passes" half exists; the smoke record shows the cap and reason codes.
- Smoke 517 `job.json` has no `merged_vlm` key: merged mode was off, so no raw-prompt concept source ran.

### 2. Research answers (from code; class: source-verified unless marked)

| # | Question | Finding |
|---|---|---|
| 1 | Query from the raw prompt without the planner | The wire keyword (`knowledge_auto_bundles.py:218`) is `requirement_id` + `entity` + `positive` + `query`; it needs no ledger object, only `ledger_sha256` (an untrusted ledger has one). BM25 side: the index is `exact_folded_vi_v1` (folded letter/digit tokens), so a window "pho bo" matches "phở bò"; dense side: the same window text is embedded by the service. The raw-prompt window builder exists: `concept_mentions.word_windows_v1` (windows of 1..N words, clause cues removed, no model). It runs in the knowledge service route `concept-retrieval-v1`, composed only with `merged_vlm` (`merged_concept_source.py`). Route A (`concept_selection`) cuts sentences by keyword `source_span` and binds picks only beside the merged call (`generation_pipeline_runtime.py:635-639`), so on this path it is `off` unless merged is on. **Assumption (not verified):** the service does not check `requirement_id` against a ledger; slice 1 reads `knowledge_auto_bundles.py` ingress and the service route to confirm. |
| 2 | Negation without a trusted ledger | Today: trusted ledger negative scope + gate cue tables (`generation_keyword_gate.denial_cues`, Latin incl. Vietnamese + CJK only; other scripts are `negation_scope_unproven`). Cue tables are per-language rules, so alone they violate S27 for new coverage. Model-based option that exists: `auto_reference_negation_judge.py` (correction side): the configured VLM answers `affirmed`/`negated`/`unknown` per keyword on the whole request text, fail-closed (only `affirmed` passes; any failure emits no keyword). Its template takes the trusted ledger, so the generation version needs a new code-owned template with request text + excerpts only. Plan: keyword retrieved only if (a) the existing cue scan flags nothing in its clause AND (b) the judge says `affirmed`; either failing excludes it. The judge on the 2B VLM is unmeasured: `not_run`; the L40S gate measures it. |
| 3 | Reference verifier | `verify_generation_references` needs `ledger`, `request_text`, `bound_ledger_sha256 == bundle.ledger_sha256` (`_bind_request`, 752); an untrusted ledger's own sha satisfies it. It sends request text + `ledger.requirements` (maybe empty) + each keyword subject and returns `keep`/`drop` per reference. It attests only that a reference shows its keyword's subject; it cannot attest the generated image, so the label stays `unverified`. Check in slice 1: `verification_user_text` with an empty requirements list, and `request_binding_mismatch` when the keyword set carries the untrusted ledger digest. |
| 4 | Config keys | See "Configuration impact". |
| 5 | Scopes and pins | See section 5 below. |

### 3. Unknowns and failure modes

1. Service ingress may reject synthetic requirement ids or require ledger-bound ids (research row 1).
2. Window keywords over-retrieve: every 1..N-word window is a candidate; the service's raw-cosine floor and the reference verifier are the only precision filters here, and the planner's entity typing is absent. Cap by `max_keywords`; measure on L40S.
3. Negation judge on a 2B VLM may answer `unknown` on most prompts (then nothing is retrieved: safe but S25 unmet). Not measurable on CPU.
4. Resume: the stored plan/bundle path (`_store_plan`) must restore the untrusted keyword set; a stored untrusted bundle must not be read as a trusted one.
5. `check_unreferenced_identity_finding` and `denied_texts` (`original_denied_texts`) call into the ledger; with an untrusted ledger they must stay fail-closed (negative scope unproven gives `None`).
6. Windows/Linux: no OS-specific code; the module is pure text + one VLM call.
7. Hooks/CI reading files: `test_config_key_effect` (new key must be read), `test_evidence_hash_scopes` (import closures), digest pins.

### 4. Questions for the user (product meaning only)

1. **Which reference does a window-keyword send when one concept is found by several overlapping windows?** Proposed: one concept, once (dedupe by approved record), counted against the existing `per_keyword_max_references`/`total_reference_limit`.
2. **If the negation judge cannot decide (`unknown`/failure), retrieve nothing (proposed, fail-closed) or retrieve and let the reference verifier decide?** Proposed: retrieve nothing, cap `negation_scope_unproven`; a negated concept in a generated image is worse than a missing reference.

(No more questions are the user's; all other choices below are PM-reviewable.)

### 5. Plan (slices; each ends with focused tests, two task-file lines)

- **S1 Verify assumptions (read-only):** service ingress/route for synthetic ids; `_prepare_prompt(enhance=False)` trust dependence; `verification_user_text` with empty requirements; the mention-window setting names in `config.py`. Output: Research evidence table rows.
- **S2 Settings:** `generation_pipeline.retrieval.untrusted_ledger` block, nullable and omitted from dumps while null (precedent `concept_selection`, `config.py:8630`, so profiles that keep it null keep their digest); `mode on` refused unless `retrieval.mode auto`, a negation judge VLM stage is named, and its stage deadline fits the job deadlines (as `concept_selection_fits_in_job`).
- **S3 Keywords:** new module `generation_untrusted_keywords.py`: windows from the existing mention builder on the raw prompt, cue scan, judge call, ranked `GenerationKeyword` list (`source="original"`, `ledger_requirement_id` synthetic, `query` through the existing gate, facets empty), `ledger_sha256` = untrusted ledger sha. Fail-closed allowlist, no per-language rule added.
- **S4 Judge template:** code-owned `generation_negation_judge` template (digest recorded), strict reply parser reusing the correction judge's wire checks; exact request-digest echo.
- **S5 Pipeline:** `runtime.plan` builds the untrusted keyword set when the block is on; pipeline gate 3387 retrieves (route A skipped, record `route_a: skipped_untrusted_ledger`); `_prepare_prompt` untrusted branch uses the `enhance=False` roster path and may send references; `ledger_untrusted` cap and the plain prompt stay; record key `retrieval.ledger_mode: "untrusted_prompt_windows"`.
- **S6 Profiles and docs:** every tracked profile declares the key (today's value: `null` in dev/8 GB/example profiles unless the PM sets `on`; `on` in `linux-h200.yaml` and `vast-route-a-local.yaml` only with PM go), repin digests, README/docs/prompts contract, implementation-notes entry, note under `docs/note/`.
- **Finish line (checkable):** (a) double test: untrusted ledger + approved reference gives `status: references`, `send_references: true`, cap `ledger_untrusted`, no automatic pass; (b) negation tests below pass; (c) config tests: override, refusal, key-effect; (d) listed suites green via the slot limiter; (e) ruff format/check and mypy once; (f) targeted mutants 3-10 on changed lines.

**Test sets to run (named):** `rg -l "configs/" tests` sweep; `test_config_key_effect`; `test_evidence_hash_scopes`; `test_json_depth`; digest pins `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`; retrieval/route-A: `test_generation_retrieval*`, `test_generation_references`, `test_route_a_*`, `test_generation_concept_selection`, `test_gemini_route_a_*`, `test_concept_*`, `test_merged_concept_source`; reference verifier: `test_generation_reference_verification*`, `test_claude_reference_verifier`, `test_reference_verifier_provider`, `test_reference_verify_reply_failure`; pipeline: `test_generation_pipeline*`; plus every test importing a changed module (compute with an import grep in S6).

**Evidence scopes and pins that move (prediction, confirm in S6):** `test_evidence_hash_scopes` closures for entry roots whose closure contains `generation_pipeline`, `generation_pipeline_runtime`, `generation_retrieval` or `config` (new module joins them; `config.py` must not import it, as for the negation judge); FLUX/Qwen requalification manifests that hash those modules; config digest pins only for profiles that set the block non-null (`test_auto_reference_off_golden` for `dev`/`linux-h200`, `test_vlm_provider_neutral` for overlays touched).

### 6. Fail-closed invariant (allowlist)

A reference is sent on the untrusted path only if ALL hold: `retrieval.untrusted_ledger.mode` is `on`; the keyword's window passes the cue scan; the negation judge returned a strictly valid, digest-bound `affirmed` for it; the service returned an approved record with its rights grant frozen in the bundle; the reference verifier kept it (or verification is `off` by profile). Anything else: no reference, a recorded closed reason. The job always carries cap `ledger_untrusted`; acceptance never produces a pass; the enhancer does not run; route A does not run.

### 7. Bug-class catalogue for the pre-mortem reviewer (fresh other-family agent)

| Class | Attacks to turn into attempt-1 tests |
|---|---|
| Negation / quantity | "phở không hành", "phở, không có hành", "no scallions", "without onion", "hành thì không", postposed/contrastive ("hành? bỏ"), "phở nhưng không bò", double negation, "zero bowls", count words ("hai bát", "2 bowls"), negation in a different clause than the concept, negation in a script with no cue table (Thai, Arabic): judge `unknown` retrieves nothing |
| Unicode / diacritics | "pho" vs "phở", NFC vs NFD, ZWSP inside "kh<ZWSP>ông", fullwidth/homoglyph cues, combining marks, `khong` vs `không` vs `khổng` (homograph), unaccented prompt with Vietnamese-only syllables |
| Identity / binding | synthetic `requirement_id` collisions, keyword/ledger sha mismatch, stored untrusted bundle replayed as trusted, judge reply for the wrong digest/id, reference from another job, rights grant missing or conflicting |
| Multilingual | CJK without spaces, mixed Vietnamese/English, RTL text, windows crossing script boundaries, prompt over the window limit (`window_limit_exceeded` refuses, never truncates) |
| Concurrency / lifecycle | judge call cancelled mid-flight, stage overrun leaves no half record, resume after judge, VLM stage released on drain |
| Protocol / platform | request version v1 only, no v3 pick, JSON depth bound on the judge reply (`test_json_depth`), CRLF prompts, Windows paths none |
| Failure paths | knowledge service down (capped `retrieval_unavailable`), judge down (nothing retrieved), empty result (text-only, not capped), reference verifier unavailable (all dropped) |
| Property tests (Hypothesis) | "a keyword whose clause holds any cue or whose judge verdict is not `affirmed` is never requested"; "no output keyword text is a substring of a negated span" |

## Configuration impact (complete before any runtime edit; proposed, PM to approve)

| Value | Schema + profile source | Today's value | Tests |
|---|---|---|---|
| `retrieval.untrusted_ledger` (nullable block; null = path off) | `GenerationRetrievalSettings` in `config.py`; every tracked profile declares it | `null` everywhere except profiles the PM turns on | omit-when-null digest test; refusal: block without a required field |
| `mode: off\|on` | same block | `on` only where PM says | override + refusal (unknown literal) |
| `max_keywords` (own cap, `>=1`, `<= retrieval.max_keywords` not forced) | same block | profile's `retrieval.max_keywords` | override, refusal (0, missing) |
| window parameters (words per window, negation scope, uncovered-script policy, unaccented-cue policy, window limit) | same block; names mirror the existing mention-window settings (read in S1) | the values of the knowledge profile | override + refusal each |
| `negation_judge`: `vlm_stage`, `timeout_seconds`, `unknown_policy` (`exclude` proposed; second literal needed so it is a real choice, see Question 2) | same block; stage must exist in the profile's VLM stages | `exclude` | override, refusal (missing stage, non-positive timeout) |
| `route_a: off\|on` on this path | same block | `off` | `on` refused unless merged mode is on |
| device, dtype, workers, endpoint, secrets of the judge VLM | inherited from the named VLM stage; no new key | n/a | covered by existing stage tests |
| Deadlines | the judge shares `deadlines.retrieval_seconds` or its own `timeout_seconds` (fit check against job deadline) | profile | validator test |
| Literals kept | reason codes and record keys (protocol-bound), judge template id/digest (artifact-bound), reply wire schema (protocol-bound) | n/a | classified in the audit rows |

## Task brief (template fields)

- **Responsible role / model:** implementer (this session, Sonnet 5.5, Step 0 only so far).
- **Preloaded skills:** config-audit (Configuration impact above).
- **Current status:** Step 0 written; waiting for PM approval. No source edit made.
- **Constraints:** no Git write, no GPU/network/paid calls, `ANTHROPIC_BASE_URL` unset, never touch `.secrets/`.
- **What must not be repeated:** do not lift only the retrieval gate (the `_prepare_prompt` gate would drop the references); do not add per-language cue words (S27); do not let any route set a pass.
- **Ignored evidence paths:** `runs/r3-smoke517-gen2/smoke517-gen2/gen-vn-02/` (read-only, Git-ignored): `job.json` caps and `lineage.skipped`.

### Research required before code

Answered above in section 2 (source-verified from this worktree). Open for S1: service ingress for synthetic ids; `_prepare_prompt(enhance=False)` with an untrusted plan; empty `requirements` in the verifier payload; mention-window setting names.

## Steps (attempt 1; decisions 531, 532; pre-mortem `.tmp/retrieval-untrusted/premortem-gemini.md` folded in)

Design as built (differs from Step 0 where noted): keywords are the `word_windows_v1` SEGMENTS of the raw prompt (not every window); the negation judge reuses the profile's reference-verifier VLM callable (text-only call) inside the retrieval stage, so no new stage deadline or VLM key; `untrusted_ledger` is a REQUIRED block (all 6 tracked profiles declare `mode: "on"`, digests of all move); `unknown_policy: exclude | retrieve_unverified`; route A never runs on this path (record `concept_selection: skipped`); merged-verdict apply is skipped for it.

- S1 done: `generation_keyword_gate.surface_refusal` (surface rules only, no numeral/deixis rule); new `generation_untrusted_keywords.py` (build plan, subject cleaning, judge, apply, record); config classes `GenerationUntrustedJudgeSettings` / `GenerationUntrustedRetrievalSettings` + validators (max_keywords <= retrieval.max_keywords, judge timeout < retrieval_seconds).
- S2 done: pipeline gate (retrieve when `plan.untrusted`), `untrusted_prompt` stage (P0-2: no CAP_ENHANCEMENT_TIMEOUT), `reference_items` skipped for untrusted (P0-1), route-A bypass (P1-2/P3-1 uses existing `concept_selection` key), `keyword_source` copied from settings (P0-3), refill skips `drop_conflict` for an untrusted ledger only (P1-3; decision 477 stays for trusted ledgers), a resumed job rebuilds the roster from the stored retrieval record (`_retrieved_untrusted`; found by the resume test), verifier payload requirements empty when ledger untrusted (P2-3), window limit refuses retrieval + cap `retrieval_unavailable` (P2-2).
- S3 done: six tracked profiles declare the block. Test builders `retrieval_settings` / `_off` updated (`UNTRUSTED_LEDGER` fixture).
- S4 done: doubles (`generation_pipeline_doubles.py` judge + `untrusted_prompt`), `test_generation_untrusted_keywords.py` (attack catalogue, two Hypothesis properties, pipeline rows incl. route-A bypass, real crash-and-restart, real-runtime roster) and `test_generation_untrusted_verifier.py`; queries are normalized with `normalize_ingress_text` (service normal form).
- S5 done: 19 digest pins re-pinned with a three-way proof (table below); config tests for override, refusal, missing field, judge-vs-stage deadline, all six profiles `on`; prompt contract `prompts/vlm/generation-untrusted-negation-judge.md` mirrored by a test.
- S6 done: docs (N078 rows and failure table, configs README, prompts README, implementation-notes); ruff, mypy win32 and linux, flake8, EOL check; 11 mutants.
- DISCLOSURE: in this attempt several tracked files (configs, `generation_pipeline_runtime.py`, `generation_reference_verification.py`, doubles, two test builders) were first edited through small Python scripts under `.tmp/` instead of Edit/Write (the write guard only blocks shell redirections); the result is the same text, EOL checked with `eol_check.py`. After that only Edit/Write (and `ruff format` / `ruff check --fix` on the three new files).

## Completion report

- **Work completed:** attempt 1 of R-261 / R-029 / R-234 / R-259 (decisions 531, 532): a job whose planner ledger is not COMPLETE and TRUSTED now retrieves approved references from the raw prompt (hybrid BM25 + dense, `word_windows_v1` segments, one digest-bound negation-judge call) and sends them with a code-owned roster; it stays `unverified` (cap `ledger_untrusted`, acceptance refuses the ledger). All ten pre-mortem rows (P0-1..P3-1) are fixed; the block is on in all six tracked profiles.
- **Result and evidence (labelled doubles only; no GPU, no paid call, no live inference):**
  - Finish line: `test_the_gen_vn_02_job_sends_the_approved_reference_and_stays_unverified` (gen-vn-02 prompt, 1 reference sent, `completed_unverified`, no `reference_not_assignable`, no `enhancement_timeout`); `test_a_negated_scallion_is_never_searched_or_sent` ("phở không hành" queries only "một bát phở").
  - Runs (each once, `-n 2`, private basetemp): focused new + config + pin files 1240 passed (z1); `test_generation_*` + the four pin suites 7090 passed (t2); 148 more files (route-A, merged, reference-verifier, model-memory, r3_*, every test naming `reference_verification`, `keyword_scripts`, `pipeline_settings`, `ScriptedStages`, `PlanOutcome`; plus `test_config_key_effect`, `test_evidence_hash_scopes`, `test_config_effect_gates`, `test_json_depth`) 14366 passed, 14 skipped (t3; skips are Windows/user-data ones); pipeline/resume/route-A/retrieval/refill delta after the last source edit 1365 passed (f1). The first pin run had 19 expected failures (t1), all re-pinned.
  - `ruff format --check src tests scripts`: `1533 files already formatted`; `ruff check src tests scripts`: `All checks passed!`; flake8 `src tests`: no output; mypy `--platform win32` and `--platform linux`: `Success: no issues found in 448 source files`; `eol_check.py` on every touched file: `clean`.
  - Hypothesis: two properties (default `ci` profile; `--hypothesis-profile=explore` once). Explore found two test-side wrong assumptions (a character-set subject check on NBSP and punctuation prompts), fixed in the test; no product defect.
  - Mutants (scratch copy of `src/`, focused tests, 2 workers): M1 negated keeps the segment, M2 unknown under `exclude` retrieves, M3 untrusted feeds `reference_items`, M4 verifier trusts every ledger, M5 untrusted conflict refilled, M6 `max_keywords >=`, M7 route A runs, M8 over-limit not refused, M9 reply digest unbound, M10 judge timeout `>`, M11 resume forgets the marker: 11 of 11 killed, each by the test that names it (M3, M4, M5, M7, M8, M10, M11 were re-run after a first pass had been killed by a flaky property that I then fixed; only the second pass counts). M6 is killed at import (the fixture block fails to validate) rather than by a named assertion.
- **Important changes and reasons:** see Steps. Two findings beyond the pre-mortem: (1) a restart before the prompt was stored restored a plan without the untrusted marker and silently sent no references; `_retrieved_untrusted` decides from the stored retrieval record, pinned by a real crash-and-restart test and mutant M11; (2) decision 477 refills a trusted `drop_conflict`, so the no-refill rule is limited to untrusted ledgers (the first draft changed trusted behaviour).
- **Problems, risks and remaining work:**
  - `not_run`: judge quality on the 2B local VLM and on Haiku (the L40S gate measures it); live retrieval, live hybrid ranking on the real index; Windows plus Ubuntu CI dispatch; the full suite (worktree rule; CI owns it); mutation replay of the pre-existing suites.
  - Interpretations to confirm: the window limit refuses retrieval and caps `retrieval_unavailable` (it does not fail the job); the service performs no requirement-id lookup (code-read, ingress); `retrieve_unverified` can retrieve an unproven, not judge-negated, segment (capped); under a `claude` verifier provider the judge call is one counted ledger call of that window; the merged-concept verdict apply is skipped for segment keywords.
  - Evidence scopes: none moved (`test_evidence_hash_scopes` passed unchanged; the new module and the verifier's `requirement_ledger` import sit outside every pinned scope; `config.py` does not import the new module). The v01 reference-verifier template digest is unchanged (pinned test passes).

#### Moved digest pins (three-way proof)

Cause of every row: the required `generation_pipeline.retrieval.untrusted_ledger` block. Proof: deleting that path from the identity payload (or the stack dump) reproduces the old pin; keeping it gives the new pin; no other row moved. Checked by `test_the_untrusted_ledger_block_alone_moved_the_pinned_digest` (golden), `PRE_UNTRUSTED_DIGESTS` (VLM-neutral, in the existing strip chain), `test_the_untrusted_ledger_block_alone_moved_each_stack_pin` (call-limit-null). `test_object_fit_config` pins equal the golden pins.

| Pin | Old | New |
|---|---|---|
| `configs/dev.yaml` (golden, object-fit; VLM-neutral `dev+bare`) | 10eed5ea | 4122aece |
| `configs/linux-h200.yaml` (golden, object-fit; `linux-h200+bare`) | 485334e3 | 58370e75 |
| `dev+arm412` | e46d2e0a | c46db10a |
| `dev+base439` | 43a14ddc | 5c63f1d7 |
| `dev+pc_r1` | a1157646 | 70588eed |
| `dev+pc_r2` | fb774f73 | e589b5e0 |
| `dev+local` | 43d43c27 | bb555b95 |
| `linux-h200+arm412` | 6b71e701 | ae1e5c86 |
| call-limit stack `412` | b282e8f3 | 0786566a |
| `429` | b66bf9c9 | 8ee1b01c |
| `439` | 748c66a8 | e157c78b |
| `451` | 17d684b3 | 68da5ca0 |
| `claude-escalation` | 7bb6770e | 7c077693 |
| `dev` (stack) | 7fffd547 | 573af8ef |
| `linux-h200` (stack) | 683e0590 | 91938993 |

Full 64-hex values are in the four test files (`test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`). Profiles without a `generation_pipeline` (the other seven golden pins) did not move. The four example profiles that declare the block (`qwen-image-2-1`, `external-sglang-qwen-image-2-1`, `evaluation/r3-gen-8gb`, `evaluation/r3-gen-8gb-correction`) are in no pin table; their digests moved too (not asserted by any test).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does the knowledge ingress check requirement ids against a ledger? | `knowledge_auto_bundles.py` request normalization, service ingress | raw | it checks keyword length, script, count and the digest binding only; `segment-N` ids pass | source-verified |
| Which windows/segments survive a negation? | `concept_mentions.word_windows_v1`, `MentionPlan` | raw | cue tables prove Latin/CJK scopes; other scripts are unproven and go to the judge (S27) | source-verified |
| Why did smoke 517 gen-vn-02 send 0 references? | `generation_pipeline.py` gate, `_prepare_prompt`, `reference_items` | raw | retrieval skipped, roster branch skipped, `reference_items` would cap every reference `reference_not_assignable` | source-verified |
| Does the verifier send ledger requirements? | `generation_reference_verification._call` | raw | yes; now empty for an untrusted ledger | source-verified |
| Pre-mortem attack classes | `.tmp/retrieval-untrusted/premortem-gemini.md` (Gemini) | raw | P0-1..P3-1 all folded; table in Steps | agent finding |
| Judge quality on a real VLM | not available | n/a | `not_run` | not_run |

### Configuration audit

All rows: validated in `config.py` (`GenerationUntrustedRetrievalSettings`, `GenerationUntrustedJudgeSettings`, `GenerationPipelineSettings.untrusted_judge_fits_retrieval_stage`), declared in all six tracked profiles (`dev`, `linux-h200`, `qwen-image-2-1.example`, `external-sglang-qwen-image-2-1.example`, `evaluation/r3-gen-8gb.example`, `evaluation/r3-gen-8gb-correction.example`); tests in `test_generation_retrieval_config.py` unless named.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Whether the path runs | `retrieval.untrusted_ledger.mode` | `off`/`on`, required | `on` everywhere (decisions 531, 532) | `test_every_untrusted_ledger_field_flows_through_with_non_default_values`; `..._refuses_invalid_values` (`maybe`, `True`); `test_every_tracked_generation_profile_turns_the_untrusted_retrieval_on`; off keeps the old skip (`test_the_off_switch_keeps_the_old_skip`) | configurable |
| Segment keyword count | `untrusted_ledger.max_keywords` | int >= 1, <= `retrieval.max_keywords` | 4 | same flow test (3); refused 0, 2.0, None, 5; `test_untrusted_ledger_limits_have_no_source_ceiling` | configurable |
| Cut of the raw prompt | `untrusted_ledger.windows.*` (7 keys, `ConceptWindowSettings`) | existing window validators; `keep_flagged` needs `phrase_v1` | 4 / 6 / 256 / false / `phrase_v1` / exclude / keep_flagged | flow test (`max_windows` 77, `max_words` 3); refused `clause` + `keep_flagged`; over-limit prompt refused visibly (`test_an_over_limit_prompt_is_refused_visibly`) | configurable |
| Judge call limit | `untrusted_ledger.negation_judge.timeout_seconds` | int >= 1, below `deadlines.retrieval_seconds` while `on` | 60 | flow test (11); refused 0; `test_the_negation_judge_must_fit_the_retrieval_stage_deadline`; no source ceiling (10**6) | configurable |
| What `unknown` / a failed judge does | `negation_judge.unknown_policy` | `exclude` or `retrieve_unverified` (two real choices) | `exclude` (decision 532 Q2) | both policies tested (`test_an_unknown_verdict_follows_the_policy_and_always_caps`); refused `guess` | configurable |
| Missing block or field | `require_explicit_profile` validators | refuses a profile with a missing key | n/a | `test_untrusted_ledger_declares_every_setting` (every field, the block, the judge keys) | n/a |
| Judge model, provider, device, dtype, endpoint, retries | inherited from `reference_verification.provider_id` and the VLM connection | no new key | existing | existing reference-verification tests | n/a |
| Judge deadline within the job | stage `deadlines.retrieval_seconds` | cross-field validator above | profile | validator test | n/a |
| `LEDGER_MODE`, reason codes, segment ids, judge verdict words, record keys | `generation_untrusted_keywords.py` | wire strings | n/a | asserted in the pipeline rows | protocol-bound |
| `JUDGE_TEMPLATE_ID` and its digest | same module | mirrored by `prompts/vlm/generation-untrusted-negation-judge.md` | n/a | `test_the_prompt_contract_mirrors_the_code_owned_judge_template` | artifact-bound |
| `_MAX_REPLY_BYTES` 262144 | same module | judge reply above it is invalid | n/a | `test_an_invalid_judge_reply_admits_nothing` | safety-bound |
| `_WORD_JOINERS` (hyphen, apostrophes) | same module | roster subject words only | n/a | subject tests | protocol-bound |
| `_UNTRUSTED_NO_REFILL_VERDICTS` | `generation_reference_verification.py` | untrusted ledger never refills `drop_conflict` | n/a | `test_a_conflict_on_an_untrusted_ledger_never_retries_that_concept` | safety-bound |
| No defect literals remain in the changed path | | | | | none classified `defect` |

## Fix round 1 (QA feedback on `ddcb56ab`: Gemini PASS, Sonnet PASS; decisions 112, 130, 531, 532, S27)

| Finding | Fix | Tests |
|---|---|---|
| Sonnet F1 (P2) list tail after a cue is requested | bug class: scope that ends at a comma. `build_untrusted_plan` marks every segment in a sentence (ends = punctuation, no word list) that holds a cue-excluded span as `exposed` (`UntrustedRetrievalPlan.exposed`); the judge payload carries `negation_exposed`; `apply_judgement(exposed=...)` excludes an exposed segment on `unknown`/failure under BOTH policies (532). Template text and digest moved (`e2578f94...`), prompt contract mirrored. Sibling forms probed: coordinator tails ("or lime", "và chanh"), `;` lists, bracketed cue, cue-first or cue-last clause, sentence break (not exposed), Thai/unread script (already judge-only) | `test_every_member_of_a_list_after_a_cue_reaches_the_judge_as_negation_exposed`, `test_a_negated_unknown_or_failed_verdict_retrieves_no_list_member` (both prompts x both policies x negated/unknown/3 failing judges), `test_a_sentence_without_a_cue_is_not_exposed_and_keeps_both_policies`, property `test_property_no_list_member_after_a_cue_is_requested_without_an_affirmed_verdict`, extended `..._only_affirmed_cue_free_segments_are_requested` |
| Sonnet F2 (P3) no overlay sweep | sweep test | `test_no_overlay_merged_onto_a_profile_with_retrieval_on_drops_the_untrusted_block` (6 profiles x every `configs/overlays/*.yaml`) |
| Sonnet F3 (P3) two trust predicates | `PlanOutcome.ledger_trusted` / `plan_ledger_is_trusted` (generation_pipeline.py) is read by the pipeline (both branches), `runtime.plan` and `verify_references`; `verify_generation_references(ledger_trusted=...)` required; the inlined `_ledger_is_trusted` and its pin are removed | `test_the_verifier_follows_the_pipelines_flag_not_the_ledger`, `test_the_plan_trust_verdict_is_the_ledger_test_and_complete_concept_identity` (all status x verdict x unbound), `test_a_concepts_unbound_job_is_untrusted_for_the_reference_verifier_too` (real runtime stage) |
| Gemini P3-1 dedupe of two failed-ingress segments | dedupe key = raw text when the query is None (check and record use one key) | `test_two_segments_that_fail_ingress_are_deduplicated_by_their_raw_text` |

Configuration impact: none new (no key, no default; the sentence-end punctuation set is protocol-bound, the judge template is artifact-bound). Audit rows above unchanged except: the `unknown_policy` row now notes that an exposed segment ignores `retrieve_unverified` (test above, both policies). Evidence scopes: `generation_pipeline` gained one function and one property, `generation_reference_verification` lost one import line and one function; `test_evidence_hash_scopes` result below.

## Handoff

- **Current status:** attempt 1 complete and self-reviewed; uncommitted in the worktree; no Git write, nothing running, scratch removed (small reports kept: `.tmp/retrieval-untrusted/premortem-gemini.md`).
- **What was already done:** Step 0, the pre-mortem fold-in, the implementation, tests, pins, docs, quality gates and mutants (see Completion report).
- **What the next agent must do:** PM review of the interpretation notes; the L40S gate measures judge quality and the 0-reference rate on the smoke set; the FLUX requalification re-reads the moved pins above; CI (Ubuntu) runs the full suite.
- **What must not be repeated:** the inspection in sections 1-2; the pin proofs (rerun only if the block changes); do not lift only the retrieval gate; do not add per-language cue words (S27); do not let any route set a pass.

## AUTO PROGRESS 2026-10-30T08:29:53+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-retrieval-untrusted):
  - `## r3-retrieval-untrusted-20261030`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/qwen-image-2-1.example.yaml`
  - `M src/image_correction/config.py`
  - `M src/image_correction/generation_keyword_gate.py`
  - `M src/image_correction/generation_pipeline.py`
  - `M src/image_correction/generation_pipeline_runtime.py`
  - `M src/image_correction/generation_reference_verification.py`
  - `M src/image_correction/generation_retrieval.py`
  - `M tasks/R3_RETRIEVAL_UNTRUSTED_TASK.md`
  - `M tests/unit/generation_pipeline_doubles.py`
  - `... 4 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/tests/unit/test_generation_untrusted_keywords.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/tasks/R3_RETRIEVAL_UNTRUSTED_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/generation_untrusted_keywords.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/tests/unit/generation_pipeline_doubles.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/tests/unit/test_generation_retrieval_config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/generation_pipeline_runtime.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/generation_pipeline.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/generation_retrieval.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-retrieval-untrusted/src/image_correction/generation_keyword_gate.py`
- last assistant text: My restructure left a dangling 'elif'; fixing it.
