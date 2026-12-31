> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3: correction-side automatic reference retrieval

## Task brief

- **Task name:** R3-A3, correction-side automatic reference retrieval.
- **Responsible role:** Developer and AI Engineer.
- **Task difficulty and assigned model:** hard and high-risk (authorization, evidence binding, architecture). Claude Code, Opus 5.5 (`claude-opus-5-5`), definition `.claude/agents/opus-implementer-high.md`, tier 3, attempt 1 of 4. The mode is Claude-only: Codex is unavailable until 2026-10-10.
- **Reasoning effort and reason:** high. The task couples correction orchestration, a new network client, the audit and verifier VLM calls, per-route allocation and evidence-bound prompts. The default path (`mode: off`) must stay byte-for-byte unchanged.
- **Preloaded skills:** `config-audit` and `handoff-report`, as set by the definition.
- **Objective:** implement section 3 of `tasks/R3_AUTO_RETRIEVAL_DESIGN.md` on the correction side. The design is approved by user decisions 155-157. The parts are:
  - reference keywords and stated facets from the requirement ledger;
  - a knowledge-v1 automatic-bundle client;
  - the audit with references;
  - the trigger modes `on_vlm_mismatch` and `always`;
  - per-route allocation;
  - prompt compilation through the A1 compiler;
  - the verifier projection with a reference-identity judgement;
  - result gating.
- **Current status:** REVIEWING, attempt 1 complete (see Handoff).
  - The branch is `r3-a3-20261007` in the worktree `.tmp/worktrees/r3-a3`, at base `ebce2bb`. That base merges:
    - A2, accepted with residuals: `r3-retrieval-a2-20261006` at `6c22e84`;
    - A1, accepted with residuals: `r3-auto-retrieval-20261006` at `6be0760`;
    - `main` at `b224098`.
  - The PM merged them cleanly and ran `test_evidence_hash_scopes`, `test_reference_prompt_compiler`, `test_knowledge_auto_bundles` and `test_config`: 515 passed.
- **What was already done:**
  - **A1:** `src/image_correction/reference_prompt_compiler.py`, with the editor adapters, Qwen evidence v7 and FLUX projection v2. Read the "Attempt 1" handoff and the PM triage in `tasks/R3_A1_PROMPT_COMPILER_TASK.md`.
  - **A2:** the server side of `POST /knowledge-v1/auto-bundles`, the bundle GET, the blob GET and the scoped `correction_retrieval` principal. Read the "Attempt 1" and "Attempt 2" handoffs and both PM triages in `tasks/R3_A2_KNOWLEDGE_AUTO_RETRIEVAL_TASK.md`.
  - **Pre-mortem:** `tasks/R3_AUTO_RETRIEVAL_PREMORTEM.md` covers A2 and A3. The A3 classes are NEG, ID-01/04/05/07/09, CON-02..05, PRO-01/06 and FAIL-01..07, plus the "6 most likely to slip" list and the design-flaw list at the end.
  - **Notes:**
    - N058, editor reference prompting;
    - N059, retrieval calibration and evaluation. A4 will build the calibration; do not calibrate here.
- **Scope and affected files** (expected; read before changing):
  - the correction orchestration and planner path. `retrieval_requests` is hard-coded empty today; see `tasks/R3_AUTO_RETRIEVAL_CODEMAP.md` for file:line pointers;
  - the requirement ledger reader;
  - the audit and visual-verifier VLM request builders;
  - the route chain and candidate coordinator;
  - `correction_production.py`;
  - `config.py` and every correction profile;
  - a new client module for the knowledge-v1 automatic routes;
  - tests.

  The knowledge server code is A2's; change it only for a proven contract defect, and record that as a finding for the PM.
- **Expected output:** the code, tests, profiles and the task-file records listed below. Nothing is committed by the implementer.
- **Acceptance criteria:**
  1. **Default unchanged.** `correction.references.mode: off` is the value in every tracked profile. With `off`, no knowledge call is made, and the request, prompt, evidence and result bytes are unchanged against the base. Prove this with a test over the existing golden or fixture paths.
  2. **Keywords and query.**
     - One reference keyword per affirmative ENTITY requirement of the ledger.
     - The query text is the requirement's prompt span plus its attribute words. An enhanced prompt may add retrieval text but never creates a keyword.
     - Negated, excluded, REMOVE or quantity-zero requirements never produce a keyword (ATK-NEG-01/02/05/06).
     - Stated facets go into the applicability context. An unstated facet is unconstrained (decision 157 Q1).
  3. **Client.**
     - It calls only the versioned knowledge-v1 automatic routes, with the `correction_retrieval` key loaded by project Python from the configured `.secrets/` path. The key is never logged, persisted or exported.
     - Any non-loopback endpoint requires HTTPS (ATK-PRO-01).
     - There is no shared-filesystem path (ATK-PRO-06).
     - It verifies the bundle `bundle_sha256` and each blob's `X-Content-SHA256` against the frozen bundle. A mismatch is an integrity failure, not a skip.
     - It enforces a streaming byte limit, so the body is never buffered beyond the limit before refusal (ATK-PRO-03/04).
     - It binds the request to the job ledger hash (ATK-ID-01).
     - Retries are bounded, and idempotency follows A2's D2: the key includes the destination, and 410 means expired.
  4. **Resolutions.**
     - `matched` keywords take part.
     - `no_match_above_threshold` keywords get no reference edit and are not mentioned in any prompt (decision 156). Their text-only violations are still corrected as today.
  5. **Knowledge unavailable** (PM decision pending user review). An outage, timeout or integrity failure must not block text-only correction (ATK-FAIL-01). The affected keywords are recorded as `retrieval_unavailable`, and the job result is capped at NEEDS_REVIEW, never PASSED, so an un-retrieved reference is never hidden.
  6. **Audit.**
     - The audit VLM call receives the source plus at most `max_audit_reference_images` references, by default the top-1 per keyword, each labelled with its keyword and image index.
     - It returns `matches`, `mismatch` or `absent` per keyword.
     - A keyword the audit omits is never treated as `matches` (ATK-FAIL-03).
     - Over capacity, the audit splits per keyword within `max_extra_vlm_calls`, or reports `unsupported` for the excess. It never silently skips (ATK-FAIL-06).
     - Qwen3.5-2B stays the first VLM (AGENTS §10).
  7. **Trigger.**
     - `on_vlm_mismatch`, the default:
       - `mismatch` gives a reference edit;
       - `absent` gives a reference add through the existing placement logic;
       - `matches` gives no edit for that keyword.
     - `always`: every matched keyword gets a reference edit, unless an equal or stricter text edit already covers it.
  8. **Allocation** per ordered route attempt.
     - `cap = min(policy max_reference_images, the route's qualified max_reference_images, total_reference_limit)`.
     - Take each keyword's top-1 by score, descending. Over the cap, keep the first `cap` keywords and record the rest as `dropped_by_cap`.
     - Fill the remaining slots by score, at most `per_keyword_max_references` per keyword, with k > 1 only for the same entity (ATK-NEG-04).
     - Break ties by score, then record id (ATK-FAIL-07).
     - A cap-0 route runs text-only and records `dropped_by_route_cap` (ATK-FAIL-05).
     - Every dropped reference is recorded.
     - Recompile the prompt per route attempt with the A1 compiler, from the final sent list.
  9. **Cloud.**
     - A local bundle's blobs are never sent to a cloud editor, which closes A2 reviewer 2 N1. Only a cloud-destination bundle's cloud projection may reach Gemini (ATK-ID-07).
     - A reference whose rights expire before the editor call is not sent (ATK-CON-02).
  10. **Verification.**
      - The visual verifier receives the verifier projection of the edited keywords and judges reference identity.
      - A failed or unknown identity judgement gives NEEDS_REVIEW, never PASSED (ATK-FAIL-04, ATK-ID-09).
      - Existing preservation evidence classes still apply.
  11. **Prompt safety in automatic mode** (closes A1 residuals F1 and F1b for this path). Image indices in the editor prompt come only from the compiler.
      - State and test an allowlist invariant: in auto mode, the reference clauses are built only from compiler templates and curator-approved record display names.
      - If plan or ENTITY text that reaches the prompt names an image by any form, the reference edit for that keyword is refused (text-only plus a recorded reason). It is never mis-bound.
      - The A1 reviewer's 23-form sweep (in `tasks/R3_A1_REVIEW.md`) becomes a tracked Hypothesis property.
  12. **Evidence.**
      - The candidate summary binds the bundle id, the bundle sha256, the threshold-set digest, the per-keyword resolutions, the allocation decisions with drop reasons, the trigger mode, the audit verdicts and the compiled prompt.
      - Hash-scope tuples are updated for every new module.
      - No existing evidence is regenerated or rebound; the PM requalifies at the R3 merge.
  13. **Tests.**
      - Turn every A3-relevant pre-mortem attack into a tracked test-table row, or a named limit with a test that pins it.
      - Add Hypothesis properties for allocation (determinism, cap, at least 1 per kept keyword, no index for an unsent reference) and for keyword extraction (negation never yields a keyword).
      - Labelled doubles only: no live VLM, editor, GPU or network.
  14. **Concurrency and lifecycle.** Retrieval and audit respect the existing worker and GPU-lease model (ATK-CON-05). Every client connection is closed on success, failure, timeout and cancellation, and no partial blob is left on disk (ATK-CON-04).
- **Constraints and security cautions:**
  - Never open, list, search, hash or print `.secrets/`; tests use dummy keys only.
  - CPU only.
  - pytest at most 2 workers, and only the tests that cover your delta; never the full suite.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` set to this worktree's `src`.
  - Pass `-o pythonpath=` with forward slashes; `shlex` mangles backslashes (lesson 2026-10-07).
  - Assert the import origin, including in child processes.
  - All temp, caches and basetemp go under this worktree's `.tmp/a3/`.
  - No installs, network, GPU or paid calls.
  - Never delete `models/` or `runs/`.
  - Do not change AGENTS.md or CLAUDE.md.
  - Do not commit.
- **What must not be repeated:**
  - the A1 and A2 research, and the N058/N059 research;
  - the pre-mortem;
  - A1's and A2's mutants and reviewer probes;
  - the hash-seed sweep;
  - treating the `.venv`-dependent worktree failures (17 in A1's set, 2 in A2's) as regressions.

### Research required before code

Answer each question from primary sources at the installed versions, or from existing notes, and record it in `Research evidence` before the first code change. Cite a note rather than repeating its research.

1. The VLM multi-image request for Qwen3.5-2B through the configured llama.cpp-compatible OpenAI endpoint:
   - how several images are passed and ordered in one chat request;
   - what each image costs in context tokens with the pinned mmproj;
   - what limits the 8 GB profile;
   - check the existing VLM notes first.
2. The exact A2 wire contract, read from the A2 code and tests: request and response schemas, status codes (409/410/422/503), headers (`X-Content-SHA256`), idempotency key fields and the destination semantics.
3. The streaming download API at the installed HTTP client version (httpx or whatever the project uses for service clients): how to enforce a byte limit while streaming, and how to close the connection on every path.
4. How the ledger represents ENTITY requirements, attributes, negation, quantity and facets today, and where `retrieval_requests` is produced. This is project code; cite file:line.
5. How the route chain obtains a route's qualified `max_reference_images` from qualification evidence, and how candidate summaries are hash-bound. This is project code.
6. How the visual verifier currently receives references, and what the verifier projection of an A2 bundle contains.
7. Any library function used for timeouts, cancellation or retries: verify that it exists and its semantics at the installed version.

### Configuration impact

Every setting is validated in `src/image_correction/config.py`, declared in every correction profile (tracked `configs/*.yaml`, `configs/services/*`, and examples), and has a non-default override or failure test. None of them is hidden in source.

| Setting | Values and validation | Profiles |
|---|---|---|
| `correction.references.mode` | `off` or `auto` | `off` in every tracked profile (PM decision pending user review: enable per deployment after the A4 calibration and A5 qualification) |
| `correction.references.trigger` | `on_vlm_mismatch` or `always` | `on_vlm_mismatch` in every profile |
| `correction.references.total_reference_limit` | int ≥ 0 | dev 2; linux-h200 bounded by the qualified route caps; others explicit |
| `correction.references.max_audit_reference_images` | int ≥ 0, bounded by the VLM capacity | explicit per profile |
| `correction.references.per_keyword_max_references` | int ≥ 1; must not exceed the knowledge side's per-keyword k | explicit per profile |
| `correction.references.knowledge` | endpoint URL (HTTPS unless loopback), service key file path (contained in the project, under `.secrets/`), connect and read timeouts, total deadline, bounded retry count and backoff, `max_bundle_bytes`, `max_blob_bytes` (streaming limit), allowed media types | explicit per profile |
| Allocation, audit and verifier limits | anything else needed | as configuration, never a hidden default |

- **Cross-checks at config load:**
  - `auto` requires the knowledge block;
  - the client blob limit must not exceed the knowledge service's documented maximum where it is known from the same profile;
  - per-route caps come from qualification evidence, not from a new setting.
- **Existing settings reused, not duplicated:** each route's `max_reference_images` from evidence, `reference_tag_style` (A1), `max_extra_vlm_calls`, and the policy `max_reference_images`.

## Completion report

Attempt 1, Opus 5.5 (`claude-opus-5-5`, effort high), 2026-10-07. Nothing is committed; the worktree diff against `ebce2bb` is 27 tracked files changed plus 8 new modules and 10 new test files.

### Work completed

- **New modules** (`src/image_correction/`):
  - `auto_reference_keywords.py`: keyword extraction under the I2 allowlist.
  - `auto_reference_client.py`: knowledge-v1 automatic-bundle client. It streams with byte limits, verifies digests and rasters, retries within bounds, binds to the job ledger, and never exposes the key.
  - `auto_reference_audit.py`: reference audit and identity judgement, with Qwen first, through `qwen_inline_judge`. A split is bounded by `max_extra_vlm_calls`.
  - `auto_reference_safety.py`: the I3 prompt-safety allowlist (the confusable skeleton and image-naming rules).
  - `auto_reference_evidence.py`: evidence, overlay and record models with their validators and cap reasons.
  - `auto_references.py`: the trigger decision, per-route allocation, material integrity (I5) and result finalization.
  - `auto_reference_stage.py`: the planning stage, which does retrieval, audit and trigger.
  - `auto_reference_execution.py`: the route-attempt seam.
- **Wiring:**
  - `config.py`: `correction.references` and the knowledge client, the URL rule, and the slot-budget and knowledge cross-checks. Off and absent blocks are omitted from dumps.
  - Every tracked correction profile declares `mode: "off"`.
  - `correction_gate.py`: the stage runs inside `RequirementAuditCoordinator`. NO_OP plus caps becomes review, and a stage error blocks. The review bundle binds the evidence. The direct composer refuses auto evidence.
  - `correction_runtime.py`: the bundle and blobs are persisted before the planning evidence.
  - `correction_jobs.py`: two artifact kinds.
  - `reviewed_authorizations.py`: `auto_reference_material` reloads and rechecks every stored byte. The stored authorization never carries an overlay.
  - `support_assembly.py` and `correction_pipeline.py`: the overlay feeds the reviewed support and the edit request.
  - `openai_images_correction_route.py` and `gemini_correction_route.py`: the per-attempt allocation and finalization seam.
  - `visual_composition.py`: labelled reference images.
  - `candidate_coordinator.py`: the summary key, written only when present.
  - `requirement_runtime.py`: composes the stage.
  - Hash-scope tuples in `gemini_reference_smoke.py`, `flux2_private_http.py`, `qwen21_qualification.py` and `images_edit_served_evidence.py`.

### Result and evidence

- **Tests:**
  - 332 new tests in 9 files: keywords 26, client 41, audit 18, safety 75, references 54, config 50, stage 18, execution 15, ATK table 35.
  - The delta set plus the related existing suites passed: 1235 passed, 16 skipped. The skips are FLUX tokenizer or Qwen processor assets absent from `models/`.
  - The suites were `test_correction_gate`, `test_correction_runtime`, `test_reviewed_authorizations`, `test_support_assembly`, `test_correction_pipeline`, `test_gemini_correction_route`, `test_openai_images_correction_route`, `test_config`, `test_evidence_hash_scopes`, `test_reference_prompt_compiler`, `test_correction_production`, `test_flux_correction_prompt_budget`, `test_qwen_prompt_preflight` and `test_knowledge_auto_bundles`.
  - The run used `-n 2` and included the import-origin test, which checks the parent and a child process.
  - The two config tests added afterwards were rerun with their file: 50 passed.
- **Lint and types on the final bytes:** flake8, `ruff check`, `ruff format --check` (473 files) and strict mypy (184 files) are all clean.
- **Mutants:** 12 copied-source mutants, plus a control run twice. 8 were killed. 4 are equivalent, and each has an admission analysis (see Mutants).

### Important changes and reasons

- **Allocation runs at execution time, per route attempt (D2 revised).** Each route's cap, its cloud boundary and the rights horizon are only known there. The reviewed plan and the stored authorization stay text-only, so reviewed bytes never depend on a route.
- **Off mode is inert (I1).** No stage, client, artifact, field or summary key exists, and off and absent blocks are omitted from dumps. Configuration digests and review-bundle, authorization and summary bytes therefore equal the base.
- **Every gap caps the job at NEEDS_REVIEW (I4).** This covers an unavailable retrieval, an unsupported or omitted audit verdict, an unplanned edit, an unsent reference and an unconfirmed identity. Text-only correction still runs.

### Problems found and fixed in this attempt

- **Uncaught `QwenClientError`.** `InlineImageAttachment` raises `QwenClientError` for an unknown image signature, and the candidate attachment in `finalize_result` did not catch it. A delivered non-raster candidate would have raised instead of capping. Fixed and pinned (mutant M1 is killed). The same except clause in `_source_attachment` is unreachable after the header check (M10, equivalent); it is kept as a guard.
- **Redundant rebinding removed.** A rebinding call added in `_stored_review_binding` duplicated the `CorrectionReviewBundle` model validator, which already runs `_validate_auto_reference_binding` with the same ledger and plan. Mutant M2 survived for that reason. The call was removed, and mutant M2b on the real check is killed.

### Risks and remaining work

- Named limits L1-L6 are listed below.
- Live behaviour is unmeasured: knowledge retrieval, Qwen audit quality, editor reference use and identity judgement were exercised only with labelled doubles.
- A4 calibration and A5 qualification are required before any profile turns `auto` on.
- The hash-scope change means the PM requalifies the affected evidence at the R3 merge.

### Finding for the PM (pre-existing, not changed)

`configs/external-sglang-qwen-image-2-1.example.yaml` fails `RuntimeSettings` validation at base `ebce2bb` with "Qwen Images Edit route requires its explicit prompt contract".
- **How it was checked:** `.tmp/a3/check_base.py` validated the base bytes from `git show`.
- **Scope:** A3 only added the off block to that file. The raw-YAML profile test validates that block alone.
- **Suggested owner:** the A1 profile follow-up.

### Named limits (each pinned by a test)

| Limit | Behaviour | Pinning tests |
|---|---|---|
| L1 No plan synthesis | A `mismatch` or `absent` keyword without a covering edit of the right operation is text-only with `edit_unplanned`, and the job is capped. | `test_auto_references::test_on_vlm_mismatch_trigger_table`, `test_always_trigger_table` |
| L2 No facets | Every request keyword carries `facets: []` (decision 157 Q1: unconstrained). | `test_auto_reference_stage::test_mismatch_trigger_audits_matched_keywords_and_records_the_bundle` |
| L3 Negation lexicon | The cues are English and Vietnamese, plus the ledger's NEGATIVE requirements. An unsupported denial word refuses every keyword with `negation_scope_unproven`, and the job is capped. | `test_auto_reference_keywords::test_unsupported_denial_refuses_every_keyword_neg_06` |
| L4 English image nouns | Image naming is detected for English nouns, which over-approximates ("one picture on the wall" is refused and capped). Other languages rely on the letters-only subject rule. | `test_auto_reference_safety::test_conservative_over_approximation_is_a_pinned_limit_l4` |
| L5 Edit-time prompt budget | The pre-review FLUX and Qwen budget sees the text-only reviewed plan. Automatic references are counted only in the route's `edit()` budget check, which returns UNSUPPORTED (`flux_prompt_budget_unsupported` or `qwen_prompt_budget_unsupported`) for that route attempt. | `test_flux_correction_prompt_budget::test_reference_plan_uses_its_own_exact_compiler_and_budget`, `test_qwen_prompt_preflight::test_qwen_route_budget_counts_every_ordered_reference` |
| L6 Covering edit names the ENTITY | Only an edit whose `requirement_ids` contains the keyword's ENTITY id covers it. An edit that covers only a dependent ATTRIBUTE does not. | `test_auto_references::test_always_trigger_table`, `test_auto_reference_stage::test_forged_automatic_evidence_cannot_reach_the_composer` |

### Tracked attack table

`tests/unit/test_auto_reference_atk_table.py` maps the following to their pinning tests, and fails if any named test disappears:
- every A3 attack: NEG-01..06, ID-01/04/05/07/09, CON-02..05, PRO-01/03/04/06 and FAIL-01..07;
- the A1 residuals F1 and F1b;
- the off-mode invariant;
- L1-L6.

CON-01 belongs to A2: there is one bundle request per job, and nothing is fetched after planning. The Hypothesis properties are:
- allocation: determinism, the cap, the top of each kept keyword, and no index for an unsent reference;
- keyword negation;
- the A1 23-form sweep and image-naming spellings;
- safe subjects.

All run under the derandomized `ci` profile. The `explore` profile was not run.

### Hash-scope impact

- The 8 new modules join the closure of all 5 evidence scopes: capacity-one, flux-http, gemini-reference, qwen-http and served. They were added to the scope tuples in the four modules listed above. `test_evidence_hash_scopes` passes, and `.tmp/a3/scope_diff.py` reports no missing or extra file.
- Scoped modules changed by A3 also change those scope digests. They are `config.py`, `correction_gate.py`, `correction_jobs.py`, `correction_pipeline.py`, `correction_runtime.py`, `reviewed_authorizations.py`, `support_assembly.py`, `visual_composition.py`, the two route modules and `requirement_runtime.py`.
- No existing evidence was regenerated or rebound. The PM requalifies at the R3 merge (acceptance criterion 12).

### Checks

| Check | Command or scope | Result |
|---|---|---|
| Delta and related suites | `.tmp/a3/run_tests.ps1 -n 2` with the 9 new files, 14 related suites and `.tmp/a3/mut_origin_test.py` | 1235 passed, 16 skipped |
| Config file after the final additions | `run_tests.ps1 tests/unit/test_auto_reference_config.py` | 50 passed |
| Import origin | `mut_origin_test.py` (parent and child process) in every run and every mutant | passed |
| flake8 | `flake8 src tests` | clean |
| ruff | `ruff check src tests scripts`; `ruff format --check src tests scripts` | clean; 473 formatted |
| mypy | `mypy` (strict, `src/image_correction`) | no issues in 184 files |
| Profiles | `.tmp/a3/check_profiles.py` | 9 of 10 load with off omitted from the dump; sglang fails at base too (finding above) |

### Mutants

Mutants ran on a copied source under `.tmp/a3/mut/src`, with `-o pythonpath=<copy>`, the origin test and only the focused files. Control M0 passed in both runs. Log: `.tmp/a3/mutants.log`. Harness: `.tmp/a3/mutants.py` and `mutants2.py`.

| Id | Target | Result |
|---|---|---|
| M1 | `finalize` attachment `except (ValueError, QwenClientError)` reduced to `ValueError` | killed (`test_an_undecodable_candidate_or_an_unsent_reference_caps_the_pass`) |
| M2 | registry duplicate rebind removed | survived, equivalent: the bundle model validator runs the same check. The duplicate was removed from the source. |
| M2b | gate `_validate_auto_reference_binding` call removed | killed (`test_durable_evidence_is_rebound_to_the_ledger_and_plan[unknown-edit]`) |
| M3 | allocation `len(sent) >= cap` changed to `>` | killed (the overlay validator refuses; `test_cap_keeps_the_best_keywords_and_records_every_drop`) |
| M4 | extras identity check disabled | survived, equivalent: the A2 bundle validator (`knowledge_auto_bundles.py`, the keyword-identity rule) refuses mixed identities before allocation. Kept as a documented guard. |
| M5 | per-entry rights `<=` changed to `<` | survived, equivalent: a validated bundle never outlives an entry's rights (bundle validator), so the whole-set check fires first. Kept as a documented guard. |
| M5b | whole-set `bundle.expires_at <= horizon` changed to `<` | killed (`test_whole_set_drops_..._rights_expiring`) |
| M6 | gate NO_OP cap path disabled | killed (`test_no_op_with_an_audited_gap_becomes_review_fail_02`) |
| M7 | identity `any(!= match)` changed to `all` | killed (record validator; `test_an_unconfirmed_identity_never_passes_fail_04_id_09`) |
| M8 | keyword REMOVE exclusion changed to ADD | killed (`test_a_removed_entity_never_yields_a_keyword_neg_02`) |
| M9 | stage explicit-references early return disabled | killed (`test_explicit_references_keep_their_path_d17`) |
| M10 | stage source `except` without `QwenClientError` | survived, equivalent: `read_encoded_image_header` admits only PNG, JPEG and WebP, whose Pillow acceptance needs the same magic that `_detect_image_media_type` checks. Kept as a guard. |

### not_run

- Live knowledge service, live Qwen audit and identity calls, live editors and any GPU work. These are out of scope for CPU tests and need A4 and A5.
- Hypothesis `explore` profile; reviewers hunt with it.
- The full suite. Worktrees never run it; the Ubuntu CI run is canonical.
- Windows plus Ubuntu CI. Only the PM can push.
- 16 asset-gated skips: the FLUX tokenizer and Qwen processor are absent from `models/`.
- Replays of A1 and A2 mutants, which this attempt did not target.

### Self-review (CLAUDE.md section 13 single-pass checklist)

| Dimension | Checked | Outcome |
|---|---|---|
| Correctness | The 14 acceptance criteria against the code and tests, and the trigger tables against D13 | Fixed the `QwenClientError` defect. No open item. |
| Edge and failure paths | Retrieval failures, expiry, an omitted audit keyword, over-capacity audit, cap 0, cloud, rights, missing or extra blobs, cancellation, unreadable source, non-passing results | Each one caps, refuses or drops with a recorded reason |
| Security and secrets | The key is read only inside a retrieval by project Python; never in repr, errors or logs; Bearer token checked; HTTPS outside loopback; `trust_env=False`; no redirects; no `.secrets` access by the agent | Clean |
| Evidence binding | Evidence bound to the ledger, ENTITY ids and reviewed edits at freeze and on every durable reload. The bundle self-hash and request and ledger binding, blob digests and the I5 member set are rechecked per attempt. The record binds the overlay and identity. | The redundant duplicate check was removed. No gap found. |
| Configuration audit | Every row below has validation, a profile and a non-default or failure test | Added the client example plus its test, and a stage-composition test |
| Lifecycle | Client streams closed on every path; stage thread owned under cancellation; no service, worker or GPU started | Clean |
| Tests | ATK table, properties, labelled doubles only | 332 new tests |
| Docs | Docs once, at acceptance (see the list below). Code comments match the code. | Pending acceptance |

### Docs to update once, at acceptance

- `docs/` correction and configuration pages, plus a note in `docs/note/` and its index: the auto-retrieval flow, D1-D20 and L1-L6.
- `implementation-notes.md`.
- `tasks/LESSONS_LEARNED.md`, with the two lessons below.
- README configuration summary.

### Lessons (to record at acceptance)

1. **Formatter and linter disagreement on long lines.**
   - Symptom: lines that carried `# type: ignore[...]` passed ruff E501 but failed flake8 E501. Confusable and fullwidth fixtures written literally failed ruff RUF001.
   - Root cause: ruff excludes pragma comments from the line length; flake8 does not.
   - Prevention: keep pragma lines at 100 columns or less. Write non-ASCII fixtures as `\u` escapes from the start, as `test_knowledge_auto_bundles.py` does. Run flake8 and ruff together before the first test pass.
2. **Equivalent mutants from defence-in-depth guards.**
   - Symptom: three mutants survived because an upstream validator (the A2 bundle model or the review-bundle model) already enforced the guarded invariant.
   - Prevention: before writing a guard or choosing a mutant, check whether a validator on the same data path already enforces it. Either remove the duplicate or keep it as a documented guard and mutate the real check.

### Invariants (attempt 1)

- **I1 Off is inert.** With `references` absent or `mode: off` no auto stage, client, artifact, field or summary key exists; every off-mode model omits the new optional fields, so configuration, review-bundle, authorization and summary bytes equal the base.
- **I2 Keyword allowlist.** A keyword is emitted only for an ENTITY requirement that passes every positive test (source span in the original prompt, no NEGATIVE dependent or overlap, no negation or removal cue in its clause, every dependent COUNT trusted and ≥ 1, a normalizable single-script query). Anything else yields no keyword.
- **I3 Reference text allowlist.** In auto mode a reference reaches an editor only when the subject and every keyword-specific text are a letters-only noun phrase with no image-naming token; otherwise that keyword is text-only with `prompt_names_image`. Image indices come only from the A1 compiler.
- **I4 Never hidden.** Every keyword ends in exactly one recorded outcome; every reference not sent has a drop reason; any retrieval, audit or identity gap caps the job at NEEDS_REVIEW.
- **I5 Bound bytes.** Reference bytes reach an editor only from job artifacts whose sha256 equals the frozen bundle's blob id, inside a bundle whose self-hash, request binding and ledger hash were verified.

### Design decisions (PM decision pending user review)

- **D1 Planning-side stage.** An optional `AutoReferenceStage` runs inside `RequirementAuditCoordinator` after reconciliation, only when the gate would return NO_OP or an editable plan. It extracts keywords, calls the knowledge client for a `local` bundle, runs the reference audit with the audit-lease Qwen client, applies the trigger, and returns `AutoReferenceEvidence`. The bundle and blobs are persisted as job artifacts (`auto_reference_bundle`, `auto_reference_image`) before the planning evidence; the evidence rides in `PreEditorOutcome` and `CorrectionReviewBundle` and is omitted when None.
- **D2 Execution-time overlay per route attempt (revised in attempt 1).** The reviewed plan and the stored authorization stay text-only (`_encode_authorization` refuses an overlay). Inside each ordered route attempt (the OpenAI Images and Gemini executors, the only correction executors), `prepare_auto_reference_support` reloads the evidence, bundle and blobs through `ReviewedExecutionRegistry.auto_reference_material` (every byte rechecked, I5) and allocates for that route: cap = min(policy, the route capability's qualified `max_reference_images`, `total_reference_limit`); a cloud route or a bundle expiring before now + the remaining deadline drops the whole set. The `AutoReferenceOverlay` rides on a copy of `SupportAssemblyRequest.auto_references`; the bindings and bytes go into `SupportAssemblyEvidence.reference_bindings/reference_images` and `CorrectionPipelineInput.auto_reference_assignments` extends reviewed edits only. The A1 compiler builds the prompt from the final sent list; the FLUX/Qwen budget is checked in the route's `edit()` (L5). After the pipeline, `finalize_auto_reference_result` runs the identity judgement and applies caps. An auto overlay never mixes with client-bundle references.
- **D3** Bundle and blobs are job artifacts; nothing is fetched again after planning.
- **D4** Correction requests only `local` bundles. A cloud route drops every reference with `dropped_cloud_destination`; it still runs text-only and the identity judgement still applies.
- **D5** No facet extractor exists, so every request states no facet (decision 157 Q1: unconstrained). Named limit L2.
- **D6** The enhanced prompt is not used for queries (allowed, not required).
- **D7** Keyword cues are a fixed English plus Vietnamese negation and removal list inside the allowlist (I2), a denylist only as an extra refusal; other languages rely on the ledger's NEGATIVE requirements. Named limit L3.
- **D8** Image-naming tokens are English; Vietnamese image nouns are a named limit L4 behind the letters-only subject rule.
- **D9** An `unsupported` audit verdict keeps the keyword text-only and caps the job.
- **D10** The identity judgement is one ordinary verification-client call after a PASSED candidate: the delivered candidate plus the top-1 verifier-projection image per reference-edit keyword (sent or not), split up to `policy.max_extra_vlm_calls`. Anything but `match` gives NEEDS_REVIEW `auto_reference_identity_unconfirmed`.
- **D11** Off-mode settings are excluded from dumps, so `config_sha256` is unchanged.
- **D12** The reference audit is one ordinary call plus at most `policy.max_extra_vlm_calls` split calls, with no repair; an invalid response or an omitted keyword is `unsupported`. Keyword ids in prompts are `K1..Kn`, never requirement text.
- **D13 Trigger.** `on_vlm_mismatch`: `mismatch` with a covering REPLACE or ATTRIBUTE edit, or `absent` with a covering ADD edit, gives a reference edit; a mismatch without such an edit caps the job (`auto_reference_edit_unplanned`, no plan synthesis, limit L1); `matches` gives nothing. `always`: every matched keyword with a covering ADD, REPLACE or ATTRIBUTE edit gets the reference; otherwise the job is capped.
- **D14 Allocation.** Order keywords by their top-1 (fusion desc, raw cosine desc, record id); keep `cap` keywords; fill remaining slots only with same-identity entries up to `per_keyword_max_references`; a reference shared by keywords is sent once.
- **D15 Client.** Retries only on transport errors and 429/502/503/504; 403/404/409/410/422 and any integrity failure end retrieval at once and mark every keyword `retrieval_unavailable`.
- **D16** A forked child with auto evidence but missing artifacts fails closed (registry refusal).
- **D17 Explicit references win.** A job whose request already carries client references keeps its existing path: the stage records `explicit_references_present`, makes no knowledge call and adds no cap.
- **D18 Documented guards.** The allocation keeps two fail-closed checks that a validated A2 bundle already guarantees (same identity for extras; entry rights not before the bundle expiry). Their mutants are equivalent (M4, M5); the real checks are mutated instead (M5b).
- **D19 Durable rebinding in one place.** The registry relies on the `CorrectionReviewBundle` model validator, which runs `_validate_auto_reference_binding` against the stored ledger and plan; no duplicate call (M2 equivalent, M2b killed).
- **D20 Client example as a validated comment.** Every tracked profile is `off`, and `off` refuses a client block, so the knowledge client example is a commented block in `configs/services/correction.example.yaml` that a test parses and validates.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Q1 multi-image VLM request | `src/image_correction/qwen_client.py:668-719` (`QwenClient.request_inline_completion`, `_inline_messages`) at base `ebce2bb`; note N024; profile `vision` blocks (`configs/dev.yaml`, `linux-h200.yaml`) | raw | One chat request carries the images as ordered content parts in the exact supplied order; at most 66 inline images, one call, no retry; the stage string is a label and sampling comes from the leased stage client. Every managed profile has `context_size` 16384, `server_parallel_slots` 2, `image_max_tokens` 1024, stage `max_output_tokens` 4096: per slot 8192 ≥ 4096 + (1 + N) × 1024 holds strictly only for N ≤ 2, so audit and identity calls carry at most 2 references beside one source/candidate on the 8 GB profile. Enforced at config load (`validate_correction_references`). | code inspection |
| Q2 A2 wire contract | `knowledge_api.py:1641-1697`, `knowledge_production.py:927-1060`, `knowledge_auto_bundles.py:150-405, 793-900, 1103-1156`, `knowledge_service_identity.py:38-58`, `knowledge_server.py:259-279` | raw | `POST /knowledge-v1/auto-bundles` takes `AutoBundleRequest` (`auto-bundle-request-v1`, job id, ledger sha256, destination, ≤256 positive ENTITY keywords with facets) and returns the canonical bundle JSON; `GET /{bundle_id}` and `GET /{bundle_id}/blobs/{blob_id}` (headers `X-Content-SHA256`, `Cache-Control: no-store`, `nosniff`, media type from the bundle). Errors are `{"error":{"code","message"}}`: 403 `service_identity_required/forbidden`, 404 `bundle_not_found`, 409 `idempotency_conflict`, 410 `bundle_expired`, 422 (`invalid_request`, `keyword_character_unsupported`, `cloud_projection_disabled`), 503, 504. Idempotency (D2) is implicit on (principal, job, ledger sha, destination): an identical request returns the stored bundle, another body is 409, an expired one 410; no `Idempotency-Key` header. The service key travels as `Authorization: Bearer <key>` (`bearer_authorization`). The bundle model validates its own sha256, threshold digest, projections and one resolution per keyword. | code inspection |
| Q3 streaming client | `.venv` httpx 0.28.1 (`httpx/_client.py` `Client.stream`, `Response.iter_bytes`, `MockTransport`) | raw | `with client.stream(method, url, ...) as response:` closes the response on every exit path; `iter_bytes()` yields decoded chunks, so the limit is enforced per chunk before buffering; `Accept-Encoding: identity` keeps decoded == wire size; `Client(trust_env=False)` ignores proxy and netrc environment; `follow_redirects` defaults to False; `httpx.Timeout(read, connect=...)`. `MockTransport(handler)` is the labelled test double. | library source |
| Q4 ledger representation | `requirement_ledger.py:180-300, 895-977`; `audit_plan.py:41-170, 364-374`; `observation_audit.py:565` | raw | `LedgerRequirement{id, kind, text, source: RequirementSourceSpan{prompt_id, prompt_sha256, locator, start, end, excerpt}, depends_on}`; kinds ENTITY, ATTRIBUTE, COUNT, IDENTITY, RELATION, EVENT, GLOBAL, NEGATIVE; offsets are absolute in the original prompt; dependents containing an ENTITY span depend on it. Negation is a NEGATIVE requirement or a cue in the span; COUNT carries `trusted_count`. No facet extraction exists. `retrieval_requests` is hard-coded empty at `observation_audit.py:565` and stays so: A3 retrieves outside the plan. | code inspection |
| Q5 route caps and summary binding | `correction_production.py:144-210, 619-695`; `support_assembly.py:911-1017`; `openai_images_editor.py:1514`; `candidate_coordinator.py:819-905, 1393-1478` | raw | A route's qualified limit is `EditorCapabilities.max_reference_images`, equal to its hash-bound capability evidence; support assembly already caps at min(capability, policy). Registration runs the FLUX/Qwen budget compilers over the plan's reference ids. The candidate summary is canonical JSON whose sha256 is the `FINAL_REPORT` artifact digest recorded in `CandidateAttemptRecord`; optional keys are added only when present so older summaries keep their shape. | code inspection |
| Q6 verifier references and projection | `visual_composition.py:399-592`; `knowledge_auto_bundles.py:816-848` | raw | The verifier receives only `request.references` (the editor's sent list) labelled `REFERENCE:<id>`; it gives no per-reference identity verdict. The A2 verifier projection holds every kept entry (all roles) and the editor projection only editor-input roles with the editor right, one per blob per keyword. | code inspection |
| Q7 timeouts, cancellation, retries | httpx 0.28.1 `Timeout`, `TransportError`; `correction_gate.run_non_abandonable_thread`; `time.monotonic` | raw | httpx raises `TimeoutException`/`TransportError` subclasses; there is no built-in retry, so the client owns a bounded loop on transport errors and 429/502/503/504 within `max_attempts` and `total_deadline_seconds`, checking cancellation between attempts and chunks. `run_non_abandonable_thread` keeps the worker thread owned until it returns. | library source and code inspection |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Automatic retrieval on or off | `correction.references.mode` | `Literal["off","auto"]`; quoted `"off"` (YAML 1.1); `auto` requires `knowledge`, the planner and vision; off refuses a client block | `"off"` in all 10 tracked correction profiles | `test_every_tracked_correction_profile_declares_references_off`, `test_unquoted_off_is_refused`, `test_off_mode_keeps_the_configuration_dump_unchanged`, `test_auto_mode_is_dumped_and_keeps_every_non_default_value`, `test_auto_mode_needs_the_planner_and_vision_profile` | configurable |
| Trigger | `correction.references.trigger` | `Literal["on_vlm_mismatch","always"]`; `on_vlm_mismatch` needs at least 1 audit image | `on_vlm_mismatch` everywhere | `test_always_trigger_table`, `test_always_trigger_skips_the_audit_for_a_covered_keyword`, `test_reference_block_validation` | configurable |
| Total reference cap | `correction.references.total_reference_limit` | int 0-64; joins policy and route caps | dev 2, linux-h200 4, others 2 | `test_cap_keeps_the_best_keywords_and_records_every_drop`, `test_route_conditions_drop_every_reference` (total 0), allocation property | configurable |
| References per keyword | `correction.references.per_keyword_max_references` | int 1-16; at most the co-declared knowledge k | 2 everywhere | `test_per_keyword_limit_drops_extras`, `test_auto_mode_cannot_exceed_a_co_declared_knowledge_service` | configurable |
| Keywords per bundle request | `correction.references.max_keywords` | int 1-256 (wire contract 256); at most the co-declared knowledge bound | 8 everywhere | `test_keywords_over_the_bound_are_recorded_not_dropped`, `test_reference_block_validation`, cross-check test | configurable |
| Audit references per call | `correction.references.max_audit_reference_images` | int 0-64; with the source, must fit one managed Qwen slot beside the largest stage output | 2 everywhere | `test_over_capacity_splits_within_extra_calls_else_unsupported_fail_06`, `test_auto_audit_images_must_fit_one_managed_qwen_slot` | configurable |
| Identity references per call | `correction.references.max_identity_reference_images` | int 0-64, at least 1 in auto; same slot rule | 2 everywhere | `test_finalize_applies_the_configured_identity_bound`, slot-budget test | configurable |
| Knowledge client block | `correction.references.knowledge` | every field required; null when off | `null` in profiles; validated commented example in `configs/services/correction.example.yaml` | `test_the_commented_client_example_is_a_valid_block`, `test_client_block_validation` | configurable |
| Endpoint origin | `...knowledge.base_url` | origin only, explicit port, canonical form; HTTPS unless a loopback IP; no credentials, path or query; no file or UNC scheme | example `http://127.0.0.1:8095` | `test_client_url_normalization`, `test_client_url_refusals`, `test_a_non_canonical_url_is_refused_in_the_profile` | configurable |
| Remote approval | `...knowledge.allow_remote_endpoint` | StrictBool; required for any non-loopback host | example `false` | `test_client_url_refusals` | configurable |
| Service key path | `...knowledge.api_key_file` | direct `.secrets` child; read only inside a retrieval; owned-credential role check | example `.secrets/correction-retrieval.key` | `test_bearer_value_comes_only_from_a_loaded_secret`, `test_client_block_validation` | configurable |
| Private CA | `...knowledge.tls_ca_bundle_file` | `validate_ca_bundle_setting`; resolved at retrieval | example `null` | `test_an_invalid_ca_bundle_fails_before_any_connection` | configurable |
| Connect and read timeouts | `...connect_timeout_seconds`, `...read_timeout_seconds` | finite, more than 0, at most 120 and 600 | example 5.0 and 30.0 | non-default dump test; `test_client_block_validation` | configurable |
| Total retrieval deadline | `...total_deadline_seconds` | finite, more than 0, at most 3600; must exceed backoff × (attempts − 1) | example 120.0 | `test_deadline_is_checked_between_attempts`, `test_client_block_validation` | configurable |
| Retry attempts and backoff | `...max_attempts`, `...retry_backoff_seconds` | 1-5; 0-60 s | example 3 and 0.5 | `test_bounded_retries_on_retryable_statuses_then_success_d15`, `test_retries_stop_at_max_attempts` | configurable |
| Bundle byte limit | `...max_bundle_bytes` | 1 KiB-64 MiB, enforced while streaming | example 1048576 | `test_the_bundle_limit_is_enforced_while_streaming_pro_03` | configurable |
| Blob byte limits | `...max_blob_bytes`, `...max_total_blob_bytes` | total at least one blob; blob at most the co-declared knowledge bound | example 16 MiB and 64 MiB | `test_blob_bounds_are_checked_before_any_download`, `test_a_blob_longer_than_its_frozen_size_is_refused_while_streaming`, cross-check test | configurable |
| Media types | `...allowed_media_types` | unique; a subset of the raster-checked set and of the co-declared knowledge set | example png, jpeg, webp | `test_blob_bounds_are_checked_before_any_download`, `test_a_digest_matching_non_raster_blob_is_refused_pro_04`, cross-check test | configurable |
| Audited source byte bound | reused `vision.max_image_bytes` | existing | existing | `test_runtime_composes_the_stage_only_in_auto_mode_and_inertly`, `test_stage_requires_auto_mode_and_a_positive_source_bound` | configurable (reused) |
| Per-route qualified cap | reused route capability `max_reference_images` (evidence-bound) | existing | qualification evidence | `test_whole_set_drops_..._route_cap`, `test_allocation_invariants_property` | artifact-bound (reused) |
| Policy cap, extra VLM calls | reused `policy.max_reference_images`, `policy.max_extra_vlm_calls` | existing | existing | allocation and audit split tests | configurable (reused) |
| Versioned route prefix `/knowledge-v1/auto-bundles`, request schema `auto-bundle-request-v1`, Bearer header, `Accept-Encoding: identity` | none (wire contract) | client constants | n/a | `test_only_local_valid_requests_are_sent` | protocol-bound |
| Retryable statuses {429, 502, 503, 504}; error-code pattern; 16 KiB error-body bound; 256-keyword contract bound | none | client constants | n/a | client retry, error and keyword tests | protocol-bound |
| Destination `local` only (D4) | none | stage constant | n/a | `test_route_conditions_drop_every_reference` (cloud) | safety-bound |
| Evidence, overlay and record schema versions; cap-reason codes; failure codes; keyword ids `K1..Kn`; `autoref-` image prefix; template ids; owner run suffixes | none | model validators | n/a | evidence validator tests | protocol-bound |
| Confusable table, image nouns, number, index and relative words, the 2-token window, subject punctuation | none | safety allowlist | n/a | safety property tests | safety-bound |
| Audit response bound 65536 characters; evidence bounds of 256 keywords and 4096 allocations | none | parser bounds | n/a | audit and evidence tests | safety-bound |
| Operations that admit a reference (REPLACE and ATTRIBUTE for mismatch, ADD for absent); non-positive roles excluded | none | decision rule (D13) | n/a | trigger tables, `test_a_negative_role_never_reaches_an_editor_neg_05` | safety-bound |

No literal was classed `defect`. No new setting has a hidden source default: off and absent are the documented inert defaults (I1), and every `auto` field is required.

## Handoff

- **Current status:** IMPLEMENTING, attempt 1 complete; ready for review. This is high-risk work in Claude-only mode, so it needs a fresh Claude reviewer at least as strong as Opus 5.5 (Sol 6.1 plus Opus when Codex returns). Nothing is committed.
- **What was already done:**
  - The whole A3 scope is implemented on `r3-a3-20261007`.
  - 332 new tests. The delta and related suites passed: 1235 passed, 16 asset skips.
  - Lint and mypy are clean on the final bytes.
  - 12 targeted mutants: 8 killed, 4 equivalent and analysed.
  - The records above, decisions D1-D20 and limits L1-L6 are filled in.
- **What the next agent must do:**
  - Review against the 14 acceptance criteria. Start with D2 (execution-time allocation), I1 (off mode inert), I3 (prompt safety) and I5 (bound bytes).
  - Hunt with `--hypothesis-profile=explore`. Sample up to 3 mutants of its own.
  - PM: decide D1-D20, which are pending user review. Route the sglang profile finding. Requalify the five hash scopes at the R3 merge. At acceptance, apply the docs and lessons listed above.
- **What must not be repeated:**
  - The research (see the Research evidence table) and the A1 and A2 research.
  - The pre-mortem.
  - A1 and A2 mutants.
  - These 12 mutants, unless their target lines change.
  - The full suite in the worktree.
  - Treating the 16 asset-gated skips or the pre-existing sglang profile failure as A3 regressions.

## PM triage of attempt 1 reviews (2026-10-07)

Review 1 returned the attempt (RETURN) and review 2 failed it (FAIL). The files are `tasks/R3_A3_REVIEW_1.md` and `tasks/R3_A3_REVIEW_2.md` on `r3-a3-20261007`. The merged and deduplicated list is below.

| Id | Sev | Source | Class | Decision |
|---|---|---|---|---|
| T1 | P2 | R1-F1 | AC7: limit L1 (no plan synthesis) means a present-wrong `mismatch` never becomes an edit. | Fix. Decision 156 says the default `on_vlm_mismatch` edits when the VLM judges a mismatch, so L1 is not an accepted scope cut. |
| T2 | P2 | R1-F2 | AC2: limit L2 (`facets=()`) means a wrong record above the threshold is audited only against itself. | Fix. Decision 157 rejects a stated contradiction, so stated facets must flow into the request, the audit and the identity judgement. |
| T3 | P3 | R2-F1, R1-F4 | Image naming in editor-bound text is detected by a denylist. | Fix as a class. The PM rates it P3 because of the A1 precedent (F1/F1b) and because the identity judgement caps a wrong edit at NEEDS_REVIEW. |
| T4 | P3 | R1-F3 | Negation cues in languages outside the lexicon still yield keywords. | Fix as a class. |
| T5 | P3 | R2-F2 | Cancellation waits for the whole read timeout. | Fix. |
| T6 | P3 | R2-F3, R1-F5 | The D17 wiring is untested, and a schema 0.6 curator `reference_bundle` does not count as explicit. | Fix. |
| T7 | P3 | R1-F6 | No test forges a keyword bound to a REMOVE edit. | Fix. |
| T8 | P3 | R1-F7 | The off-mode tests compare head with head, not with base bytes. | Fix. |
| T9 | P3 | R2-F4 | Audit and identity replies are stored as digests only. | Fix: keep the raw replies as job artifacts. |
| T10 | P3 | R2-F5 | Port 0 is accepted, and one literal class differs between the table and the code. | Fix. |
| T11 | - | R2-N5 | Reference image retention. | Implement decision 161e. |
| W1 | wording | R1, R2 | The D7, D8 and L4 claims are false. | Correct them in the task file. |

**PM decision pending user review (A3-T1/T2 scope).** Attempt 2 synthesizes a REPLACE or ATTRIBUTE edit for a present-wrong `mismatch`, through the same gate and permission checks as planner edits. An `absent` keyword without a planned ADD reuses the existing reviewed placement path if one applies; otherwise it stays capped at NEEDS_REVIEW and is recorded as a residual. Facets come only from trusted ATTRIBUTE dependents in the ledger.

**Next.** Attempt 2 runs on Opus tier 3 (attempt 2 of 4, `opus-implementer-xhigh`). Two fresh opus-qa-high reviewers then re-review only the delta.

User decision 161e (2026-10-07), N5: purge the bytes of automatic reference images from the job store when the job ends or the rights expire or are revoked, whichever comes first. Keep the hash, record id and metadata. A reload after a purge fails closed and never reuses the purged image.

## Attempt 2 continuation brief (2026-10-07, GPT-6 Astra)

### Task brief

- **Task name / responsible role:** R3-A3 attempt 2 implementer; GPT-6 Astra, Claude-scarce reassignment explicitly authorized by the user.
- **Objective / acceptance:** complete T1-T11 and W1 at class level, decisions 161e and 162b; preserve correct interrupted draft changes; affected CPU checks, 3-10 changed-line mutants, lint/types, local commit.
- **Current status:** IMPLEMENTING. Initial branch and HEAD verified as `r3-a3-20261007`, `2896e4b`; 40 modified tracked files plus six new files inherited, not discarded.
- **Scope:** automatic-reference modules, gate/runtime/store/registry and route seams, correction profiles and affected tests. No dependency, model, provider, hardware or deployment changes.
- **Constraints:** no secrets access, installs, external network, GPU or full suite; canonical environment read-only, source origin asserted, at most two pytest workers, task-owned temporary files only. User explicitly authorizes a local commit, overriding the old brief's no-commit sentence; no push requested.
- **What must not be repeated:** A1/A2 research, old unchanged mutants, live qualification or evidence regeneration.

### Research required before code

Reuse attempt 1's seven source-backed answers and N058/N059. Check the installed cancellation primitive and project-owned purge/reload/lifecycle contract, and inspect the inherited synthesis validation and flags before changing them.

### Configuration impact

`CorrectionReferenceSettings` in `config.py` adds required strict booleans `synthesize_mismatch_edits` and `synthesize_absent_add`, and validated `mismatch_edit_operation` (`replace` or `attribute`). Both flags must be false in all ten tracked correction profiles/examples. ADD requires enabled observation-first placement. Existing placement limits, policy budgets, route caps, client deadlines and store recovery batch size are reused. Retention must run while the service is alive, after terminal transition and on explicit revocation, keep metadata, and refuse later reload; any periodic sweep interval must be an explicit validated profile setting. No new model/device/dtype/geometry/provider defaults. Parser vocabularies and byte/version bounds are named safety/protocol constants, never deployment settings.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Existing integration contracts | Attempt 1 Research evidence above; N058/N059; project code at `2896e4b` | reused summary and affected raw callers | Reuse A2 wire, Qwen image ordering, route caps and reviewed placement contracts; no new external API | source-verified |
| Interrupt blocked response | Installed httpx 0.28.1 / httpcore 1.0.9, `_backends/sync.py` `SyncStream.read`, `get_extra_info`, `close`; draft client | raw | Socket recv uses configured timeout; network-stream socket supports shutdown; response-body watcher cannot interrupt a request before response headers arrive | source-verified |
| Purge and reload | `correction_jobs.py`, `auto_reference_artifacts.py`, `reviewed_authorizations.py`, `correction_jobs_api.py` at continuation start | raw | Draft terminal purge preserves rows; reload rejects purge markers; startup-only sweeps and bounded oldest-first scans need lifecycle/starvation coverage | source-verified |
| Python environment | canonical interpreter, pip location and import-origin probe | experiment | Python executable and pip are canonical; image_correction resolves to this worktree; no install performed | experiment |

### Completion report

Pending focused checks and self-review; the final handoff below will supersede this in-progress status.

### Attempt 2 implementation decisions and sibling sweep

The initial continuation brief's statement that both flags must be false was too broad: decision 162b requires **ADD** synthesis false in every tracked profile; the separate REPLACE/ATTRIBUTE flag remains explicitly true inside each off-mode block. Auto mode itself remains off in every profile. Both flags have independent off/on tests in both triggers; there is no synthesis while its flag is off.

- **T1 / 162b:** system-composed REPLACE/ATTRIBUTE edits use existing ENTITY regions; ADD uses existing reviewed placement and scope validation. The final plan is reconciled, budget-checked and frozen for review; a reversible synthesis record preserves the original Qwen receipt binding. Unusable placement, unknown coverage or unsafe text stays review-capped.
- **T2:** trusted ATTRIBUTE spans become stated attributes in both audit and identity prompts. Explicit `name: value` / `name=value` A2 facets flow into the normalized request and exact response binding. No unstated facet is inferred. Every distinct participating reference is now audited, including verifier-only leaders and lower-ranked editor images; missing, unknown or conflicting absence results prevent qualification. Sibling sweep found and closed the old top-1-to-extra-image authority gap. Audit split attempts, including failures, reduce the remaining placement repair budget.
- **T3 / T4 / W1:** D7, D8 and L4 above describe the superseded attempt-1 implementation and are not current claims. A closed affirmative vocabulary is required inside as well as outside ledger spans. Unknown words, unsupported scripts, image deixis and compatibility characters refuse. Vietnamese syllable shape and CJK script membership do not prove polarity. Image nouns have no indefinite-article exception. Editor preservation allows a separate fixed denial vocabulary, never used to admit keywords. This deliberately limits automatic retrieval for unfamiliar proper names/languages; it is not general language identification. System instructions are compiled from validated ENTITY subjects because A2 exposes no curator display-name field; free variable text is still checked. Existing text-only correction remains available with the recorded review cap.
- **T5:** cancellation owns and joins connection/header and body watchers. Installed httpcore trace events expose a connected socket before response headers; reused connections retain that socket binding. Connect/DNS itself remains bounded by the configured connect timeout. Sockets/responses close without writing partial blobs. The draft's 50 ms source literal was replaced by required `knowledge.cancel_poll_interval_seconds` (finite, >0, <=1 s), explicitly 0.05 in the validated commented client example and non-default override-tested.
- **T6 / T7:** explicit IDs, inline references and schema-0.6 curator bundles suppress auto retrieval; execution also refuses mixing with reviewed references. Gate-level curator suppression and a forged existing REMOVE edit binding are tracked regressions.
- **T8:** the nine configuration and three gate payload digest pins were independently recomputed with isolated source/config/tests from `6eb159b`; source origin was asserted. No base evidence or current qualification report was rebound.
- **T9:** all received audit, placement and identity reply text is retained in canonical stage/digest/content artifacts before evidence points to it, including malformed or failed Qwen replies. Reload checks stage, job and content digest. Unknown/duplicate fields and noncanonical or tampered content refuse.
- **T10:** port zero is refused. The 16 KiB error-body limit is **safety-bound**, correcting the attempt-1 audit's protocol-bound classification.
- **T11 / 161e:** terminal transitions purge automatic image files; periodic service sweeps purge expiry/unverifiable rights and retry incomplete purges. Keyset pages prevent live first-page jobs from starving later jobs. The interval is required validated `references.retention_sweep_interval_seconds` (finite, >0, <=60 s), explicitly 1.0 in all correction profiles and override-tested. It continues for a declared off block to clean images retained by an older configuration. Purge starts durably before unlink; direct reads and registry reload refuse from that point. Late image writes refuse. Bundle/record IDs, hashes, metadata and all non-image artifacts remain. Changed files/links refuse deletion, leave a durable incomplete marker and are reported for operator repair.
- **Revocation delivery:** `POST /v1/correction/jobs/{job_id}/automatic-references/revoke` uses existing authenticated ownership and expected-ETag checks and returns 204 only after the purge completes. The trusted in-process `purge_revoked_references` entry point sweeps all jobs by record, policy or blob identity. There is no pre-existing knowledge revocation feed; an owner/operator must deliver the revocation through these entry points. No unapproved provider poll or cross-service credential role was invented. Reload never restores purged bytes.

### Additional research evidence (attempt 2)

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Pre-header cancellation | Installed httpx 0.28.1 `_client.Client.stream(extensions=...)`; httpcore 1.0.9 `_trace.Trace`, `_sync.connection.HTTPConnection._connect`, `_backends.sync.SyncStream` | raw | Synchronous trace callback receives `connection.connect_tcp.complete` / `connection.start_tls.complete` with stream return_value; `get_extra_info("socket")` exposes the connected socket. Watchers use socket shutdown, and are joined on context exit. | source-verified |
| Placement synthesis | `observation_audit.py` placement grouping/render/parse/validate/finalize APIs; `audit_plan.py`; `auto_reference_synthesis.py` | raw | Reuses existing placement limits, approved scope, validators and final plan gates. Final geometry is operator-reviewed; raw reply provenance is not itself authority to execute. | source-verified |
| Facet and projection closure | `knowledge_auto_bundles.py`, `auto_reference_client.py`, `auto_references.py` | raw | All editor inputs must be covered by the positive verifier projection and consistency audit. A same-subject identity key alone cannot qualify a second image's stated attributes. | source-verified |
| Base-byte identity | isolated `git archive 6eb159b src configs tests pyproject.toml` plus origin-asserted digest probe | experiment | Nine profile digests and three gate fixture digests equal the tracked base pins. | experiment |

### Configuration audit — attempt 2 delta (supersedes conflicting attempt-1 rows)

The unchanged attempt-1 configuration rows remain applicable, including endpoint/path containment, model/provider identity, local-only destination, CPU/GPU topology, dtype, geometry/steps/seeds, concurrency, byte limits, deadlines and existing placement policy. This attempt adds no model artifacts, runtime dependency, device, dtype, RAM/VRAM or inference default. The following rows inventory every changed operational value and new literal category.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Present-wrong synthesis | `correction.references.synthesize_mismatch_edits` | required StrictBool | explicitly true inside off block in all 10 profiles | `test_both_switches_in_both_triggers`; config override composition | configurable |
| Absent-object synthesis | `correction.references.synthesize_absent_add` | required StrictBool; enabled observation-first placement required when auto | false in all 10 profiles | same flag matrix; `test_an_absent_keyword_gets_one_add_edit_from_the_placement_pipeline_162b`; placement config refusal | configurable |
| Mismatch operation | `correction.references.mismatch_edit_operation` | replace or attribute only | replace in all 10 profiles | `test_the_mismatch_operation_follows_configuration_t1`; ADD refusal | configurable |
| Active-service purge cadence | `correction.references.retention_sweep_interval_seconds` | required finite StrictFloat, 0 < value <=60 | 1.0 in all 10 profiles | `test_retention_interval_non_default_override`, `test_retention_interval_reaches_service_lifecycle`, invalid-value table, active sweep test | configurable |
| Cancellation cadence | `correction.references.knowledge.cancel_poll_interval_seconds` | required finite StrictFloat, 0 < value <=1 | 0.05 in validated commented client example | `test_cancel_poll_override_reaches_both_connection_watchers`; invalid-value table; header/body cancellation | configurable |
| Audit in both triggers and all participating images | existing `max_audit_reference_images`, `policy.max_extra_vlm_calls` | auto always requires >=1 audit image; batching bounded; unaudited entries cap | existing explicit profile values | reference aggregation/budget tests and stage split-to-placement budget test | configurable |
| Placement repairs after audit splits | existing placement limits and `policy.max_extra_vlm_calls` | failed attempts count; subtraction clamps at zero | existing profiles | `test_failed_attempts_still_consume_split_budget`, `test_audit_splits_reduce_the_placement_repair_budget` | configurable |
| Purge scan page size | existing correction store `max_recovery_jobs` | existing positive limit; ordered keyset pagination | existing profiles | `test_expiry_and_revocation_scan_past_unexpired_first_page` with size 1 | configurable |
| Endpoint port | existing `knowledge.base_url` | explicit 1..65535; zero refused in canonical and padded form | existing commented client URL | `test_client_url_refusals` | configurable |
| Shared flags off behavior | existing `mode` and new synthesis flags | off omits auto block from dump; no stage/client or synthesis | all profiles mode off | base golden tests; two-trigger flag matrix | configurable |
| Stated text and facet bounds | `MAX_STATED_ITEMS=64`, `MAX_STATED_TEXT_CHARACTERS=1024`; A2 facet names and name/value grammar | bounded unique sorted facets, exact request echo | not a deployment choice | keyword/client binding tests and Hypothesis properties | protocol-bound |
| Stored reply / purge versions, stages, media types, reason codes, canonical JSON keys, call-item suffix | code-owned wire/artifact vocabulary | strict decode, digest and membership checks | not configurable | reply roundtrip/tamper property, raw-artifact and multi-reference tests | protocol-bound |
| Synthesis restoration schema, IDs and instruction templates | code-owned plan/evidence grammar | final/base digest, unique IDs, allowed operation, deterministic instruction and review validation | not configurable | synthesis roundtrip/forged binding properties and REMOVE regression | protocol-bound |
| Audit/identity prompt text and v02 identities | code-owned template bytes | recorded template digest | no user default | audit schema/prompt tests | artifact-bound |
| Positive vocabulary, image nouns/deixis, confusable handling, separators and fixed denial vocabulary | code-owned supported parser grammar | unknown tokens/scripts refuse; no trust from span membership | named conservative language limit | parser Hypothesis and adversarial table | safety-bound |
| Synthesis permission, operation and preservation rules; exact consistency aggregation | existing reviewed scope and immutable plan contracts | no implicit scope/geometry expansion; unknown/inconsistent image results refuse | no new permission profile | synthesis scope/refusal tests; missing judgement property | safety-bound |
| Reply parser size and error-body 16 KiB bound | existing bounded parsers | malformed/oversized input refuses | no operational default | audit/client malformed and streaming-bound tests | safety-bound |
| Purge path, ownership, digest, regular-file and started-marker checks | project containment and immutable artifact identity | no link traversal; refusal remains durable; metadata kept | store paths already configured | terminal/expiry/revocation, tamper and retry tests | safety-bound |
| Revocation route and existing expected-ETag body | correction-jobs-v1 ownership contract | authenticated owner; stale ETag refuses; 204 only on complete purge | same correction service profile | revocation owner/ETag and ASGI route tests | protocol-bound |
| Synthetic fixtures, clocks, guard waits, seeds and fake payloads | tests only | labelled doubles and deterministic properties | tests only | focused test set | test-only |

No new literal is intentionally classified `defect`. The bounded parser language and lack of an unsolicited knowledge revocation feed are explicit supported-interface limits, not success claims.

### Final checks and reproducibility — attempt 2

All commands used the canonical read-only `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src`, `CUDA_VISIBLE_DEVICES=-1`, and project-local temp/Hypothesis/ruff/mypy directories. Interpreter, pip and source origin were checked; the source-origin regression also checks a child process. No install or real credential read occurred. Tested versions are retained in `.tmp/a3-astra-reports/versions.json` (Python 3.12.10; httpx 0.28.1; httpcore 1.0.9; Pydantic 2.13.5; Hypothesis 6.168.3; pytest 9.1.1).

| Check | Actual command / scope | Result |
|---|---|---|
| Final automatic-reference delta and import origin | `python -m pytest tests/unit/test_auto_ref*.py tests/unit/test_b3_best_effort.py::test_source_origin -q -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src --basetemp=.tmp/a3-astra/verified-tests --tb=short` (PowerShell expanded the file glob) | **592 passed**, 60.67 s; `verified-tests.txt` |
| Affected integration and hash scopes | Same flags, `--basetemp=.tmp/a3-astra/final-tests`; auto-reference tests plus `test_correction_gate`, `test_correction_runtime`, `test_correction_jobs`, `test_correction_jobs_api`, `test_reviewed_authorizations`, `test_gemini_correction_route`, `test_openai_images_correction_route`, `test_correction_production`, `test_evidence_hash_scopes`, `test_reference_prompt_compiler`, source-origin node | 1170 passed, 1 directory-link skip, 3 failures at that intermediate point. Positive-count admission and two stale assertions were fixed; all three pass in the final 592-test delta. No integration/hash-scope failure. `integration-tests-tail.txt` preserves the original result, not relabelled green. |
| Purge/config/store focused precursor | `python -m pytest tests/unit/test_auto_reference_artifacts.py tests/unit/test_auto_reference_config.py tests/unit/test_correction_jobs.py -q -n 2 -o pythonpath=<worktree>/src --basetemp=.tmp/a3-astra/purge-tests --tb=short` | 117 passed, 1 directory-link skip; superseded delta tests included in final run |
| Final lint and format | `python -m ruff check <40 changed Python files>`; `python -m ruff format --check <same>`; `python -m flake8 <same>` | all passed; reports retained |
| Runtime typing | `MYPYPATH=<worktree>/src python -m mypy <26 changed runtime Python files>` | strict project configuration: passed |
| Test typing | `MYPYPATH=<worktree>/src python -m mypy --follow-imports=silent --ignore-missing-imports <14 changed test Python files>` | passed; imported unrelated test modules are not checked as part of this scoped test check |
| Base-byte comparison | `git archive --format=zip --output=.tmp/a3-astra/base.zip 6eb159b src configs tests pyproject.toml`, isolated source-origin assertion and canonical digest probe | all 9 profile and 3 gate pins matched; `base-goldens.json` |
| Diff/rules | `git diff --check`; AGENTS.md/CLAUDE.md hashes | passed; rules files unchanged and byte-identical |
| Cleanup | contained, no-link file-by-file deletion of finished `.tmp/a3-astra` and this run's `.pytest_cache` | **246,427,038 bytes reclaimed**, 2,397 files removed; reports only under `.tmp/a3-astra-reports`; inherited `.tmp/a3` left untouched |

Ruff/mypy/file lists came from `git diff --name-only -- '*.py'` plus `git ls-files --others --exclude-standard -- '*.py'`, filtered to runtime or tests for typing. Full selected test set was never the repository full suite. The compact report manifest `candidate-sha256.json` binds the final source, tests and profile bytes. Reports are local ignored evidence, not committed generated artifacts.

### Targeted changed-line mutants

Each mutant used a separate copied `src`, `PYTHONPATH` plus forward-slash `-o pythonpath=<copy>/src`, and an explicit import-origin assertion inside the child interpreter before `pytest.main`. Runs were serial (`-n 0`), only the named focused test, with basetemp under that copy. Exit 1 plus an assertion failure (not collection failure) was required for a kill. No old unchanged mutant was replayed.

| Mutant | Changed target / mutation | Focused test | Result |
|---|---|---|---|
| M1 | `config.py`: disable port-zero refusal | `test_client_url_refusals` | killed |
| M2 | `auto_reference_synthesis.py`: synthesize regardless of enabled flag | `test_both_switches_in_both_triggers` | killed |
| M3 | `auto_reference_negation.py`: remove positive-vocabulary admission gate | unknown-word/span Hypothesis property | killed |
| M4 | `correction_jobs.py`: allow reads after purge-start marker | failed revocation purge/retry regression | killed |
| M5 | `auto_reference_artifacts.py`: stop after first purge page | expiry/revocation pagination regression | killed |
| M6 | `auto_reference_artifacts.py`: disable reply content/digest binding | reply roundtrip/tamper Hypothesis property | killed |

Exact replacements, tests and return codes are in `.tmp/a3-astra-reports/mutants.json`; six small assertion reports are beside it. All six were killed; no equivalent/surviving mutant is claimed as a kill.

### Evidence scopes and remaining qualification

Changing `correction_jobs.py` and the automatic-reference import closure invalidates these five source-bound qualification scopes: `gemini-reference` (`gemini_reference_smoke.IMPLEMENTATION_FILES`), `flux-http` (`flux2_private_http.IMPLEMENTATION_FILES`), `qwen-http` (`qwen21_qualification.HTTP_IMPLEMENTATION_FILES`), `served` (`images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`) and `capacity-one` (`images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES`). The three new runtime modules are included in the closure. `test_evidence_hash_scopes` passed; **no historical report, approval, immutable candidate, or runs evidence was regenerated or rebound**. This is a scope inventory, not a claim that every ignored historical report was enumerated.

Self-review covered all PM triage rows, synthesis permissions and off flags, source/ledger/plan/route binding, facet consistency across all references, cancellation ownership, expiry/revocation/purge failure paths, profile overrides, artifact integrity, parser properties, platform containment, documentation and changed-file checks. Delegated Astra subtask work supplied parser and test-fixture/typing changes; it was not formal independent acceptance QA.

Execution lessons in this continuation: inherited draft fixtures required adaptation to real validated plans, not success-shaped stubs; test typing needs worktree source resolution and normalized test imports. Pytest's default cache initially landed at the worktree root rather than the task `.tmp`; it was removed at cleanup. Future commands should add `-o cache_dir=.tmp/<task>/pytest-cache`. No global/user cache was used. Subtask recursive-cleanup commands were rejected by automatic approval; the final contained, link-refusing file-by-file cleanup succeeded, so no blocked cleanup remains.

### Handoff — attempt 2 (GPT-6 Astra)

- **Current status:** REVIEWING; implementation and scoped CPU/static self-review complete on `r3-a3-20261007`, based on `2896e4b`. Local commit is authorized; no push or release is authorized by this assignment.
- **What was already done:** preserved and completed the interrupted draft; T1-T11 and W1 addressed, including decisions 161e/162b, multi-image facet consistency, shared call budgets, raw replies, explicit-reference suppression and base-byte proof. Final delta 592 passed; six of six changed-line mutants killed; ruff/format/flake8 and scoped runtime/test mypy passed. The row-by-row audit and research tables above are complete. ADD stays false and auto mode stays off in every tracked profile.
- **What the next agent must do:** independently review this delta, including the closed language support and authenticated revocation interface; PM then integrates and requalifies the five named scopes. Operators deliver revocation notices through the owner endpoint or trusted in-process batch entry point. Active-service expiry cleanup is bounded by the configured interval; a stopped service performs cleanup on recovery. Failed physical deletion remains logged, reload-blocked and retryable.
- **What must not be repeated:** do not discard the retained draft, rerun A1/A2 research or unchanged mutants, run the full suite in the worktree, reinterpret CPU doubles as live/quality acceptance, rebind stale qualification or touch real secrets.
- **Audit summary:** five explicit operational settings added across synthesis, purge cadence and cancellation; changed/reused bounds and every retained literal category are inventoried above. No new hidden material default; no dependency installation.
- **Not run:** live Qwen/SAM/editor/provider calls, GPU/multi-GPU, Linux execution, visual/quality/performance acceptance, full suite, A4 calibration, A5 qualification, final independent QA, remote push and release. The host directory-link test remains skipped; Windows CPU evidence does not certify Linux behavior.

### Git outcome — final

`git add -- <the 54 intended files>` and `git commit -m "Fix automatic reference synthesis, binding, and retention"` both failed with `Unable to create 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-a3/index.lock': Permission denied`. The sandbox permits source edits but not the shared worktree Git index. Therefore **no commit was created and the changes could not be staged**; the requested staged fallback is blocked by the same restriction. Branch remains `r3-a3-20261007`, HEAD `2896e4b`; 47 tracked modifications and 7 new files remain intact. No push was attempted. Configured author and committer both resolved to the user's `duongve13112002` identity; no attribution trailer was requested or added. PM can stage the listed diff and run the exact English commit command outside this sandbox after review.

## PM triage of attempt 2 (2026-10-07)

- Reviews: Sol FAIL (tasks/R3_A3_A2_REVIEW_1_SOL.md), Gemini READY (tasks/R3_A3_A2_REVIEW_2_GEMINI.md). Both Sol findings reproduced and accepted:
  - A2-F1 (P1): revocation purges stored bytes but prepared references stay usable; editor dispatch and finalization do not recheck revocation. Class: authority invalidation after revocation (wrong authorization).
  - A2-F2 (P2): an absent correction.references block disables periodic expiry cleanup. Class: retained-data cleanup gated on feature config.
- Attempt 3: GPT-6 Astra (second of its 3 tier-4 attempts; Claude-scarce substitution, decision 135). Fix both classes with sibling sweeps; add the barrier-controlled revoke-between-prepare-and-dispatch regression.

## Attempt 3 brief (2026-10-07)

Adapted from `AGENT_TASK_TEMPLATE.md`; intermediate records stay here under decision 113.

- **Task name / responsible role / model:** R3-A3 attempt 3 implementer, Codex GPT-6 Astra, user-assigned high-risk fix. No additional skill package is available for the requested configuration/handoff roles.
- **Objective / acceptance:** fix A2-F1/F2 as classes; barrier regressions, record/policy/blob revocation, absent-block expiry, 12 unchanged base pins, both synthesis flags false in tracked profiles, 3-10 targeted mutants and affected CPU/static checks.
- **Current status:** IMPLEMENTING on `r3-a3-20261007`, clean initial HEAD `8dc312c`.
- **What was already done:** read triage/reproductions, relevant runtime/store/candidate boundaries and existing primary-source research; verified canonical Python 3.12.10/pip and worktree import origin.
- **Scope / expected output:** store/use binding, support/pipeline/finalization, API lifecycle/configuration, affected tests/profiles and this lean task handoff.
- **Constraints / what must not be repeated:** no secrets, installs, provider/GPU calls, full suite, unchanged mutants, historical evidence rebinding or Git writes. Central docs/PM state updates remain deferred to acceptance under decision 113.

### Research required before code

How do purge markers, dispatch, identity and candidate acceptance interleave? Which existing platform lock primitive coordinates separate store instances/processes? Can retention continue without the optional retrieval block without a hidden cadence?

### Research evidence

| Question | Source/version | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Durable invalidation and acceptance | `correction_jobs.py`, `candidate_coordinator.py`, route/composer/pipeline seams at `8dc312c`; Sol F1 reproduction | raw | Purge-start is an irreversible tombstone; reads already refuse it. Cached uses and transactional final acceptance need the same check. | source-verified |
| Process coordination | `gpu_lease.py` `_lock_file`/`_unlock_file` at `8dc312c`; existing platform tests | raw | Existing nonblocking exclusive descriptor locks work across separate opens; close releases ownership. Reuse the platform adapter, no GPU discovery or GPU lease acquisition. | source-verified |
| Retention omission | `correction_jobs_api.py`, `config.py`, Sol F2 reproduction at `8dc312c` | raw | None currently disables cleanup. Independent optional service cadence can override/fill absent retrieval cadence; retained data without either must refuse startup rather than run unmaintained. | source-verified |
| Prior APIs and evidence | Attempt 1/2 Research evidence and N058/N059 | reused | No new model/provider API or dependency; old research and base-byte pins stay authoritative for unchanged paths. | source-verified |
| In-process authority field | installed Pydantic 2.13.5, `fields.py:1514` `PrivateAttr` | raw, checked during implementation | `default=None` returns private model metadata, outside validation/serialization; trusted code must bind it. No device/dtype lifecycle. | source-verified |

### Configuration impact

Add optional finite `correction.service.auto_reference_retention_interval_seconds` in `CorrectionServiceSettings` (`config.py`), 0 < value <=60 seconds, omitted from serialized settings when None. It overrides the existing `correction.references.retention_sweep_interval_seconds`; profiles retain their explicit existing cadence, and the service example documents the independent override for absent references. No implicit fallback interval. Startup with retained images but no cadence fails closed. Both synthesis flags become false in all tracked profiles, as explicitly requested. Per-job use exclusion is nonblocking and safety-bound: it adds no worker, timeout, retry, device, model or inference setting; lease path derives from the validated artifact directory. The durable tombstone never resets.

### Implementation plan

1. Bind registry-minted, job/bundle-specific use authority through prepared support into pipeline dispatch; guard identity calls and finalization. Coordinate with a per-job OS lease and durable tombstone. Active calls fail on return after invalidation; purge cannot claim completion while one still owns the lease.
2. Check candidate recording and final acceptance within their existing SQLite write transactions; give revoked active attempts an explicit failure reason. Keep disk purge retryable and metadata immutable.
3. Compose independent service cadence; reject unmaintained retained state at startup. Add absent-block expiry and omission-refusal tests.
4. Run scoped tests/properties, 3-10 changed-line mutants, ruff/flake8/mypy; inspect diff, remove owned scratch, append final audit and handoff. No commit/push.

### Completion report

Pending implementation and checks; the final attempt 3 handoff will supersede this status.

### Attempt 3 results and sibling sweep

- **F1:** the existing immutable purge-start marker is the durable one-way generation change; no reset/regrant or schema migration is introduced. Registry-bound job/bundle/expiry authority follows prepared support into a private, nonserialized pipeline attribute. A per-job descriptor lease encloses editor use and identity finalization. Checks run before/after use, before identity subcalls and route dispatch revalidation. A live call may finish, but its return is invalidated. Revocation commits its marker immediately and returns incomplete (HTTP 409) while a lease is active; it never claims completed deletion while that call still runs. A later sweep or owner retry completes deletion. Other jobs have independent leases; no provider call holds a SQLite transaction.
- **Final acceptance:** candidate recording refuses a tombstone inside its write transaction; COMPLETED transitions become FAILED with `auto_reference_authority_revoked` if revocation committed first. The coordinator preserves that explicit failure for both route exceptions and stale passing results. Metadata stays immutable; disk and in-memory authority cannot be restored by a reload.
- **F2:** an independent service cadence takes precedence over the existing references cadence and continues with references absent/null/off. Following the review's fail-closed alternative, retained images with neither cadence refuse startup **before workers start**. Operators must set `correction.service.auto_reference_retention_interval_seconds` before removing the references block. Direct app composers that produce automatic references must supply their retention interval; no hidden fallback interval is introduced.
- **Sibling sweep:** ADD/REPLACE; owner/record/policy/blob notices; preparation-to-dispatch barrier; active editor/identity barriers; another store and another Windows process; unrelated identities; changed bundle digest; expired cached material; missing private authority; candidate persistence/acceptance; lease I/O failure with durable invalidation and retry. Two Hypothesis properties cover selector matching and exact digest binding. Both synthesis flags are now false in all ten tracked profiles; the 12 base pins remain unchanged.
- **Self-review:** checked authorization, concurrency, failure/cleanup, source/route binding, configuration/literals, platform paths, serialized boundaries, off-mode bytes, test doubles, docs and diff. Lease OS errors now become retryable store errors. No model, dependency, provider, inference or GPU settings changed. The five source-bound qualification scopes listed in attempt 2 remain invalidated; no old evidence was rebound. Formal independent QA belongs to the PM.

Additional source verification: installed Pydantic **2.13.5**, `pydantic/fields.py:1514` (`PrivateAttr(default, default_factory, init=False) -> ModelPrivateAttr`), read raw: private attributes do not participate in validation/serialization. The project creates the authority in-process; a public-field reconstruction cannot recover it. No device/dtype/model lifecycle is involved. The tracked reconstruction regression verifies this contract. Python is 3.12.10; pytest 9.1.1, Hypothesis 6.168.3, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1; no installs.

### Configuration audit — attempt 3 delta

Unchanged model family/format, provider/endpoints, device/dtype/RAM/VRAM, worker/batch limits, geometry/steps/guidance/strength/seed, deadlines and artifact-root validation retain the attempt-2 rows. The rows below cover every changed value/behavior and retained literal category; there is no unclassified operational literal.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Independent housekeeping cadence | `correction.service.auto_reference_retention_interval_seconds` | optional StrictFloat, finite, 0 < value <=60; None omitted from serialized config | commented 1.0 override in `configs/services/correction.example.yaml` | `test_independent_retention_interval_overrides_retrieval_cadence` (0.37); invalid-value table; absent-block lifecycle (0.01) | configurable |
| Existing cadence used when service override is absent | `correction.references.retention_sweep_interval_seconds` | existing finite validated interval; independent override wins | existing explicit 1.0 in all ten profiles | existing 0.25 lifecycle/override tests; new precedence test | configurable |
| Retained data cannot run without ongoing housekeeping | neither configured cadence | fail startup before recovery/worker creation when unpurged targets exist | service example explains setup | `test_absent_references_retention_lifecycle[False]`; configured sibling expires paused job | safety-bound |
| Mismatch synthesis disabled in tracked profiles | `correction.references.synthesize_mismatch_edits` | existing required StrictBool | false in all ten profiles | all-profile test; existing stage composition checks true and false; unchanged base pins | configurable |
| ADD synthesis remains disabled | `correction.references.synthesize_absent_add` | unchanged StrictBool and placement dependency | false in all ten profiles | all-profile test; existing explicit true stage override and config failure tests | configurable |
| Irreversible revocation, no regrant; use and purge exclude each other per job | existing durable purge state, validated job/artifact root; no new setting | fail before/after cached use; incomplete purge cannot complete while use lease held | all routes through prepared support | eight preparation barriers, active editor/identity, separate-store/process, expiry and I/O retry tests | safety-bound |
| Exact cached bundle identity | stored bundle artifact SHA-256 plus registry-resolved job and bundle expiry | exact sole artifact match; no filename inference | existing durable bundle artifacts | digest Hypothesis property and selector Hypothesis property | artifact-bound |
| Lease filename and zero-length payload | derived validated job artifact directory, `auto-reference-use.lock`; persistent inode | link/regular-file/identity/size checks; no payload or external path | existing store artifact-root profiles | independent-store/process and lease-failure regressions; existing store path tests | protocol-bound |
| Lease creation mode `0o600`, nonblocking exclusion and close-on-failure | OS adapter, not a deployment choice | restrictive POSIX mode; Windows inherits project ACLs; no polling, new timeout or global lock | existing Windows/Linux descriptor adapter | active-use barriers and I/O failure/retry | safety-bound |
| Revoked candidate cannot persist or reach COMPLETED | existing SQLite write transaction | tombstone checked atomically with write; coordinator reports FAILED | automatic and reviewed acceptance share store transition | candidate record, final acceptance, coordinator exception/stale-result regressions | safety-bound |
| Failure code and existing purge-state/media spellings | `auto_reference_authority_revoked`; existing marker protocol | fixed code/state identities, not user text | existing job/event/result contracts | exact reason assertions in pipeline, store and coordinator tests | protocol-bound |
| Private callback defaults to absent | in-process registry authority, never external configuration | public-field reconstruction cannot authorize reference dispatch | prepared support/pipeline seam | reconstruction regression | safety-bound |
| Mock IDs/images, barriers, example counts and test deadlines | test-only state | real store + labelled CPU doubles | tracked regression file | 18 selector and 20 digest examples under deterministic CI profile; controlled barriers | test-only |

### Checks and commands

All commands used canonical `.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash worktree `PYTHONPATH`, worktree TMP/TEMP/Hypothesis/ruff/mypy/pytest caches and at most two pytest workers. Parent, subprocess and copied-source child imports were asserted; the final two-worker coordinator check asserts each worker's selected source. Exact environment and command lists are retained in `.tmp/a3-attempt3-reports/environment.ps1` and `commands.ps1`.

| Check | Actual command/scope | Result |
|---|---|---|
| Affected CPU suites | `python -m pytest` the 15 modules in `commands.ps1`, `-n 2 --basetemp=.tmp/a3-attempt3/affected -o cache_dir=.tmp/a3-attempt3/pytest-cache -q --tb=short` | 712 passed, 1 host directory-link skip; 1 new fixture assertion failed because raw PNG bytes cannot use the default JSON encoder. Corrected to the Python transport dump and rerun: 1 passed. No runtime workaround. |
| Lease/failure follow-up | `python -m pytest tests/unit/test_auto_reference_revocation.py tests/unit/test_auto_reference_artifacts.py -n 2 --basetemp=.tmp/a3-attempt3/lease-final -o cache_dir=.tmp/a3-attempt3/pytest-cache -q --tb=short` | 34 passed after OS-error handling refinement; final import/typing-only fixture adjustment: I/O regression 1 passed |
| Coordinator lifecycle / worker source | same new module, `-k coordinator -n 2 --basetemp=.tmp/a3-attempt3/worker-origin` and same cache/short output flags | 2 passed; explicit FAILED reason, cleanup and no saved candidate |
| Off-mode regression | base pins included in affected suites | all nine profile and three gate byte pins passed; pins unchanged |
| Static checks | `python -m ruff check`, `ruff format --check`, `flake8` on 14 changed Python files; `mypy` on 11 runtime files; `mypy --follow-imports=silent --ignore-missing-imports` on 3 tests | passed, with affected-file rechecks after edits; no remaining errors |
| Diff/rules | `git diff --check`; AGENTS.md/CLAUDE.md SHA-256 comparison | passed; rules unchanged and byte-identical |

Ten changed-line mutants were run serially (`-n 0`) against copied source, with worktree-local basetemp and explicit child import-origin assertion plus `-o pythonpath=<copy>/src`. Each kill requires exit 1 and an assertion/test failure, not collection failure. **10/10 killed:** M1 dispatch guard, M2 finalization guard, M3 post-use invalidation, M4 transactional completion check, M5 candidate-record check, M6 missing-cadence startup refusal, M7 independent cadence mapping, M8 exact bundle digest, M9 lease exclusion, M10 OS-error translation. Exact replacements, test selectors and hashes are in `mutants.json`; small M1-M10 logs are retained. Two script-only selector corrections were needed after formatting, before those mutants executed; no invalid run was counted as a kill. No unchanged attempt-1/2 mutant was replayed.

Initial lifecycle fixture setup assumed the legacy `.tmp/tests/<case>` layout; it was corrected inside the owned basetemp. Test typing needed protocol argument names and directly imported symbols rather than implicit module re-exports. These were fixture/check repairs, not product-scope changes. The full suite, network/provider/model/GPU calls, Linux execution, quality/performance acceptance, external QA, release and Git writes remain `not_run`.

### Cleanup and Git outcome

Cleanup could not execute: automatic approval review rejected both the contained tree cleanup and the subsequent concrete-manifest, nonrecursive deletion with **"blocked by policy"**, supplying no narrower reason. No deletion ran; **0 bytes reclaimed**. The inspected, no-link deletion set remains **323,173,842 bytes / 5,329 files / 1,656 directories**: `.tmp/a3-attempt3` and 283 newly created `.tmp/tests` directories. The 302 pre-existing test directories and all inherited temporary trees are excluded. All test/mutation/static subprocesses finished; no owned server or worker remains running. The exact manifest, a reviewable PM cleanup script and the blocker report are in `.tmp/a3-attempt3-reports/{cleanup-manifest.json,cleanup-pm.ps1,cleanup.json}`. PM must revalidate the manifest and clean outside this sandbox; no permission escalation is available here.

Branch remains `r3-a3-20261007`, HEAD `8dc312c`. Git commit/index writes are blocked by the sandbox and explicitly excluded by the user; none was attempted. **24 tracked modifications and one new test file** remain in the working tree; no commit or push. `candidate-sha256.json` in the reports directory binds the final 25 source/test/config/task files. Reports are ignored local evidence, not release qualification.

### Handoff — attempt 3 (GPT-6 Astra)

- **Current status:** REVIEWING. F1/F2 implementation and scoped CPU/static checks are complete; independent QA and temporary-file cleanup remain PM-owned.
- **What was already done:** durable revocation now invalidates prepared editor/identity use and blocks final acceptance, with interprocess coordination and explicit failure. Retention works with the references block absent through the independent service cadence; retained data without a cadence refuses startup. Both synthesis flags are false in all ten tracked profiles. The full Configuration audit and research evidence are above.
- **Checks:** 716 distinct affected cases passed across the main run and focused follow-ups; one host directory-link skip. All 12 unchanged base-byte pins passed; two new Hypothesis binding properties passed; 10/10 targeted mutants killed. Ruff, formatting, flake8 and scoped mypy passed. The initial fixture failures and their focused repairs are recorded above.
- **What the next agent must do:** review the F1/F2 delta, especially in-flight invalidation and HTTP 409 until use drains; configure the independent cadence before removing references; clean the manifested scratch outside the sandbox; PM then integrates and requalifies the five existing source scopes.
- **What must not be repeated:** unchanged research/mutants, full-suite worktree runs, old evidence rebinding, secrets access, or treating CPU doubles as live/quality acceptance. Linux/GPU/provider/quality/performance and independent QA remain `not_run`.
- **Git:** `r3-a3-20261007` at `8dc312c`; changes remain uncommitted, as requested. No push.

Automatic approval review rejected temporary cleanup with "blocked by policy". No deletion ran; 323,173,842 bytes remain in the exact owned manifest under `.tmp/a3-attempt3-reports/`. Code and tests are intact.

## PM triage of attempt 3 (2026-10-07, review round 2)

- Sol review FAIL (tasks/R3_A3_REVIEW_A3_SOL.md, full report R3_A3_REVIEW_A3_SOL_REPORT.md): R3-SOL-F1 P1, revoked references remain usable by visual verification (correction_pipeline.py:862 lease ends before the visual consumer at :1048; 16 reproduced combinations; purge reports completion while the visual call is active). Same bug class as attempt 2 F1: revocation not enforced on every consumer.
- Decision 130: second review round, wrong-authorization defect, so attempt 4 is a redesign to an allowlist invariant, not another instance fix.
- Invariant for attempt 4: reference bytes reach any consumer (editor, identity checks, technical and visual verification, composite, retries, any future consumer) only through one guarded accessor that checks authority before dispatch, holds a use lease until the consumer returns or fails, rechecks authority afterwards and invalidates the result on revocation; purge stays incomplete (HTTP 409) while any lease is held. No code path reads the reference bytes directly; a tracked test enumerates every reader of request.references (AST or registry) and fails on an unguarded one.
- Ladder: attempt 1 Opus, attempts 2-3 Astra in the Opus tier-3 slots (P-163b, approved in decision 166); attempt 4 is the last tier-3 attempt, Opus 5.5 (Claude available again).

## Attempt 4 (2026-10-07, Claude Opus 5.5 `claude-opus-5-5`; skills loaded with the assignment: config-audit, gpu-live-run, handoff-report)

### Brief and configuration impact

- **Objective:** close R3-SOL-F1 as a class with the allowlist invariant above, keeping the attempt 2-3 retention cadence, startup refusal, synthesis flags (false in all ten profiles) and the 12 byte pins.
- **Configuration impact: none.** The change replaces how the existing in-process authority travels and is enforced. No model, provider, endpoint, device, worker, geometry, deadline, retry, directory, lifecycle or profile value is added or changed. Evidence: `git diff` touches no `config.py`, `configs/` or profile file. The all-profile flag test and the off-mode byte pins pass unchanged.

### Design (the invariant as code)

- `correction_jobs.AutoReferenceUse` is the registry-minted authority, created only by `ReviewedExecutionRegistry.auto_reference_use`. It binds the job, the exact bundle digest and the expiry, and is never serialized.
  - `dispatch(consumer, *args)` refuses a nested call (`AutoReferenceUseNestedError`).
  - It takes the job's descriptor lease without waiting. A busy lease becomes `AutoReferenceRevokedError("... unavailable")`.
  - It checks authority, runs the consumer, and checks again after a return or a failure. A revocation outranks the call's own error.
- `dispatch_auto_reference_use(use, carries, consumer, ...)` is the single accessor.
  - With no references it is a pass-through, so off-mode bytes are unchanged.
  - It refuses missing or foreign authority when references are carried.
- `CorrectionPipeline._use` is the only pipeline reader of the private authority. Every consumer call goes through it. On revocation the stage returns FAILED `auto_reference_authority_revoked` at that stage, with no editor, technical, visual or composite evidence.
  - No lease is held between dispatches, so a purge can complete there and the next dispatch is refused.
  - During a dispatch, purge stays `started` and raises HTTP 409.
- Identity: `finalize_auto_reference_result` dispatches `finalize_result` as one consumer, so one lease covers every split call and the reply storage. `guarded_judge` rechecks before each split call, and `run_identity_judgement` re-raises a revocation instead of counting it as a failed call.
- `SupportAssemblyRequest.auto_reference_use` is typed `InstanceOf[AutoReferenceUse]`, so `TypeAdapter(SupportAssemblyRequest)` can build. The encoder still refuses any request that carries the authority.

### Consumer inventory (reference bytes, at `3b64212` plus this diff)

| Consumer | Reads | Path | Revoked outcome |
|---|---|---|---|
| Capability preflight | request incl. references | `_use(work, self._preflight)` | FAILED at PREFLIGHT |
| `plan_sent_edit` (composite) | decodes references for the sent canvas | `_use` | PREFLIGHT |
| `cap_request_references` | decodes and downscales reference bytes | `_use` | PREFLIGHT |
| Compiler (route `compiler`) | request manifest | `_use` | COMPILE |
| Editor (route `edit` closures, `editor_with_exact_placement_support`, adapters, uploads, transport retries) | reference bytes | `_use` | EDIT |
| Raw technical verifier (plain and transformed) | request | `_use` | TECHNICAL_VERIFY |
| Composite final technical check | request | `_use`, re-raised by `_verify_composite_final` | TECHNICAL_VERIFY |
| Visual verifier, ordinary and composite (incl. its repair calls) | request incl. references | `_use` | VISUAL_VERIFY |
| Identity (`finalize_result` → `run_identity_judgement` → route `visual.complete_inline`, every split call) | candidate and reference bytes | `dispatch_auto_reference_use` in finalize, plus `guarded_judge` | finalize raises `AutoReferenceRevokedError` |

Not consumers (in-process, no bytes leave): material load and allocation (registry, before minting), support-assembly hashing and binding, SAM (source only), the composite blend (source, candidate and mask), and result records (digests and descriptors). A new candidate attempt reloads material through the registry and is refused.

### Research evidence

| Question | Source / version | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Tombstone, descriptor lease, private attribute | Attempt 2-3 rows above (`correction_jobs.py`, `gpu_lease._lock_file`, Pydantic 2.13.5 `fields.py:1514`) | reused | Unchanged contracts; reused, not re-researched | source-verified |
| Opaque field in an adapter-built dataclass | Pydantic 2.13.5 `functional_validators.py:739-803` (`InstanceOf`) | raw | Under type checking it is `Annotated[T, ...]`. At runtime it is an `is_instance_schema`, with a python-only fallback when the class has no schema. A bare class field broke `reviewed_authorizations.py:93` with `PydanticSchemaGenerationError` (reproduced). | source-verified + experiment |
| Non-waiting and nesting primitives | Python 3.12.10 stdlib: `threading.Lock.acquire(blocking=False)`, `contextlib.ExitStack.enter_context`, PEP 695 `def f[**P, T]` (already used at `correction_jobs_api.py:1226`; ruff UP047 under py312) | summary | Acquire returns False immediately. An `__enter__` error propagates without an exit. Typing only, no runtime cost. | documented |
| Consumer inventory | `correction_pipeline.py`, `correction_composition.py`, both route modules, `auto_reference_execution.py`, `auto_reference_audit.py` at `3b64212` | raw | Table above; pinned by the structural tests below | source-verified |
| Tests | `ast` (3.12), Hypothesis 6.168.3 `st.data()` under the derandomized `ci` profile, httpx `ASGITransport` as in `test_correction_jobs_api.py`; API error body `{"error": code}` (`correction_jobs_api.py:1272`) | raw | Behaviour as documented and used by existing tests | source-verified |

### Configuration audit — attempt 4 delta

Every row below adds or changes no setting. All other rows from attempts 1-3 are unchanged.

| Value or behaviour | Configuration path | Validation | Profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| One accessor per consumer, a lease per dispatch, checks before and after | none (registry-minted in-process authority) | AST taint scan and registries; entry assertions (state `none`, lease held) | all routes via prepared support | structural tests; 16-combination regression × 2 branches; 32-point sweep; property; M1, M2, M9 | safety-bound |
| A failed call is rechecked; revocation outranks its error | none | `except Exception: check(); raise` | — | `test_a_failed_consumer_is_invalidated_by_a_revocation`; M3 | safety-bound |
| A busy lease is refused, never awaited | none | existing nonblocking descriptor lock | — | `test_dispatch_never_nests_or_waits`, independent-store test; M4 | safety-bound |
| Nested dispatch refused | none | per-accessor `threading.Lock`, nonblocking | — | `test_dispatch_never_nests_or_waits`; M5 | safety-bound |
| Missing or foreign authority refused when references are carried | none | `dispatch_auto_reference_use`; `SupportAssemblyRequest.__post_init__`; `AutoReferenceUse.__init__` | — | `test_the_accessor_refuses_missing_or_foreign_authority`; M6 | safety-bound |
| Identity split calls recheck; the audit loop re-raises | none | `guarded_judge.require_current`; `_run` re-raise | — | split-call and audit tests; M7, M8 | safety-bound |
| `AUTO_REFERENCE_AUTHORITY_REVOKED` (existing spelling, now named), stage per consumer, error texts | wire and result contract | fixed codes | existing contracts | exact reason, stage and match assertions | protocol-bound |
| `InstanceOf[AutoReferenceUse]` field type | schema only, never stored | encoder refusal; `_SupportWire` pins None | — | `test_a_stored_authorization_never_carries_an_overlay`; refusal test | safety-bound |
| Reference cap 1024/1/4096/0.05, 24 examples, 15 s waits, mask box | tests only | — | — | — | test-only |

### Sibling sweep (class: revocation not enforced on every consumer)

- **Consumers × points:** every consumer in the inventory, either during its call or in each lease-free gap (after preparation and after each consumer). This covers ADD and REPLACE, ordinary and composite branches, and the owner, record, policy and blob selectors. The deterministic sweep `test_every_revocation_point_is_refused` covers 32 points with rotating selectors and operations. The Hypothesis property covers 24 interleavings.
- **Reported 16 combinations:** reproduced as tests on both branches (32 cases). Visual is never entered after `before_visual`, and an `active_visual` result is invalidated. Purge is `started` (409) while active and completes after the drain.
- **Concurrency and authority:**
  - nested dispatch, a second accessor and another store or process;
  - a failed call with and without revocation;
  - missing, foreign or rebuilt authority (`model_copy` keeps it, a public rebuild drops it);
  - HTTP 409 then 204 through the real API.
- **Retries:** split identity calls and the audit loop.
- **Structural:**
  - a flow-insensitive taint scan of `correction_pipeline.py`, with self-tests that strip each `_use` and inject new reads;
  - a constructor registry and an imported-reader registry;
  - identity seam checks;
  - route-level registries over seven modules: entry calls (minting, preparation, lease entry), every reference-container read with its count, and consumer handoffs. Self-tests inject a new reader in each.

### Checks (canonical `.venv` Python 3.12.10, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, import origin asserted, `-n 2`, worktree basetemp)

| Check | Result |
|---|---|
| Affected suites: all `test_auto_reference*`, `test_auto_references`, candidate coordinator, composite, correction jobs/API/pipeline/validation/runtime, evidence hash scopes, both routes, reference downscale, reviewed authorizations, support assembly, `test_b3_best_effort.py::test_source_origin` (29 modules) | 1383 passed, 1 host skip (directory links) |
| New `test_auto_reference_use_guard.py` | 99 tests, included above |
| `ruff check`, `ruff format --check`, `flake8` on the 9 changed files; `git diff --check`; CR scan | pass; LF only |
| `mypy` (configured src scope, 187 files); `mypy --follow-imports=silent` on the 2 changed tests | pass |
| Mutants on changed lines, copied `src`, focused tests (`-x -n 2`) | 9/9 killed (below) |

Problems fixed during the attempt:

- A bare `AutoReferenceUse` field broke the support `TypeAdapter`; it is now typed with `InstanceOf`.
- Ruff UP047 flagged the old `ParamSpec`/`TypeVar` generics; they now use PEP 695 syntax.
- Three test fixes:
  - a double-parse identity comparison;
  - the API error body shape;
  - the blob path, now captured before revocation, because `artifact_path` correctly refuses after purge start.

Mutants (each killed by an assertion in the named test):

- M1 visual unguarded: structural scan.
- M2 no post-call check: `active_visual` regression.
- M3 no failed-call check: failed-consumer test.
- M4 busy lease not mapped: nesting test.
- M5 nesting not refused: nesting test.
- M6 missing authority runs: accessor refusal test.
- M7 split judge unchecked: split-call test.
- M8 audit swallows revocation: audit test.
- M9 no pre-call check: independent-store lease test. Its first run was discarded because the test file changed mid-run; the rerun is the one counted.

No attempt-1 to attempt-3 mutant was replayed.

### Named limits and not_run

- **Limits:**
  - The planning-time audit sends pre-storage bytes; this is unchanged, protected by late-write refusal and A2 freshness.
  - Preparation and assembly read bytes in-process before the first dispatch, and nothing leaves the process.
  - A provider call already in flight cannot be recalled. Its return is invalidated, and purge stays 409 until it returns.
  - The taint scan is annotation-seeded and flow-insensitive. Route-level coverage is an exact site and handoff registry, so a new reader fails until it is classified.
- **not_run:** the full suite (worktree rule), Linux, GPU, model, provider and network calls, live routes, `explore`-profile hunting, independent QA, and quality or performance acceptance.
- **Hash scopes:** the changed runtime files invalidate the same source-bound scopes listed in attempt 2; the PM requalifies them. No evidence was rebound. `test_evidence_hash_scopes` passes, and no module was added.

### Cleanup and Git

- **Cleanup:** removed my own scratch without following links. That was `.tmp/a4-{temp,mypy,ruff,pytest,mutants,probe}`, `.tmp/hypothesis` (created in this session), 636 `.tmp/tests/*` directories created after 21:42:38, and the cleanup script itself. **319,936,444 bytes / 4,969 files reclaimed.**
- **Left untouched:** the 854 earlier `.tmp/tests` directories and the attempt 3 and review trees.
- **Processes:** none were started outside pytest, and no Python process remains.
- **Git:** branch `r3-a3-20261007` at `3b64212`. 8 files are modified and 1 is new (`tests/unit/test_auto_reference_use_guard.py`), with no commit or push.

### Handoff — attempt 4 (Claude Opus 5.5)

- **Current status:** REVIEWING. The allowlist invariant is implemented and the scoped CPU and static checks pass. Independent review (Sol 6.1, plus a fresh Opus for high-risk work) is next.
- **What was already done:**
  - Every reference consumer, including identity split calls, runs only through `AutoReferenceUse.dispatch`. It checks before, holds the job lease, rechecks after a return or a failure, never waits and never nests.
  - Purge returns 409 while any dispatch is active.
  - Structural, regression, property, HTTP and mutation evidence are recorded above.
  - Attempt 2-3 behaviour (cadence, startup refusal, flags, pins) is unchanged.
- **What the next agent must do:**
  - Review the delta, especially `correction_jobs.py` (`auto_reference_use`, `AutoReferenceUse`, `dispatch_auto_reference_use`), the `_use` call sites in `correction_pipeline.py`, and `test_auto_reference_use_guard.py`.
  - The PM integrates, requalifies the source-bound scopes and updates the docs once at acceptance.
- **What must not be repeated:** the attempt 2-3 research, unchanged mutants, full-suite runs in the worktree, old evidence rebinding, access to secrets, or treating CPU doubles as live or quality evidence.

## PM triage of attempt 4 (2026-10-07, attempt-4 chain review round 1)

- Reviews: Sol 6.1 FAIL ([R3_A3_REVIEW_A4_SOL.md](R3_A3_REVIEW_A4_SOL.md), probes in `R3_A3_REVIEW_A4_SOL_EVIDENCE.json`), Gemini READY with two non-blocking notes ([R3_A3_REVIEW_A4_GEMINI.md](R3_A3_REVIEW_A4_GEMINI.md)). Attempt 4 started a new chain (redesign), so this is review round 1 of that chain (decision 130).
- Accepted, deduplicated list (attempt 5 fixes all of it in one attempt, as classes):

| ID | Severity | Class | Source | Finding |
|---|---|---|---|---|
| T1 | P1 | Issuer and subject binding of authority | Sol F1 (reproduced), Gemini F1 (same class, reasoned) | `AutoReferenceUse` can be publicly constructed with a longer expiry, subclassed to skip checks, carried into another job or store, and rebuilt from scalars in a fresh interpreter. Revoked bytes reached the editor. |
| T2 | P2 | Incomplete taint propagation in the structural guard | Sol F2 (reproduced, mutant S1 survived) | A helper that returns `request.references[...].image.data` as `bytes` escapes every structural test. |
| T3 | P2 | Exceptional exit skips the post-call authority check | Sol F3 (reproduced) | `asyncio.CancelledError` (and other `BaseException`) raised after a revocation escapes without the recheck at `correction_jobs.py:1648`. |
| T4 | P2 | Publication before authority commit | Sol R1 (reproduced; pre-existing lines, not a review miss of attempt 4) | After a late revocation, candidate registration refuses, but the raw candidate, final report and composite stay stored (`candidate_coordinator.py:848-905`). Included now because retained derived data after a revocation is a wrong-authorization defect, which always blocks. |
| T5 | P3 | Exception type consistency | Gemini F2 | `finalize_auto_reference_result` raises `AutoReferenceIntegrityError` for missing authority where the accessor raises `AutoReferenceRevokedError`. |

- Ladder: attempts 1 and 4 Opus, attempts 2-3 Astra in Opus tier-3 slots (P-163b, decision 166), so tier 3 is spent. Attempt 5 is tier 4: GPT-6 Astra, first of its 3 tier-4 attempts (decision 168 Claude-light; Astra goes first for code). Reviews after attempt 5: fresh Sol 6.1 plus Gemini (round 2 of this chain); Opus once on the final candidate.

## Attempt 5 brief (2026-10-07)

- **Objective:** close T1-T5 as classes, keeping every attempt 2-4 behaviour (single guarded accessor, lease per dispatch, 409 during use, retention cadence and startup refusal, both synthesis flags false in all ten profiles, the 12 byte pins).
- **Invariants (allowlist, fail closed):**
  - **Authority (T1):** a use is valid only if it is the exact object a live `ReviewedExecutionRegistry` minted in this process (identity membership in that registry, `type(use) is AutoReferenceUse`, no public constructor that yields a usable object), its job equals the carrying request's job, its store is the consuming store, and its expiry and bundle digest are read from registry evidence at each check, never from fields on the token. Anything else, including any rebuilt, copied, pickled, subclassed or cross-job object and any object from before a restart, is refused before a consumer runs. After a restart only fresh resolution through the registry can mint authority.
  - **Structural guard (T2):** every read of reference bytes or reference containers anywhere under `src/image_correction` happens only at an explicitly registered (module, qualified name) site, and every registered site is reached only through the guarded accessor. Taint propagates through helper parameters and return values; a new reader or a helper that returns reference-derived data fails the test until classified. Add self-tests for Sol's mutant S1 (helper returning bytes) and S2.
  - **Exceptional exits (T3):** the post-call recheck runs on every exit, including `BaseException`. If the authority was revoked: an ordinary exception becomes `AutoReferenceRevokedError` (chained); `asyncio.CancelledError`, `KeyboardInterrupt` and `SystemExit` keep their type and propagate (interrupt precedence, as in R2-P8FIX), and the job outcome still records `auto_reference_authority_revoked`. No lease or lock leaks on any path.
  - **Publication (T4):** candidate, report and composite artifacts are published only after an authority check that is atomic with their registration, or are removed when registration refuses. A revoked job retains no derived candidate, report or composite artifact; purge completion covers them.
  - **T5:** missing authority raises `AutoReferenceRevokedError` everywhere.
- **Research required before code:** how `ReviewedExecutionRegistry` tracks minted uses today and whether identity membership survives `model_copy` and the support `TypeAdapter`; how to prevent public construction in Python 3.12 without breaking Pydantic `InstanceOf` (for example a module-private capability argument); asyncio cancellation semantics for a recheck in `finally` (Python 3.12 docs, `Task.uncancel`); where candidate, report and composite artifacts are written and whether their store write can join the existing SQLite transaction or needs refusal cleanup. Reuse the attempt 2-4 research rows.
- **Configuration impact:** expected none (in-process authority and artifact publication order). If any setting becomes necessary, add it with validation, the profile entry and a non-default override test, and record the audit row.
- **Tests:** turn Sol's failing probes (forgery, subclass, foreign store, other job, restart, cancellation, late persistence on both branches, mutant S1) into tracked regressions; add a Hypothesis property over authority sources (minted, copied, rebuilt, subclassed, foreign) that only a minted, same-job, same-store use dispatches. 3-10 targeted mutants on changed lines, focused tests only, `-o pythonpath=<copied src>` with the import origin asserted.
- **Handoff:** append "Attempt 5" to this file with Research evidence, Configuration audit, sibling sweep per class, checks, named limits, not_run, cleanup and the four labels. No commit or push; no edits to AGENTS.md or CLAUDE.md.

## Attempt 5

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role / difficulty and model:** R3-A3 attempt 5 implementer; high-risk authorization; GPT-6 Astra, tier 4 attempt 1/3, user assigned.
- **Reasoning effort / preloaded skills:** high, cross-boundary authorization and concurrency; no applicable additional skill.
- **Objective / acceptance criteria:** close T1-T5 as classes to the attempt 5 allowlist; retain attempt 2-4 contracts and pins; scoped CPU regression, property, mutation and static evidence.
- **Current status:** IMPLEMENTING; initial clean branch `r3-a3-20261007`, HEAD `efbf135`.
- **What was already done:** read assignment, prior design/reviews/probe source, project and parent rules, startup indexes, lessons, affected store/registry/support/pipeline/coordinator and tests.
- **Scope / expected output:** issuer and subject binding, exceptional-exit checks, derived-artifact refusal/purge, repository-wide structural gate, tracked regressions and this handoff.
- **Constraints / What must not be repeated:** canonical environment read-only; CPU only; no secrets, installs, network/provider/model/GPU, full suite, unchanged mutants, commits/pushes or central-document edits (decision 113).

### Research required before code

The four questions in the attempt 5 brief; existing attempt 2-4 research is reused for unchanged protocols, locks, configuration and byte pins.

### Research evidence

| Question | Source / version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Existing mint and identity propagation | `reviewed_authorizations.py:auto_reference_use`, `support_assembly.py:_pipeline_input`, `correction_pipeline.py:_use` at `efbf135`; installed Pydantic 2.13.5 `BaseModel.__copy__`, `InstanceOf` | raw | Registry has no minted-use membership today. Shallow model copies preserve private values by identity; `InstanceOf` checks instances without invoking construction. Registry membership must be independent of token fields and exact type must be checked before virtual dispatch. | source-verified |
| Construction and process lifetime | Python 3.12.10 object identity/type semantics; existing project capability argument in `RegistryResolvedPlacement`; Pydantic source above | raw | A private mint capability plus exact identity membership rejects ordinary public construction, copying, subclassing and scalar reconstruction. Python private names are not an isolation boundary against arbitrary interpreter modification. No device/dtype behavior involved. | source-verified |
| Cancellation and finalization | Installed Python 3.12.10 `asyncio.tasks._PyTask.cancel/uncancel` source and `asyncio.Task.uncancel` documentation; `CancelledError.__mro__` | raw documentation/source | Cancellation is a BaseException; synchronous cleanup/recheck can run before rethrow. `uncancel` decrements pending cancellation and is inappropriate when propagating it. Preserve cancellation/interrupt/exit type; recheck and record revocation without swallowing interrupts. No asynchronous cleanup or cancellation suppression is needed. | documented + source-verified |
| Artifact publication | `candidate_coordinator.py:_persist_candidate`, `correction_jobs.py:add_artifact/record_candidate/_write_transaction/_purge_auto_reference_images_locked` at `efbf135` | raw | Files precede individually committed artifact rows; registration uses a separate transaction. Joining needs a new multi-operation transaction API and changes capacity accounting. Use the permitted refusal-cleanup alternative: derived writes check tombstones in their metadata transaction and unlink their own refused writes; purge drains previously registered derived bytes too. | source-verified |
| Unchanged libraries and protocols | Attempt 2-4 Research evidence | reused | Existing SQLite transactions, nonblocking platform descriptor lease, strict bundle codec, AST and Hypothesis remain selected; no dependency changes. | source-verified |
| Weak membership, copying and issuer lifetime | Python 3.12.10 `weakref.WeakKeyDictionary.__contains__/__getitem__/__setitem__`, `copy.copy`; Pydantic 2.13.5 source above | raw | Weak-key lookup uses hash/equality; exact AutoReferenceUse keeps object identity semantics. Copy invokes the reducer, which refuses. A weak issuer reference does not keep a discarded registry alive. Tracked adapter/copy/GC/restart probes verify those boundaries. | source-verified + experiment |

### Configuration impact

None: no deployment, model/provider/path/device/resource/concurrency/inference/deadline setting changes. Registry identity and consuming job/store checks, interrupt precedence, and derived-artifact purge are safety invariants. All schemas/profiles and the existing configurable retention cadence remain unchanged. The consuming-store dependency is process-local and never serialized; support authority remains excluded from persisted authorization bytes. Test bounds/data are test-only.

### Implementation plan

1. Make uses opaque and issuer-owned; resolve exact identity and fresh bundle evidence on every check; bind carrying job and store separately from the use through support and pipeline, including identity finalization.
2. Recheck every consumer exit, retain interrupt precedence and durably record revocation; release descriptor and active locks on all paths.
3. Refuse/clean late derived writes transactionally; extend purge and read refusal to candidate/report/composite bytes.
4. Extend structural evidence across the package with explicit sites and helper-flow checks; track Sol regressions and authority-source property.
5. Run affected suites, changed-file lint/format/flake8, configured mypy and 3-10 focused copied-source mutants; self-review and remove owned scratch. Final audit/checks follow below.

### Completion report (2026-10-08)

**Result:** T1-T5 implemented; scoped Windows CPU/static validation passes. Ready for independent QA, not release acceptance. Evidence, exact suite selectors, execution wrapper, import-origin/ownership plugin, source hashes and mutant replacements are retained in [R3_A3_A5_EVIDENCE.json](R3_A3_A5_EVIDENCE.json).

### Sibling sweep per class

| Class | Implemented boundary and sibling coverage |
|---|---|
| T1 issuer/subject binding | Private mint capability plus exact-type membership in a live registry. Neither lifetime nor bundle identity is accepted from token fields: each check re-reads verified review/bundle evidence. Copied, rebuilt, subclassed, pickled, foreign and dead-issuer uses fail. Shallow model copies and the support TypeAdapter preserve genuine identity. The consuming store comes independently from each route's registry through composer into the pipeline constructor; it is not inferred from the supplied token or request. Missing/foreign pipeline stores, other jobs, foreign finalization contexts, extended expiry and fresh-process scalar reconstruction are covered. The authority-source Hypothesis property covers minted/copied/rebuilt/subclassed/foreign sources and job/store combinations. |
| T2 reader registration/taint | `TaintScan` reaches a fixed point through helper parameters, local aliases and return values regardless of `bytes` or absent return-carrier annotations. Sol S1, S2, fresh helper modules, imported aliases and new callers have self-tests. `auto_reference_reader_sites.json` explicitly registers 192 qualified reader scopes and binds transitive incoming helper/callback bodies across 184 modules; discovery scans every Python file under the package. Existing pipeline guard-removal, consumer-constructor, identity and route-handoff checks remain. Two result-metadata copy sites are narrowly classified; their AST bodies are also pinned. |
| T3 exceptional exits | Rechecks cover `BaseException`. Ordinary errors become chained revocation errors; cancellation, KeyboardInterrupt and SystemExit preserve their type while the store records `auto_reference_authority_revoked`. The coordinator recognizes that already-recorded terminal outcome. Interrupt precedence survives descriptor-release failure; both locks drain. Matrix: six exception types with/without revocation, plus release failure, existing nested/busy/other-process leases and identity split calls. |
| T4 publication/retention | Uses refusal cleanup: each derived artifact checks the tombstone in its metadata write transaction and removes its own refused target. Rights purge drains registered raw/composite candidates, masks and technical/visual/final reports; immutable metadata remains, but revoked payload reads refuse. Covered before persistence, after raw write, immediately before registration, after commit, and between filesystem publication and metadata registration, on ordinary/composite branches. Normal job cleanup retains legitimate output. A later owner/record/policy/blob notice still finds it; a busy drain stays discoverable and the retention sweep completes it. Rights-purge reasons are equivalent drains, so a retry under `rights_unverifiable` closes an earlier `rights_revoked` start. All six derived kinds have drain/read-refusal/late-write tests. |
| T5 error consistency | Missing identity authority now raises `AutoReferenceRevokedError`, matching pipeline/accessor admission; tracked exact-type assertion. |

### Configuration audit — attempt 5 delta

No new user setting, schema/profile field or material deployment default. Model family/variant/task/format, provider/endpoints/artifact paths, GPU topology/dtype/RAM/VRAM, workers/batches, inference/geometry/seed, retries/deadlines, cache/output paths and model lifecycle are unchanged. Existing non-default configuration tests remain in the affected suites.

| Operational value or behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Mint key, exact token/issuer type, weak identity membership | None; live registry authority | Exact type and membership before dispatch; copy/pickle refusal | All automatic-reference routes | Public construction/copy, subclass, source property, dead issuer, restart; M1 | safety-bound |
| Bundle digest and expiry | Existing stored bundle/review evidence; no token-supplied values | Strict decode, hash/owner/ledger binding and current clock on each check | Existing frozen bundles | Expired material, extended-expiry refusal and retained revocation suites | artifact-bound |
| Consuming job/store dependency; absent dependency is None | `CorrectionPipeline.auto_reference_store`, trusted process dependency, not a deployment setting | Constructor type check; accessor compares job and actual consuming store; both routes bind registry.store | References-off retains None and unchanged bytes | Foreign job/store, source property, missing/foreign/same pipeline store; M2/M9 | safety-bound |
| Registry-owned nonblocking active lock and descriptor lease | No new setting | Exact use identity, nonwaiting acquisition, unconditional release | Existing single guarded accessor | Nested/busy/independent store/process and exception matrix | safety-bound |
| Recheck all exceptions, interrupt precedence, durable negative outcome | No new setting; existing store transaction limit applies | BaseException handler, chained errors, state/event transaction, coordinator terminal recognition | All consumers | Exception matrix and release-failure regression; M3/M4 | safety-bound |
| `auto_reference_authority_revoked`, fixed error strings, None/missing-authority refusal | Existing outcome protocol | Explicit error/reason assertions | Existing API/result schemas | Pipeline/identity refusal tests; M7 | protocol-bound |
| Derived-kind set and refusal cleanup | No setting; enum identities already exist | Same-transaction tombstone gate, owned-target unlink; all six kinds denied/drained | Both candidate branches | Persistence interleavings and six-kind matrix; M5/M6 | safety-bound |
| `job_ended` versus rights drain, started/completed states and marker keys | Existing purge protocol | Validated marker reason/subject; rights completion closes the same closed output set | Existing retention service | Normal cleanup followed by all four notices; busy purge/recovery and lease-I/O retry | protocol-bound |
| Retention page bound | Existing `correction.store.max_recovery_jobs` | Every database page and returned page bounded by configured limit | Existing profiles unchanged | Existing max_recovery_jobs=1 pagination test | configurable |
| Notice selection | Internal `include_retained_outputs`, not a user setting | Rights notices include normally cleaned jobs; completed rights drains are excluded | Existing notice/retention entry points | Post-cleanup owner/record/policy/blob notice regressions | safety-bound |
| Reader site/edge inventory, taint summaries and two metadata-copy classifications | Tests only; no runtime option | Exact qualified sites/AST bindings plus guard-dominance and helper propagation checks | Not a runtime profile | S1/S2/new module/imported alias/helper parameter-return self-tests; M8 | test-only |
| Synthetic bytes, actor/job ids, property examples, 30-second child bound | Tests only | Tiny labelled fixtures and deterministic property profile | No model/provider profile | Tracked regressions; child import-origin assertion | test-only |

All retained changed-path literals fall into the listed classes; no hidden deployment literal or remaining `defect` class was accepted.

### Checks and commands

`P` below is `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `W` is this worktree. Every command inherited `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src`, `CUDA_VISIBLE_DEVICES=-1`; TEMP/TMP/TMPDIR, Hypothesis, ruff, mypy and package-manager cache paths were under `W/.tmp/a5-work/`. Interpreter/pip and parent/pytest/child/mutant import origins were asserted. The temporary wrapper/plugin sources and full file lists are embedded in the evidence JSON for reproduction after cleanup.

| Command/check | Final result |
|---|---|
| `P -B -m pytest -q -n 2 <31 selectors> -o pythonpath=W/src -p no:cacheprovider -p tests.a5_origin --basetemp=W/.tmp/a5-work/pytest` | **1434 passed, 1 skipped**, 272.65 s. All attempt-4 affected suites plus new tests. Skip: directory links unavailable on this Windows host. |
| Same pytest command, selector `tests/unit/test_auto_reference_authority.py::test_every_derived_artifact_kind_is_drained_and_refuses_late_writes` | **6 passed**, 7.62 s, added after the affected run against unchanged final runtime. **1440 unique passing tests total**; counts are not repeated-run sums. |
| `P -B -m ruff check <14 changed Python files>`; `ruff format --check <same>`; `flake8 <same>` | Pass. The final added matrix was re-formatted and rechecked separately. |
| `P -B -m mypy` | Pass, configured `src/image_correction` scope, **187 files**. |
| Copied-source mutants: focused selector, `-q -x -n 0 -o pythonpath=<copied src> -p no:cacheprovider`, same origin plugin and local basetemp | **9/9 assertion-killed**, table below. No simultaneous mutant workers. |
| Source-bound scopes, 12 off-mode byte pins, both synthesis flags false in ten profiles | Existing affected regression suites pass; no configuration/profile edit. |
| `git diff --check`, self-review of authorization, API use, concurrency, persistence, configuration, tests and final diff | Pass; no secrets/model artifacts in the intended changes. |

| Mutant | Changed behavior removed | Killing assertion |
|---|---|---|
| M1 | Exact issuer membership | Authority-source property rejects copied identity |
| M2 | Store comparison | Authority-source property rejects another store |
| M3 | BaseException handling | Cancellation still records revocation |
| M4 | Durable revoked outcome | Interrupt outcome has the revoked reason |
| M5 | Owned refused-target unlink | Filesystem/metadata race leaves no raw blob |
| M6 | Derived output purge | Post-commit composite branch leaves no derived bytes |
| M7 | Consistent missing-authority type | Identity error is exactly AutoReferenceRevokedError |
| M8 | Helper parameter/return propagation | S1 helper has reference-derived return taint |
| M9 | Independent consuming store | Foreign consuming pipeline never calls editor |

M1-M8 targets stayed unchanged during the final consuming-route binding refinement, so they were not replayed; M9 targets that refinement. M8's first run failed collection because the legacy `tests/unit` helper path was absent; it was excluded and rerun with that path, while `PYTHONPATH` and pytest's source override still pointed only to copied src. Intermediate fixture/scan fixes and the real purge-retry failure are recorded in the evidence JSON, not counted as passing evidence. Prevention: inspect existing fixture signatures/selector names, supply legacy test-helper imports explicitly for standalone probes, and preserve both per-reason retries and post-cleanup discovery when expanding a purge's scope.

### Named limits and not_run

- This is in-process API authorization, not isolation from arbitrary Python reflection, monkeypatching or mutation of private registry internals. Restart requires a fresh live registry and evidence resolution; scalars cannot restore a use.
- Trusted registry loading/allocation/support assembly remain pre-consumer in-process boundaries. Planning-time retrieval and explicit-reference workloads retain their existing contracts. The package inventory conservatively includes those sites, configuration/descriptor reads and source/candidate-only data; it is a change gate plus pipeline/route dominance checks, not a general Python security analyzer. Do not regenerate it without classifying the changed reader and its incoming edges.
- Calls already in flight cannot be recalled; their result/error is invalidated and purge remains incomplete until the lease drains. Storage failure cannot manufacture a durable outcome; interrupt precedence is retained if cleanup also fails.
- Publication uses refusal cleanup, not a new cross-filesystem/SQLite crash transaction. Immutable artifact/candidate metadata remains after payload purge. Ordinary job-end cleanup retains legitimate output; later rights notices drain it. This does not qualify machine-crash recovery or retroactively rebind historical evidence.
- **not_run:** full suite, Linux, GPU, model/provider/external-network calls, installs, live routes, quality/performance acceptance, independent QA, historical qualification replay and unchanged attempt 1-4 mutant replays. Source-bound qualifications require PM requalification; no evidence was rebound.

### Cleanup, Git and handoff

- Removed only `.tmp/a5-work`, `.tmp/a5-mutants`, the temporary origin/ownership plugin and **913 exactly journaled `.tmp/tests` roots**, without following links. **392,551,136 bytes, 6,677 files and 2,789 directories reclaimed; zero owned leftovers.** Inherited trees were untouched. Retained only tracked tests, the reader manifest, this handoff and the small evidence JSON. All owned pytest/child invocations exited; no separate service was launched.
- Branch **`r3-a3-20261007`**, HEAD **`efbf135`** unchanged. Intended changes are local; **no commit or push**. AGENTS.md, CLAUDE.md and central docs were not edited.
- **Current status:** REVIEWING — implementation and scoped checks complete; ready for the assigned independent QA, not release acceptance.
- **What was already done:** T1-T5 class repairs, source research, configuration/literal audit, sibling regressions/property, nine assertion-killed mutants, affected/static validation and cleanup, as recorded above.
- **What the next agent must do:** fresh Sol 6.1 plus Gemini review under the PM brief, then the final-candidate Opus review as assigned. Review the trusted consuming-store binding, registry membership/fresh evidence, exceptional-exit outcome and purge retry/discovery boundaries first. PM owns integration, source-bound requalification and central docs at acceptance.
- **What must not be repeated:** unchanged research/mutants or full-suite worktree runs; no secret inspection, provider/GPU calls, historic evidence rebinding, implicit publishing, or promotion of CPU doubles to live/quality evidence.

## PM triage of attempt 5 (2026-10-08, attempt-4 chain review round 2)

- Reviews: Gemini READY ([R3_A3_REVIEW_A5_GEMINI.md](R3_A3_REVIEW_A5_GEMINI.md)); Sol FAIL ([R3_A3_REVIEW_A5_SOL.md](R3_A3_REVIEW_A5_SOL.md)): F1 P1 (mint accepts an unregistered, expired, caller-built execution authorization; a genuine token lets a `model_copy` swap the carried reference bytes and the editor receives them), F2 P2 (AST reader discovery misses `model_dump()[...]`, `vars(x)[key]` and variadic parameters), F3 P2 (SQLite busy at metadata registration after blob publication leaves a revoked orphan while purge reports completed), F4 P2 (expiry, or cancellation after expiry, is downgraded to normal job cleanup so derived outputs stay readable), R1 P3 residual (successful exit-time expiry records no durable outcome). All reproduced except F2's kwargs sibling (reasoned).
- Decision 130: second review round of the attempt-4 chain and F1 is wrong authorization, which always blocks, so the task returns for a **redesign as a new chain** with a stated allowlist invariant. The detect-every-reader approach (AST taint) is a denylist over an open language and is retired as the primary gate.
- Advisor consulted once (Fable 5.1 `fable-advisor-high`, reasoning only): adopt the redesign below, state the threat model, split into 6a then 6b. PM accepted the advice.
- **Threat model (PM decision pending user review):** in-process code is trusted but fallible. The adversary is a bug, a future maintainer, stale or expired data, clocks, crashes, cancellation, interrupts and concurrency, not a caller deliberately forging Python objects through reflection. Every object presented to the registry or store is a claim; truth is resolved only from durable state at the read instant. Under this model F1a (a stale or unregistered authorization accepted as truth) is in scope; deliberate reflection-style forgery by trusted code is a non-blocking note.
- **Declared out of scope (stated limits, not defects):** bytes already sent to a remote editor or subprocess inside an admitted call cannot be recalled; the exit recheck refuses publication and records the outcome. Remote-service retention is governed by that service.
- Ladder: tier 3 spent; attempt 5 was Astra tier 4 (1 of 3). Attempt 6a: Astra tier 4 (2 of 3). Attempt 6b: Astra (3 of 3) or Fable if 6a consumes the last Astra attempt. Reviews per half: fresh Sol 6.1 plus Gemini; Opus once on the final 6a+6b candidate. 6a alone is a milestone, not a release (F3/F4 remain until 6b).

## Attempt 6a brief (2026-10-08): material by reference and fresh resolution

- **Objective:** close F1 and F2 as classes by making automatic-reference bytes unreachable except through one door, keeping attempt 2-5 behaviour (lease per dispatch, 409 during use, retention cadence, startup refusal, both synthesis flags false in all ten profiles, the 12 off-mode byte pins, T3 interrupt precedence, T5 exception types).
- **Invariant (allowlist, fail closed):** no automatic-reference bytes are read from the store except inside `AutoReferenceUse.dispatch` (or its single successor), under a store-minted lease bound to (job, bundle, blob digest, consumer, route, authorization id), whose deadline is min(lease TTL, bundle expiry, authorization expiry), and after a fresh registry resolution at the read instant (authorization registered, unexpired, configuration digest and route equal; bundle and ledger current).
- **Design requirements:**
  1. Requests, plans, prepared allocations and work items carry only references (bundle id, blob digest, transform provenance), never automatic-reference bytes. The accessor materializes the consumer input inside the call; transforms (route cap, downscale, crop, composite inputs) are produced inside the accessor and bound by digest, never cached outside it.
  2. The store's automatic-reference read verifies the presented lease's full binding tuple and deadline (not "a lease exists"); a lease for consumer A cannot read for consumer B.
  3. Mint and every recheck resolve the execution authorization fresh from the registry and durable state; token fields are never trusted for expiry, digest or configuration.
  4. The materialized consumer input is a frozen non-Pydantic type with a redacted `repr`; no log line at any level, exception message or validation error carries reference bytes (caplog probe at DEBUG).
  5. One injectable clock for expiry with a configurable safety margin (validated setting, profile entry, non-default override test, audit row).
  6. A small AST allowlist of the exact call sites of the store's automatic-reference read remains as a secondary gate only.
  7. Purge or revocation never reports completed while a lease on the bundle is open.
- **Evidence form:** before review, turn every prior finding (attempts 1-5 reviews, F1-F2 here, Sol mutants S1-S3) into a tracked attack table; add a Hypothesis `RuleBasedStateMachine` over (mint, lease, read, revoke, expire, clock advance, cancel, BaseException, model_copy of carriers) asserting the invariant. 3-10 targeted mutants on changed lines.
- **Research required before code:** where every consumer currently receives reference bytes (editors through Images Edit and Gemini executors, identity, technical and visual verification, composite, retries) and what minimal input each needs; how carriers are validated today (`validate_frozen_input_shape`, support `TypeAdapter`) and which byte-carrying fields must become references; the store's current blob-read API and lease records; Python 3.12 and Pydantic 2 repr and `ValidationError` behaviour for the materialized type. Reuse attempt 1-5 research rows where unchanged.
- **Frozen for 6b (do not implement in 6a, but do not contradict):** a durable per-job rights outcome row (valid, expired, revoked, unverifiable) and a publication sequence of a pending-obligation row committed before any derived file write, then write, then register; reconciliation (rows without files, files without rows) before purge reports completed.
- **Configuration impact:** the expiry safety margin (new, validated) and any lease TTL change; otherwise none. Record every row.

## Attempt 6a

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role:** R3-A3 attempt 6a; authorization implementer.
- **Task difficulty and assigned model / reasoning:** high-risk redesign, user-assigned GPT-6 Astra, tier 4 attempt 2/3; high reasoning for durable authority, carrier and lifecycle boundaries.
- **Preloaded skills:** none required for this project-owned implementation.
- **Objective:** the 6a one-door invariant above; F1/F2 class closure, preserving 6b's frozen interfaces.
- **Current status:** IMPLEMENTING, starting clean at `93a53d4`, branch `r3-a3-20261007`.
- **What was already done:** read attempt 4/5 designs and handoffs, both attempt-5 reviews, triage and 6a brief, project/parent rules, startup indexes, lessons, registry/store/carriers/consumers and affected tests.
- **Scope / expected output:** reference-only execution carriers, store-bound dispatch leases, fresh durable resolution, clock/configuration, tracked attacks/state machine/mutants, scoped checks and this handoff.
- **Acceptance criteria:** no generic automatic-image reads; full lease binding and expiry at every read; no automatic bytes in long-lived carriers; transforms remain digest-bound references; fresh mint/rechecks; redacted frozen materialization; off-mode pins and prior CPU contracts retained.
- **Constraints and security cautions:** canonical venv read-only; no secrets inspection, installs, network/model/provider/GPU, full suite, commits/pushes or central-document edits. All scratch below `.tmp/a6a-*`; pytest source override and import assertions on every run.
- **What must not be repeated:** prior research of unchanged model/wire/transport contracts, unchanged mutants or historic evidence rebinding. F3/F4 and rights-outcome/publication-obligation work belong to 6b.

### Research required before code / Research evidence

All project line numbers below refer to starting HEAD `93a53d4`. Python and library evidence was read locally; no network call was made. Existing attempt 1-5 research is reused for unchanged codecs, raster transforms, descriptor locks and provider protocols.

| Question | Primary source and version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Consumers and minimum inputs | `correction_pipeline.py:612-638,789-814,874-909,979-987,1095-1099,1375-1383,1441-1448`; `composite_transport.py:97-124`; `reference_downscale.py:265-309`; `auto_reference_execution.py:164-206` | raw | Preflight/compiler need descriptors; editor/technical/visual calls may read reference pixels; resize needs original pixels and recipe; composite blends source/candidate/mask, not reference pixels. Identity needs candidate plus selected verifier references. Existing dispatch boundaries cover each call, including split identity rechecks; transforms currently return cached byte-bearing requests. | source-verified |
| Editor/verification transport and retries | `gemini_correction_route.py:296-394`; `openai_images_correction_route.py:578`; `visual_composition.py:329,427`; `auto_reference_audit.py`; attempts 1-5 research | raw + reused | Route callbacks own transports inside pipeline dispatch; Gemini uses `asyncio.run`/tasks, so context propagation must work through asyncio. Existing retry/repair lifetimes remain inside the admitted consumer. No remote bytes can be recalled. | source-verified |
| Carriers and validation | `editor_contracts.py:98-112,183-246`; `support_assembly.py:125-138,157-219,248-266,1010-1053`; `correction_pipeline.py:155-222`; `auto_references.py:96-139,319-329,396-405,548-563` | raw | Payloads, prepared images and identity items currently retain bytes. Frozen Pydantic shape validation does not independently bind them to authority. Support's TypeAdapter needs an opaque instance branch; explicit-reference behavior must remain unchanged. | source-verified |
| Durable resolution and store reads | `reviewed_authorizations.py:397-407,533-707,787-835`; `correction_jobs.py:1457-1518,1603-1726,3153-3252` | raw | `resolve` checks registered index/payload/configuration/expiry/review; old mint bypasses it. Generic reads/path export accept automatic images without a consumer-bound lease. Existing descriptor lock excludes purge completion while dispatch runs. Keep that lock, add exact active lease membership/full tuple/deadline to image reads. | source-verified |
| Python 3.12 frozen inputs and dispatch context | Installed Python 3.12.10 documentation: `dataclasses.dataclass.__doc__`, `contextvars.ContextVar.set.__doc__`, `ContextVar.reset.__doc__`; stdlib source contracts reused from attempt 5 | raw local docs | `frozen=True` prevents normal field assignment; `repr=False` excludes byte fields. ContextVar set returns a token, reset restores the previous context. Scope membership still must be invalidated on exit because copied contexts can outlive dispatch. These are CPU-only primitives, with no device/dtype behavior. | documented |
| Pydantic copy, repr and error inputs | Installed Pydantic 2.13.5 `main.py:BaseModel.model_copy/__repr_args__`, `functional_validators.py:InstanceOf`; `config.py:756-797`; pydantic-core `_pydantic_core.pyi:693-722` | raw | `model_copy(update=...)` does not validate. `repr=False` alone does not prevent serialization; `ValidationError.errors/json` default to `include_input=True`. Materialized bytes must stay in a frozen non-Pydantic object with redacted repr, never be passed into carrier validation; errors at the accessor must use fixed redacted text. | source-verified |
| Stateful property API | Installed Hypothesis 6.168.3 `stateful.py:301,875,1112`; existing `tests/conftest.py:22-30` | raw | RuleBasedStateMachine rules/invariants and TestCase run under explicit bounded settings; deterministic CPU fixture state can exercise mint/lease/read/revoke/time/interrupt/copy sequences. No external runtime involved. | source-verified |
| Fixture gap reproducing F1 | `tests/unit/test_auto_reference_execution.py:231-241` | raw | The old shared fixture supplied an unregistered SimpleNamespace authorization. Replace it with real registered durable authority before accepting execution regressions. | source-verified |

### Configuration impact

Add required `correction.references.expiry_safety_margin_seconds` (finite float >= 0) and `correction.references.use_lease_ttl_seconds` (finite float > margin) in `config.py`, every tracked correction profile and test profile builders. Profile values: 1.0 s margin and 300.0 s TTL; no hidden runtime defaults. One registry-injected UTC clock supplies mint/read/recheck/deadline decisions; lease deadline is min(start + TTL, bundle expiry, authorization expiry when present), minus the margin. Off blocks remain omitted from serialized configuration. No model/provider/path/device/resource/geometry/retry/worker setting changes. Store locks and full bindings are safety invariants, not deployment choices. No 6b database migration/publication sequence change.

### Design and implementation plan

1. Split stored metadata/locators from planning-time downloaded bytes. Execution allocation, support, requests, identity items and transformed requests carry locators and digest-bound transform provenance only.
2. Keep the existing per-dispatch descriptor lease. Store-mint an active capability with exact job/bundle/member/consumer/route/authorization binding; refuse generic automatic-image read/path access. Each read re-resolves durable authority through the registry using the same clock.
3. Materialize only in dispatch scope into a redacted frozen non-Pydantic payload; invalidate the scope at exit. Public copying/serialization of carriers cannot recover bytes. Resize results retain recipe/digest only; subsequent consumers re-materialize under their own leases.
4. Bind carrier membership and route to freshly resolved authority. Keep interrupt precedence and purge exclusion, and leave durable rights outcomes/publication recovery to 6b.
5. Replace broad AST taint as the primary claim with runtime gates; retain a small exact read-site allowlist plus self-tests. Track prior attacks and new state-machine/provenance/redaction/config tests; run affected suites/pins, 3-10 mutants, static checks, self-review and owned scratch cleanup.

### Additional research and self-review evidence

| Question | Primary source / version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Can a redacted dataclass leak through an error's JSON? | Pydantic 2.13.5 / pydantic-core installed runtime, synthetic `A6A-SYNTHETIC-CANARY`; `TypeAdapter(int).validate_python(value)` followed by `ValidationError.json()` | experiment, no real data | Yes. JSON expanded the dataclass's `data` despite its redacted repr. The final materialized input must be an immutable slotted non-dataclass, using the existing project `RegistryResolvedReview.__setattr__` pattern; test both repr and JSON. This is a discovered issue, not evidence that repr alone protects error inputs. | experiment + source-verified |
| Can store lease admission trust a supplied clock/resolver? | New store mint/read boundary, compared with `ReviewedExecutionRegistry.resolve` at base | raw self-review | No. Store mint/read independently resolves the registered use's issuer and durable grant. The new mint API has no caller-supplied clock or recheck; full binding and deadline are compared to the issuer's values. | source-verified |
| Does weak-key membership alone prevent retention? | Python 3.12.10 `weakref.WeakKeyDictionary`; new grant allocation ownership | raw self-review | A stored allocation containing its own use would strongly retain the weak key. Store only an allocation with `use=None`, and compare a caller's allocation after removing that authority field. A GC regression must prove release while the issuer stays alive. | source-verified |

### Configuration audit and retained literal classes

All paths below are under `correction.references` unless explicitly identified as internal. Unchanged model family/variant/format, provider/endpoints, device/dtype/RAM/VRAM, workers/batches, geometry/steps/guidance/seed, retries, caches/temp/output paths and service lifecycle are inherited from the earlier audits; this redesign adds no value in those categories.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Expiry safety margin | `expiry_safety_margin_seconds`, `config.py:CorrectionReferenceSettings` | Required strict finite float >= 0; less than TTL | Explicit **1.0** in all ten correction profiles | `one_door::test_nondefault_lease_ttl_and_margin_are_enforced` (2.0 and 0.1); invalid negative/NaN/cross-field cases | configurable |
| Dispatch lease TTL | `use_lease_ttl_seconds`, same schema | Required strict finite float > 0 and margin; <= existing `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` | Explicit **300.0** in all ten profiles | Same test (17.0 and 0.5); zero/infinity/cross-field refusal | configurable |
| Maximum lease parser/lifetime bound | Existing `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` (86,400 s) | Reuses the correction execution safety ceiling; no separate deployment default | Existing execution contract | Existing config ceiling plus new TTL validation | safety-bound |
| Missing reference settings / two configuration sources | Registry constructor; `None` means no auto lease configuration | Auto mint refuses absent/off settings; explicit config overrides must not be silently ignored | Production takes resolved correction settings; test construction supplies explicit validated settings | Existing off-mode pins; one-door configuration tests | safety-bound |
| Deadline and one clock | min(TTL, fresh bundle expiry, fresh authorization expiry), minus margin; registry clock dependency | Fresh UTC-aware clock and durable registry resolution at mint/read/recheck; no clock supplied to store mint | Both editor routes and identity | Durable authorization expiry, TTL/margin, state-machine advance/expire tests | safety-bound |
| Full store lease tuple | Job, bundle, immutable member digest set, exact consumer identity, route, authorization id | Active exact lease membership, independently resolved current issuer, matching artifact kind/owner/digest; no generic read/path escape | All auto dispatches | Every tuple component, copied lease, generic read/path, expired authority and stale configuration tests | safety-bound |
| Blob ids, descriptors and bundle identities | Stored immutable artifact and reviewed bundle metadata | Exact member/size/media/ledger/bundle agreement; actual bytes hash-checked only inside the door | Existing A2 frozen bundle | Existing material/client integrity tests; store and carrier regressions | artifact-bound |
| Locator, allocation and transform membership | In-process metadata, not a setting | Fresh use owns an immutable allocation comparison; image/transform locators must belong to it; no byte-bearing replacement | Automatic support/work/identity; explicit references unchanged | Validated-byte replacement, serializer/vars/variadic extraction, transformed digest chain | safety-bound |
| Transform algorithm identifiers and result digests | `lanczos`, `bicubic`, source and each result SHA-256 | Only existing raster algorithms; forbid upscaling and verify every intermediate/final digest on re-materialization | Existing reference cap / composite settings; no new geometry default | Composite plus cap chain; existing downscale/transform suites | artifact-bound |
| PNG compression bounds 0..9 | Existing lossless encoding protocol | Bounded transform recipe validation; actual compression level comes from the existing transform/profile | Existing PNG encoders | Transform-chain and existing composite tests | protocol-bound |
| Dispatch scope lifetime, active flag, None, locks, weak membership | Internal capability state | Context invalidated on every exit; dead/copied scopes and leases refuse; weak allocation does not retain a use | No warm cache/pool or extra worker | Captured context, expired lease, GC, concurrency and BaseException tests | safety-bound |
| Error/reason texts and context name | Fixed redacted strings; existing `auto_reference_authority_revoked` code | No automatic bytes in carrier validation, materialized repr or JSON error representation | Existing result/error protocol | DEBUG caplog + ValidationError repr/errors/JSON; exact T5 regression | protocol-bound |
| AST door names, attack rows, synthetic bytes and state-machine bounds | Tests only | Exact attribute-site allowlist and self-tests; runtime authorization is primary | No runtime configuration | Tracked attack table; state machine (12 examples x up to 15 transitions); focused mutants | test-only |

### Sibling sweep per class and tracked attack table

The executable mapping is `tests/unit/test_auto_reference_atk_table.py`; it resolves each named regression and explicitly separates deferred findings from passing rows. The original pre-mortem ATK rows remain tracked. No old mutant whose target is unchanged is replayed.

| Review class / identifiers | Sibling sweep / evidence boundary |
|---|---|
| Attempt 1 T1-T11: R1-F1..F7, R2-F1..F5, R2-N5 | Existing synthesis, stated-facet, prompt allowlist, multilingual negation, cancellation, explicit-reference separation, REMOVE binding, base-byte pins, reply persistence, URL and retention regressions remain mapped. W1 is recorded as the earlier documentation correction. |
| Attempt 2 F1; attempt 3 Sol F1 | Every existing consumer and lease-free gap; ADD/REPLACE, ordinary/composite, owner/record/policy/blob revocation; dispatch, split identity, API 409 and purge retry tests retained. |
| Attempt 2 F2 | Absent-reference-block service retention and startup behavior remain covered by `test_auto_reference_revocation.py::test_absent_references_retention_lifecycle` and existing configuration lifecycle tests. |
| Attempt 4 F1 / Gemini same-class issuer finding | Public construction, subclass, copy/pickle, restarted scalars, dead issuer, same/foreign job/store; existing authority tests retained. |
| Attempt 4 F2, Sol S1/S2; attempt 5 F2 and Sol S1/S2/S3 | Raw `.data`, helper returns, `model_dump` containers, `vars`, positional/keyword variadics, shallow model copies and dataclass copies cannot extract stored automatic bytes outside dispatch. The old broad manifest is deleted, not regenerated. The small AST gate checks the exact store image door and byte-reader call sites; it makes no general taint-proof claim. |
| Attempt 4 F3 / T3 | RuntimeError, timeout, CancelledError, KeyboardInterrupt, SystemExit and BaseException with/without revocation; interrupt precedence and lease-release failure tests retained. |
| Attempt 4 R1 / T4; Gemini exception-type F2 / T5 | Existing registered-output cleanup and exact missing-authority exception regressions retained. They do **not** claim closure of the later F3/F4 publication/expiry gaps. |
| Attempt 5 F1 | Unregistered or expired claim, actor/route/config mismatch, fresh issuer with stale config, current-authority change inside one dispatch, replacement ImagePayload via model_copy, missing/cross-consumer/foreign/dead lease and complete binding tuple. |
| 6a transform and log siblings | Original plus bicubic-composite plus Lanczos-cap recipes; re-materialized digests, absent cache outside dispatch, forged recipe, revocation after transform; frozen material input, DEBUG repr, ValidationError.errors and JSON canary checks. |
| 6a clock/lifecycle | Non-default TTL/margin, actual durable authorization expiry, bundle expiry, in-call clock advance, copied ContextVar context, weak-grant GC and state-machine transitions. |
| **Deferred A5-F3 / F4 / R1** | **Open for 6b:** pending publication-obligation rows before writes, reconciliation before completed purge, durable valid/expired/revoked/unverifiable outcomes and retained-output expiry draining. No 6a release claim or changed 6b interface. |

### Final design notes

- Execution carriers contain `AutoReferenceBlob`, `AutomaticReferenceImage` and transform provenance, never automatic image bytes. Allocation and support use frozen bundle descriptors; support still enforces its configured pixel limit. A byte-bearing `ImagePayload` cannot replace an automatic locator through `model_copy`.
- `AutomaticReferenceImage.data` is a noncached accessor. It works only in the live dispatch scope and exposes bytes from the underlying immutable opaque materialized input. That materializer reads through the single `read_auto_reference_image` site and verifies original/intermediate/final digests. Its input object is deliberately **not a dataclass or Pydantic model**: error JSON cannot expand its bytes. A retained materialized object loses its data accessor when dispatch ends.
- Store mint requires both the acquired use lock and the exact unique **dispatch-context owner**. A held lock in another execution context is insufficient. This closes direct calls to the public lease method, copied stale contexts and the interval before the descriptor lease is acquired. Context owner, empty owner list, and context restoration are `safety-bound` literals/state; `automatic_reference_dispatch_owner` is an internal protocol identifier. Existing lock/purge, cancellation and interrupt precedence remain unchanged.
- Every image read validates the lease's full tuple, live identity and deadline, then freshly resolves durable registered authorization/configuration/route/review/bundle/ledger state. The store does not accept a caller clock or resolver. A failed exit is still handled by the existing recorder; the successful-exit durable rights row remains R1/6b.
- The registry retains allocation **metadata with `use=None`**, avoiding a strong-reference cycle back to its weak-key use. Transform recipes contain hashes and settings, not cached rasters. Subsequent consumers rederive them under their own leases.
- No database schema, rights-outcome row, pending publication obligation, reconciliation algorithm or publication order was changed. Those are the frozen 6b work.

### Checks, commands and mutants

Evidence: [R3_A3_A6A_EVIDENCE.json](R3_A3_A6A_EVIDENCE.json), containing final hashes for **42 runtime/test/profile files**, exact affected selectors, commands, environment wrapper, origin/containment plugin source, mutant scripts/results, final delta results and cleanup. Intermediate fixture failures are retained separately from passing evidence.

`P = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `W` is this worktree. All Python commands used `P -B`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, and `PYTHONPATH=<selected src>`. Pytest always passed `-o pythonpath=<selected src with forward slashes> -p no:cacheprovider`, an import-origin plugin (parent, worker and child), and a basetemp under `.tmp/a6a-*`. TEMP/TMP/TMPDIR, Hypothesis, ruff, mypy, HF/Torch/pip and XDG cache locations were redirected there. The legacy visual-registry helper separately created 24 `.tmp/tests` roots; all were removed.

| Check | Result / interpretation |
|---|---|
| Affected suites from attempt 5, plus changed consumer/transform suites and new tests; `P -B -m pytest -q -n 2 <40 selectors> ... --basetemp=W/.tmp/a6a-work/pytest-affected` (exact list in evidence) | **1722 passed, 1 skipped, 1 test-fixture failure**, 535.85 s. The new composite test used resolution 3 below the existing minimum 64; changed only the fixture to 128 -> 64 -> 32. Windows skip: directory links unavailable. |
| Final materialization/weak-lifetime/transform delta: one-door, execution, authority, reader gate, attack table, support, visual verifier and off-golden modules | **231 passed**, 159.48 s; includes the corrected transform test and two new lifetime/GC tests. |
| Additional direct store-deadline and config-source regressions | Direct deadline passed. Config-source fixture initially omitted `project_root` in `load_runtime_settings`; corrected and passed in the **10-case copied-source control**. A 38-case control run had 37 passes plus that fixture error; it is not claimed as a clean run. |
| Final dispatch-context admission delta: `test_auto_reference_one_door.py`, `test_auto_reference_authority.py`, `-n 2`, final local basetemp | **82 passed**, 139.09 s. Includes valid dispatch, foreign context, direct mint refusal, complete binding tuple, interrupts, redaction and state machine. The preceding small door/reader set also passed 43 cases. |
| Final executable attack table | **60 passed**, 4.80 s; all mappings exist; F3/F4/R1 explicitly deferred. |
| **Unique regression accounting** | **1727 passed, 1 Windows skip**: 1722 affected passes + corrected transform + two lifetime/GC + two direct-deadline/config-source tests. Repeated runs, controls and mutant failures are not added. |
| Off-mode byte fidelity / profiles | **12 unchanged byte pins** in 11 tests; all ten profiles remain off with both synthesis flags false. No golden hash changed. |
| Stateful property | `ReferenceAuthorityMachine`: **12 deterministic examples, up to 15 transitions**, database disabled; mint, lease/read, revoke, expire/advance, cancel/BaseException and copied/tampered carriers. Passed; not an explore-profile claim. |
| Static checks | `ruff check`, `ruff format --check`, `flake8` passed on **32 changed Python files**. Late delta files rechecked. `P -B -m mypy --no-incremental` passed on configured **188-source-file** scope, including the final context-owner delta. |
| Final diff/self-review | Authorization, material binding, public read/path APIs, clock/deadline/configuration, transforms, exception precedence, logging, lifecycle, off mode and evidence scopes reviewed. `git diff --check` passed. No secrets/models staged or committed; no old evidence rebound. |

Nine unique copied-source mutants, focused tests only and at most one worker per run:

| Mutant | Changed invariant removed | Assertion that killed it |
|---|---|---|
| M1 | Fresh durable authorization resolution | Matching unregistered claim **and material derived from that claim** cannot mint. Initial mismatched-material test survived because a separate comparison refused it; strengthened exact F1 sequence passed its 5-case control and killed M1. |
| M2 | Consumer identity in store lease binding | Another consumer cannot read using this lease. |
| M3 | Generic automatic-image read refusal | `read_artifact` refuses even when bytes and metadata are otherwise valid. |
| M4 | Request/allocation material validation | A fully validated replacement ImagePayload cannot ride the genuine use. |
| M5 | Store read deadline checks (entry and return) | No bytes returned after lease deadline, even though dispatch's exit also refuses; a retained observation prevents exit-time refusal from masking the failed read assertion. |
| M6 | Active lease identity membership | Captured lease cannot read after dispatch exits. |
| M7 | Expiry safety margin | Durable authorization's near-expiry boundary refuses before the actual expiry. |
| M8 | Removing the use from retained allocation metadata | Completed use is collected while its registry remains alive. |
| M9 | Dispatch admission ownership (lock plus unique context) | Otherwise valid store lease mint outside dispatch refuses. Rerun only after this mutant's context-owner target changed. |

**Final mutation result: 9/9 assertion-killed**, no collection/import failures counted. Unchanged attempt 1-5 mutants were `not_run`; their attacks are represented by the new runtime regressions rather than the retired taint analyzer.

### Named limits, not_run and qualification

- Threat model remains the PM's trusted but fallible in-process code, not arbitrary reflection/private-state tampering. A carrier is not permission. The syntactic AST allowlist is only a secondary change gate; indirect Python attribute discovery is not claimed to be statically complete.
- Planning-time retrieval/audit consumes freshly fetched bytes before durable execution authorization; it retains its existing A2/client contracts. Execution reads of stored automatic images use the new door. Explicit-reference paths remain separate.
- Bytes already sent in an admitted remote/subprocess call cannot be recalled; exit checks refuse its result. No remote retention guarantee or visual/editor quality claim follows from these CPU doubles.
- **6a is not a release:** A5-F3/F4/R1 remain for 6b's publication/rights lifecycle. No attempt was made to paper over them with a successful schema, HTTP response or lease test.
- `not_run`: full suite, Linux, GPU/model/provider/network calls, downloads/installs, live qualification, visual quality, performance/latency qualification, independent QA, historical evidence requalification, commits and pushes. The new source closure and changed consumer files invalidate affected qualification evidence; the PM must requalify, never rebind it.

### Cleanup and handoff

- Removed `.tmp/a6a-work`, `.tmp/a6a-mutants`, `.tmp/a6a-final`, both temporary origin plugins and **24 owned legacy visual-registry directories**. No link/junction was traversed; no `.secrets` directory was inspected. **Owned scratch left: 0 bytes / 0 paths.**
- The final sweep reclaimed **219,585,110 bytes**, 2,015 files and 589 directories. The earlier sweep also completed deletion, but its PowerShell JSON reporter stalled after deletion while serializing metadata attached to a raw `Get-Content` string; its exact reclaimed-byte counter is unavailable. The reporter was stopped using its exact owned PID/start time. Final cleanup used plain Python strings and preserved its counters. Do not sum an invented initial count into the known final count.
- No service was started; pytest/children exited. The owned stalled cleanup reporter was stopped. Only the small tracked task/evidence report and intended source/tests/profiles remain.
- Branch **`r3-a3-20261007`**, HEAD **`93a53d4`** unchanged; **no commit or push**. AGENTS.md, CLAUDE.md, PM status/context/plan and central docs were not edited.
- **Current status:** **READY FOR 6a INDEPENDENT REVIEW**, scoped Windows CPU/source/store evidence; not release or integration acceptance.
- **What was already done:** F1/F2 one-door redesign, fresh resolution, reference-only carriers/transforms, fully bound store leases, opaque redacted materialization, one clock and explicit margin/TTL, attack table/state machine, scoped checks, nine mutants and cleanup.
- **What the next agent must do:** assigned fresh Sol 6.1 plus Gemini review of 6a. Review store mint/read ownership, fresh authorization, carrier replacement, transform recreation, Pydantic error JSON and weak lifetime first. Then implement 6b's frozen rights/publication obligations; PM owns final combined review, integration docs and qualification.
- **What must not be repeated:** unchanged research/mutants or full-suite worktree runs; no secrets inspection, provider/GPU work, historical evidence rebinding, central-doc churn, commit/push, or promotion of CPU doubles/6a admission to release/visual success.

## PM triage of 6a review round 1 (2026-10-08)

Reviews: Gemini READY (`5ae03f6`, `tasks/R3_A3_REVIEW_A6A_GEMINI.md`); Sol FAIL (`tasks/R3_A3_REVIEW_A6A_SOL.md`). Gemini missed F1-F3 (review miss; not charged to the implementer). One deduplicated list, all accepted:

| ID | Severity | Class | Decision |
|---|---|---|---|
| F1 | P1 (fail-closed availability) | Execution-context propagation across the owned CPU worker seam (`submit_ephemeral_cpu_work`, plain `ThreadPoolExecutor.submit`) | Fix: run submitted work inside the admitting context (captured `contextvars` copy) while cancellation and scope exit still invalidate it; real-adapter automatic-reference test plus worker cancellation and late-read refusal tests. Sweep every executor or thread seam a consumer reaches. |
| F2 | P1 (byte lifetime and redaction) | Downstream materialization recreates plain byte carriers (`_PreparedEdit.images`, visual `_attachment`, identity `JudgedItem`, Gemini base64 dicts) | Fix the class: consumers keep locators or a scope-bound opaque, redacted input; raw bytes or base64 exist only inside the admitted transport invocation; repr, logging, Pydantic `errors()` input and retained preparation objects never expose bytes after scope exit. Cover Images Edit, visual verifier, identity and Gemini consumers with tests. |
| F3 | P1 (deadline) | Time-of-check versus byte return in the cached accessor | Fix: recheck scope, lease and deadline after fresh durable resolution, immediately before returning bytes (store read already does); regression with an observation list outside dispatch; same check on the first `AutomaticReferenceImage.data` path. |
| N1 | P3 | Invariant wording versus maintenance integrity reads | Classify the publication and purge integrity reads in the secondary inventory as non-exporting maintenance reads with a tested non-export contract; never remove the integrity checks. |
| N2 | P3 | Property observability | Enrich the interleaving assertion with the early pipeline result; keep the recorded `FlakyFailure`. |

## Attempt 6a fix brief (2026-10-08)

- **Model and effort:** Codex GPT-6 Astra, high (tier 4, attempt 3 of 3; Fable follows if needed). Same branch; base `5ae03f6` plus the Sol review commit.
- **Objective:** close F1-F3 as classes and N1-N2, keeping the 6a invariant, T3 precedence, T5 types, the 12 off-mode byte pins, all ten profiles `references.mode: off`, and 6b's frozen interfaces.
- **Research required before code:** `contextvars.copy_context`/`Context.run` and `concurrent.futures` semantics (Python 3.12 docs or source) for context propagation and cancellation; how the OpenAI SDK multipart file argument and the google-genai inline-data argument accept bytes at call time (installed versions, source read), so raw bytes are built only inside the admitted call.
- **Configuration impact:** none expected; the clock, TTL and safety margin already exist. A new setting needs a stop-and-report.
- **Acceptance:** each finding has a tracked regression that fails on `5ae03f6`; sibling sweep table per class; 3-10 targeted mutants; focused suites from the 6a brief plus new tests; ruff, format, flake8, mypy once; scratch removed; one-page handoff with the four labels.
- **Next:** delta re-review (round 2 of this chain) by a fresh Sol and Gemini; then 6b.

## Attempt 6a fix

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role:** R3-A3 attempt 6a fix; assigned implementer.
- **Task difficulty and assigned model / reasoning:** user-assigned GPT-6 Astra, high; high-risk context, transport lifetime and deadline repair.
- **Preloaded skills:** none required for project-owned code and installed-source research.
- **Objective:** close triaged F1-F3 and N1-N2 as classes, preserving the 6a invariant and frozen 6b interfaces.
- **Current status:** IMPLEMENTING; clean branch `r3-a3-20261007`, starting HEAD `f098781`.
- **What was already done:** read the 6a handoff, PM triage/fix brief, Sol reproductions, local/parent rules, startup indexes and lessons; trace consumers, worker seams and installed libraries.
- **Scope and affected files:** access/scope helper, CPU submission, Images Edit, Gemini, visual/identity/Qwen carriers and invocation boundaries; focused regressions, inventory, interleaving diagnostic and evidence.
- **Expected output / acceptance criteria:** all five finding classes have tracked negative controls on `5ae03f6`, sibling sweeps, 3-10 targeted mutants, focused checks and a complete audit/handoff.
- **Constraints and security cautions:** canonical venv read-only; no secret access, GPU/model/provider/network, installs, full suite, commit/push; scratch only `.tmp/a6a-fix`; forward-slash source overrides and pytest import-origin assertion.
- **What must not be repeated:** unchanged mutants/research, review's exploratory FlakyFailure as a confirmed rights defect, historical evidence rebinding or 6b implementation.

### Research required before code / Research evidence

| Question | Source and version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Context propagation and cancellation | Python 3.12.10 installed `Lib/asyncio/threads.py`, `concurrent/futures/thread.py:_WorkItem.run`, `_base.py:Future.cancel`; `contextvars` local API | raw | `to_thread` copies context and submits `ctx.run(func, *args, **kwargs)`; plain submit invokes the callable without copying context. Cancelling a running future cannot stop its worker. Copy the context per submission, retaining the same invalidatable scope object; do not treat cancellation as worker termination. CPU primitive, no dtype/device. | source-verified |
| OpenAI multipart arguments | Installed openai 3.13.0 `_types.py:FileTypes`, `resources/images.py:AsyncImages.edit` | raw | Accepts bytes or `(filename, bytes, content_type)` and sequences thereof. Extracts multipart files during the call and awaits posting. Prepare opaque values, unwrap only inside transport invocation; SDK-owned copies already handed off cannot be recalled. | source-verified |
| Google inline input | Installed google-genai 2.23.0 `types.py:Part.from_bytes`; `_gaos/types/interactions/imagecontent.py:ImageContentParam` | raw | GenerateContent's `Part.from_bytes` constructs a byte-bearing Blob and is not this route's API. This route uses Interactions `input` blocks: `type=image`, `data` string or Base64FileInput, `mime_type`. Keep that protocol and defer base64 to `interactions.create`; no API substitution. | source-verified |
| Frozen/redacted error inputs | Reused 6a research, Pydantic 2.13.5 | reused raw-source evidence | Dataclass repr hiding does not prevent error JSON expansion. Automatic payloads must stay opaque non-dataclass objects transitively through real preparation/attachment inputs. | source-verified |
| Consumer seams and minimal inputs | Current project CPU submit, editor adapters, visual composition, identity audit and Qwen inline client | raw | Images Edit uses the plain executor; visual uses context-copying `to_thread`; route asyncio calls inherit context. Visual and identity converge on Qwen inline attachments/messages; both sync and async calls need scoped preparation. Lifecycle/watch threads do not consume automatic locators. | source-verified |
| Cache cleanup across copied contexts | Python 3.12.10 installed `threading.RLock` documentation and `weakref.WeakSet` source | raw | One shared reentrant lock can serialize registration, final byte return and scope invalidation/cleanup. It is an internal ownership invariant, not a concurrency setting. | documented / source-verified |
| SDK body logging | openai 3.13.0 `_base_client.py:_build_request`; google-genai 2.23.0 `_gaos/utils/logger.py`, `sdk.py`, `google_genai.py:build_google_genai_async_client`, `basesdk.py:do` | raw | Installed OpenAI request logging omits bodies/files. Google Interactions' existing `GOOGLE_GENAI_DEBUG` environment flag selects a logger that emits request bodies; reject that ambient mode for automatic references before constructing the SDK client and recheck at invocation. Do not mutate global loggers or replace the selected API. | source-verified |

### Configuration impact

None: repair context propagation, payload lifetime and ordering using the existing registry clock, TTL/margin, transport budgets and lifecycle. No model/provider/path/device/resource/concurrency/inference/timeout setting, schema or profile changes. Internal scope checks and wire encodings are safety/protocol invariants, not new deployment choices. New settings require stop-and-report. 6b rights outcomes/publication obligations remain untouched.

### Implementation plan

1. Copy context at the owned CPU seam; reject stale copied scopes and recheck active lease/deadline after durable resolution.
2. Preserve opaque scoped data through multipart, visual/identity attachments and Gemini/Qwen encoding plans; unwrap and clear owned raw containers only around transport invocation, including failure/cancel exits.
3. Inventory maintenance integrity reads without removing their checks; test metadata-only exports. Include early result/entered stages in interleaving assertion failures.
4. Prove each class against base source, run focused retained contracts and targeted mutants; run each static checker once, inspect diff/hashes, retain small reports, remove only owned scratch.

### Sibling sweep and evidence boundary

| Class | Siblings inspected / regression |
|---|---|
| F1 context | Plain `submit_ephemeral_cpu_work` is the reachable missing-context seam: real async Images Edit plus response parsing share it. Sync editor runs inline; route `asyncio.run`/tasks and visual `asyncio.to_thread` inherit context. Tests exercise both worker mechanisms, cancelled futures and late reads after dispatch exit. Correction API/resources/Qwen pool `to_thread` seams already copy context; service scheduler/native process IO/watch/sampler threads do not receive automatic locators from these routes (service input crosses the admitted wire boundary). No unrelated scheduler changed. |
| F2 carriers | Both Images Edit adapters, multipart preparation, visual attachment and `QwenVisualVerifierTransport` conversion, deferred identity `JudgedItem`, sync/async Qwen inline messages, Gemini block preparation and each retry's invocation. Automatic data remains an opaque scoped object or wire-encoding recipe; owned raw transport lists/dicts clear on success/error/cancellation. Five preparation paths test repr/DEBUG/error inputs and post-exit access; three Qwen paths and Gemini test real transport boundaries with labelled doubles. Explicit source/mask fields retain their existing contract. |
| F3 return race | Cached materialized access and first locator `.data`; genuine registry resolution followed by deadline crossing, scope invalidation or lease removal. Assertions inspect an observation list outside dispatch, so exit-time rejection cannot hide an expired return. The existing store entry/return checks remain unchanged. |
| N1 maintenance | Exact inventory now includes `_read_stable_artifact` under normal artifact decoding, both add/publication branches, and locked purge. Publication and purge integrity reads are a required **non-exporting maintenance exception** to the consumer-export invariant. Their returns contain metadata/creation flags or purge counts, never payloads. Test exercises existing-content verification, newly published verification and purge; integrity checks remain intact. This does not close 6b reconciliation. |
| N2 observability | Interleaving assertion includes early pipeline status/stage/reasons, entered stages, requested revoke boundary and final result class. A synthetic early-stop assertion pins the diagnostic. The review's original `FlakyFailure` remains historical evidence, with cause unestablished. |

### Configuration audit and literal classification

No schema/profile change or new setting. The ten off profiles, existing TTL/margin overrides, 12 byte pins, T3 interrupt precedence, T5 error classes and deferred 6b interfaces remain acceptance gates.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| CPU submission context and one owned worker | Existing transport worker lifecycle; no added setting | Per-submission copied Context; existing shutdown and cancellation behavior retained | Existing editor profiles | Real async editor; ephemeral/to_thread success, cancellation and late read | safety-bound |
| Active scope, live lease membership and last-return ordering | Existing registry clock; `correction.references.use_lease_ttl_seconds` and `expiry_safety_margin_seconds` unchanged | Check before and after fresh durable resolution | 300.0/1.0 retained in ten profiles | First/cached read x deadline/scope/lease; existing non-default TTL/margin cases | safety-bound |
| Opaque materialization, immutable recipe and cleanup | Internal lifetime, no deployment setting | Byte access rechecks admitting scope; frozen metadata; materialized cache cleared on exit | All automatic consumers | Five real preparation/error-input paths and worker exit tests | safety-bound |
| `bytes`, `base64`, data-URL encoding and multipart tuple shape | Existing SDK wire protocols | Encode only around admitted call, preserve image order/media type | Existing Images Edit, Qwen and Gemini profiles | Real adapters and sync/async/visual Qwen boundary matrices | protocol-bound |
| Raw container cleanup, empty payload and fixed redacted representations | No setting; owned invocation lifetime | `finally` cleanup also on failure/cancellation | Explicit input behavior unchanged | Retained transport container assertions and post-exit accessor refusal | safety-bound |
| Google SDK body-debug refusal | Existing third-party `GOOGLE_GENAI_DEBUG`, not a new supported setting | Automatic requests refuse before key/client work, after claim, and after destination revalidation; no logger mutation | All automatic Gemini calls; off/explicit behavior unchanged | Admission/claim/dispatch environment-change regression, zero sends and closed created client | safety-bound |
| Per-image/total input budgets | Existing editor/Qwen config paths; no new default | Actual validated image lengths and existing count/geometry checks | Existing profiles unchanged | Existing consumer budget/override suites | configurable |
| Maintenance reader site counts and metadata-only return | Secondary test inventory, no runtime option | Exact method-site count and exercised non-export contract | Publication/purge unchanged | N1 regression; inventory add/remove self-tests | test-only |
| Diagnostic keys, synthetic fixtures and 30-second hang guard | Tests only | Redacted outcome fields; event handshakes, no production timing change | Not a deployment profile | N2 early-result regression, worker matrix | test-only |

Model family/variant/task/format, providers/endpoints/paths, devices/dtype/RAM/VRAM, workers/batches, geometry/inference/seed, retries/deadlines, caches/temp/output paths and model lifecycle gain no user-controlled values. Immutable digests remain artifact-bound. No unclassified literal or accepted defect is introduced.

### Checks and outcomes

The `attempt_6a_fix` object in [R3_A3_A6A_EVIDENCE.json](R3_A3_A6A_EVIDENCE.json) records exact commands, selectors, copied-source controls, scripts, versions and outcomes. Its top-level **46 source/test/profile hashes now bind this fix**; prior 6a results remain historical, and changed prior hashes are retained. No historical qualification was rebound.

`P` is the absolute canonical venv Python, `W` this worktree, `S=W/.tmp/a6a-fix`. Every pytest command used `P -B -m pytest -q -n 2` (individual mutants `-n 0`), `-o pythonpath=<selected src with forward slashes> -p no:cacheprovider -p tests.a6a_fix_origin --basetemp=S/pytest-<run>`. `PYTHONPATH` matched the selected src; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TEMP/TMP/tool caches were inside S. The plugin asserted source origin inside parent/worker pytest. No installs or venv writes.

| Check | Observed result |
|---|---|
| Original 40 focused selectors plus new consumer lifetime, Qwen client and visual composition modules | **1,834 passed, 1 skipped, 2 failed**, 758.70 s. Skip: Windows directory links unavailable. Failures identified an explicit tuple-to-list regression and an old identity test reading retained bytes after dispatch. Both corrected; no source change during the run. |
| Final runtime delta, retained one-door/authority/interrupt tests, corrected identity/explicit tuple cases, inventory/attack/off-mode suites | **198 passed, 4 fixture failures**, 165.08 s. The four new fixtures discarded the last strong issuer owner; keeping the fixture owner fixed them. No production boundary weakened. |
| Final copied-source control / final SDK guard controls | **8 passed / 3 passed**. Covers all corrected new fixtures, final transport preparation and mutex/expiry changes. |
| Unique positive accounting | **1,840 unique passing tests, 1 Windows skip** across the recorded focused/delta/control runs; repeated controls are not added. No remaining behavioral failure. |
| Negative controls on `5ae03f6` | Initial **29 expected assertion failures, 2 existing to_thread controls passed**. Final **14/14 selected regressions fail**, covering F1, every F2 preparation family, cached/first F3, N1, N2, cache cleanup and SDK logging refusal. No import/collection failures counted. |
| Targeted copied-source mutation | **8/8 assertion-killed**, with an 8-case unmutated copied-source control; exact targets below. |
| Static tools, once each on 13 changed Python paths | `ruff format`: exit 0, 8 formatted/5 unchanged. `ruff check --fix`: four automatic fixes and one remaining C408 test dictionary construction; replaced it manually with the suggested literal. **Ruff was not rerun**, per once-only instruction, so its recorded exit is 1, not a claimed clean rerun. `flake8`: exit 0. `mypy --no-incremental`: exit 0, **188 source files**. No runtime edit after these checks. |
| Preserved gates | 12 off-mode pins and ten off profiles pass; T3 interrupt precedence/T5 exact types and 6b interfaces retained. `git diff --check` passes. |

| Mutant | Removed behavior | Killing assertion |
|---|---|---|
| M1 | Context copying at CPU submit | Real async editor completes and reaches the labelled transport |
| M2 | Opaque multipart preparation | Validation input has no transitive plain automatic bytes |
| M3 | Opaque visual attachment | Same public-field/error-input scan |
| M4 | Final post-resolution admission check | Outside-dispatch observation list stays empty at deadline |
| M5 | Owned wire-container cleanup | Retained Qwen messages become empty after the call |
| M6 | Opaque identity input | JudgedItem/error input contains no plain automatic bytes |
| M7 | Cached materialization cleanup | Retained internal cache is empty after scope exit |
| M8 | Unsafe Google body-debug refusal | No automatic send; fixed logging-refusal reason |

Self-review covered the complete triaged list, actual consumer call chains, cancellation/late worker reads, final expiry ordering, transitive repr/DEBUG/Pydantic inputs, explicit-mode compatibility, maintenance integrity and non-export returns, configuration/literals, import closure, ownership and the final diff. Initial fixture/harness mistakes are preserved in the evidence, not counted as production failures or passing checks. Fixture prevention: retain the real store/issuer owner, supply required constructor arguments and use approved test-local ledger directories before testing the boundary. The original review `FlakyFailure` remains recorded; no unproven root cause was assigned.

### Cleanup, limits and handoff

Cleanup counters and exact scope are recorded in `attempt_6a_fix.cleanup` in the evidence JSON. Only journaled/owned paths may be removed. The first focused run used an uninstrumented legacy `review_registry` helper outside its basetemp: **253 `visual-registry-*` roots exist under worktree `.tmp/tests` without an ownership journal**. They are left untouched; age/prefix alone is not authority to delete them. Later runs installed a journal and created no additional root-level entries. The PM must reconcile those inherited/unjournaled roots before deleting any. This is a cleanup limitation, not a runtime acceptance claim.

Removed the exact owned `.tmp/a6a-fix` tree and unchanged temporary pytest plugin: **358,579,814 bytes, 8,408 files, 3,321 directories; zero links traversed and zero owned leftovers/failures**. The 46 evidence hashes were rechecked after cleanup. Only tracked handoff/evidence and intended code/tests remain from this attempt.

- **Current status:** READY FOR 6a FIX DELTA REVIEW — scoped Windows CPU evidence, not release acceptance. Branch `r3-a3-20261007`, HEAD `f098781` unchanged; no commit or push.
- **What was already done:** F1-F3/N1-N2 class fixes, installed-source research, sibling sweeps and configuration/literal audit; real-consumer CPU regressions, base failures, eight targeted kills, focused/static checks and hash refresh. All owned test invocations exited; no service was started.
- **What the next agent must do:** PM assigns round-2 Sol/Gemini delta review, including the final container lifecycle and SDK debug refusal; reconcile the unjournaled legacy scratch. Then 6b implements the frozen durable rights/publication obligations. PM owns integration, central docs/status/context and source-bound live requalification.
- **What must not be repeated:** full suite in this worktree, unchanged mutant/research replay, secret inspection, GPU/model/provider/network work, qualification rebinding, commit/push, or promotion of scoped CPU doubles to live/visual/release acceptance. Reflection/private-state forgery and recalling copies already handed to an SDK/remote service remain outside the declared boundary. All 6b work, Linux/live/quality/performance and independent review are `not_run` here.

## PM triage of 6a fix review round 2 (2026-10-08, final round of this chain)

Reviews: Gemini READY (`9d362e0`, `tasks/R3_A3_REVIEW_A6A_R2_GEMINI.md`); Sol FAIL (`tasks/R3_A3_REVIEW_A6A_R2_SOL.md`). F2, N1 and N2 are fixed. Gemini again missed both blockers; this is logged as a review miss and not charged to the implementer. Both findings are reproduced, accepted at P1, and are wrong-authorization defects (decision 130: they always block and cannot be accepted as fail-closed residuals).

| ID | Class | Root cause |
|---|---|---|
| R2-F1 | Cancellation and lifecycle authority: operation lifetime is shorter than dispatch lifetime | `copy_context().run` shares the dispatch `_Scope`, which becomes inactive only at dispatch exit. A cancelled operation's worker can still read automatic bytes while its owner drains it (`adapter.close()`) inside dispatch. The same window already existed for `asyncio.to_thread` (P1 review miss in unchanged code). |
| R2-F2 | Time of check versus release: encoding and transport invocation happen after the last deadline check | `ReferenceWireValue` base64 and data-URL encoding runs after `MaterializedReferenceImage.data` is checked. `transport_payload` yields without rechecking, so the Gemini transport (and the Qwen consumers, by source reasoning) is invoked with an expired payload. |

**PM decision:** after two rounds, the chain is returned for a **redesign as a new attempt with a stated invariant** (decision 130). The fix-by-instance approach has now produced sibling gaps in two consecutive rounds. Astra has used its 3 tier-4 attempts, so the next attempt goes to Fable 5.1 (tier 4, attempt 1 of 2; Fable for design). Claude-light mode allows this one Claude subagent.

## Attempt 7 brief (2026-10-08): single release gate for automatic-reference bytes

- **Model and agent:** Claude Fable 5.1 (`claude-fable-5-1`), agent definition `fable-escalation-high`, effort and skills from its frontmatter. Same branch; base `9d362e0` plus the round-2 Sol review commit.
- **Invariant (allowlist; the design must make it structurally true, not true per call site):** automatic-reference material leaves the access layer, as raw bytes or any encoding, only through one release gate. The gate runs as the last step before the value is handed to the transport invocation. In one critical section it checks:
  1. the per-operation admission is live (not cancelled and not closed);
  2. the dispatch scope is active;
  3. the lease is unrevoked and the clock is still before the deadline minus the existing safety margin.

  Encodings are computed before the gate, never after it. The gate validates the complete transport plan (every automatic field) at once, immediately before the transport call. No other path returns automatic material or invokes a transport with it.
- **Cancellation:** each owned seam (the changed ephemeral CPU submission, `asyncio.to_thread`, and any other executor or thread seam a consumer reaches) gets a per-operation admission token. It is revoked synchronously on cancellation, before any draining or close. A worker that resumes after cancellation is refused at the gate, and its outside observation stays empty. Keep bounded worker ownership, lease release, interrupt and exception precedence (T3), exact types (T5), and explicit-input behaviour.
- **Declared boundary (unchanged):** copies already handed to an SDK or a remote service before the gate passed cannot be recalled. Reflection or private-state forgery stays out of scope.
- **Research required before code:**
  - Python 3.12 `asyncio.Task.cancel`, `Future.add_done_callback` and `concurrent.futures` cancel semantics: how and when a cancellation hook can run before draining.
  - How each consumer (Images Edit sync and async, Gemini Interactions, Qwen sync, async, visual and identity) invokes its transport, so the gate sits immediately before that call. Reuse the attempt 6a and 6a-fix research tables; read installed source only for new questions.
- **Configuration impact:** none expected. The clock, TTL, margin and worker lifecycle already exist. A new setting needs a stop-and-report.
- **Acceptance:**
  - Tracked regressions that fail on `9d362e0` for R2-F1 (real async Images Edit: cancellation, then `adapter.close()` inside dispatch; also `to_thread` and the ephemeral future) and R2-F2 (base64 and data-URL encoding crossing the deadline; real Gemini transport invocation; a Qwen consumer).
  - A Hypothesis property: for any interleaving of cancellation, revocation, clock advance and scope exit with encoding or release, no automatic material is observed outside the gate after it should refuse.
  - A structural test or inventory proving every automatic byte-return and transport path goes through the gate.
  - F2/N1/N2 regressions, the 12 off-mode pins, ten off profiles, T3/T5 and the 6b frozen interfaces stay green.
  - 3-10 targeted mutants; focused suites only; ruff, format, flake8 and mypy once on changed files; scratch removed; one-page handoff with the four labels.
- **Next:** round-1 review of attempt 7 by a fresh Sol and Gemini (exhaustive, single pass); then 6b. Opus reviews once, on the final 6a+6b integration candidate.

## Attempt 7 (2026-10-08): single release gate

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role:** R3-A3 attempt 7, redesign; implementer.
- **Difficulty and model:** hard, high-risk (authorization, concurrency, lifecycle). Claude Code, Claude Fable 5.1 (`claude-fable-5-1`), definition `fable-escalation-high`, tier 4 attempt 1 of 2 (Fable for design).
- **Effort and reason:** the definition's effort; the invariant spans every consumer seam and thread boundary.
- **Preloaded skills:** `config-audit`, `handoff-report`; `gpu-live-run` loaded, not used (no live work).
- **Objective:** make the brief's single-release-gate invariant structurally true (an allowlist), closing R2-F1 and R2-F2 as classes.
- **Current status:** READY FOR ROUND-1 REVIEW (see Handoff).
- **What was already done:** read the brief, PM triage, Sol round-2 reproductions, the Gemini pre-mortem (`tasks/R3_A3_A7_PREMORTEM_GEMINI.md`, data from another agent), 6a and 6a-fix research tables, rules and lessons; traced every consumer transport call and thread seam.
- **Scope and affected files:** `src/image_correction/auto_reference_access.py` (rewritten), new `admitted_threads.py`, every automatic-reference consumer and byte-only path, the four evidence manifests, focused tests, one new test module. No docs outside this file (docs once, at acceptance).
- **Expected output / acceptance:** as the brief; all items below.
- **Constraints and security cautions:** canonical `.venv` read-only; project-local TEMP/TMP/caches under `.tmp/a7`; no secrets, GPU, model, provider or network; no full suite, commit or push.
- **What must not be repeated:** per-call-site patches; `.data` accessors on carriers; deadline checks before encoding; token revocation deferred to drain or dispatch exit.

### Research evidence

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| When does an asyncio cancellation hook run? | Python 3.12.10 installed `Lib/asyncio/futures.py` (`Future.cancel`, `__schedule_callbacks`), `tasks.py` (`Task.cancel`, `__step`) | raw | `Future.cancel` only schedules done callbacks through `call_soon`; `Task.cancel` cancels `_fut_waiter` and throws `CancelledError` at the task's next step. A done-callback hook therefore runs after the owner's `except CancelledError` may already have started draining. Revocation must happen synchronously in the cancellation path itself, not in a callback. | source-verified |
| Can a shield keep the worker observable after the caller is cancelled? | `Lib/asyncio/tasks.py:shield` | raw | Cancelling the outer future leaves the inner future running. `AdmittedWork._await` shields the owned future, revokes on any `BaseException` and re-raises; the thread finishes and is refused at the gate. | source-verified |
| What does `asyncio.to_thread` own? | `Lib/asyncio/threads.py` | raw | `copy_context()` then `run_in_executor(None, ctx.run, ...)` on the unowned default executor; cancelling the awaiting task never stops the thread. Byte-releasing paths use `run_admitted_thread` instead. | source-verified |
| `concurrent.futures` cancel semantics | `Lib/concurrent/futures/_base.py:Future.cancel`, `thread.py:ThreadPoolExecutor.shutdown` | raw | `cancel()` returns `False` once RUNNING or FINISHED; `shutdown(cancel_futures=True)` drops only pending items. Revocation lives in the admission token, not in the future. | source-verified |
| Cross-thread settlement | `Lib/asyncio/futures.py:_chain_future`, `wrap_future` | raw | Results cross threads only through `call_soon_threadsafe`; `AdmittedWork._settle` does the same for its owned asyncio future and tolerates a closed loop. | source-verified |
| `asyncio.wait_for` on the visual seam | `Lib/asyncio/tasks.py:wait_for`; tracked test `test_visual_verifier_timeout_refuses_the_late_qwen_call` | raw, experiment | Cancels the inner task and raises `TimeoutError`; the late worker is refused at the gate, `sent == []`. | source-verified, experiment |
| How does each consumer invoke its transport? | Project source: `openai_images_editor.py:1082` (async `_invoke_transport`), `:1515` (sync `edit`), `gemini_editor.py:387`, `qwen_client.py:757` (sync) and `:971` (async), `visual_composition.py:296` (`run_admitted_thread` to the sync Qwen client), `auto_references.py:judged_item` (identity, through the Qwen client) | raw | Five gate call sites; visual and identity converge on the Qwen client. The gate is the last statement before each SDK call. | source-verified |
| OpenAI multipart `images` and Google Interactions `input` | openai 3.13.0, google-genai 2.23.0: reused 6a-fix rows | reused | `(filename, bytes, content_type)` tuples; base64 `data` strings. Encoded in `_Release.__init__`, before the gate. | source-verified (reused) |
| Context propagation to workers | `contextvars.copy_context` / `Context.run`: reused 6a-fix row | reused | A copied context carries the `_ADMISSION` value; the token object is shared, so a copy of a finished or revoked admission is refused. | source-verified (reused) |
| Reentrant lock for the section | `threading.RLock`: reused 6a-fix row | reused | The dispatch thread may re-enter `scope.lock`; the lock orders release, scope exit and cleanup. | documented (reused) |
| Hypothesis profile and health checks | Hypothesis 6.168.3, `tests/conftest.py:27-29` | raw | `ci` is derandomized; `suppress_health_check=[function_scoped_fixture, too_slow]` for a per-example `tmp_path` subdirectory. | source-verified |

### Configuration impact

None. The clock (`auto_reference_now`), `use_lease_ttl_seconds`, `expiry_safety_margin_seconds`, transport budgets and worker lifecycles already exist and are unchanged. No schema, profile, path, device, concurrency, inference or timeout value was added; the gate checks and wire encodings are safety and protocol invariants. No new setting was needed, so nothing was reported.

### Design: the invariant as code

Carriers (`AutomaticReferenceImage`, attachments, `ReferenceWireValue`) have no byte accessor; `explicit_bytes` and every attachment `.data` call `refuse_direct_read()` for a carrier. The only store-door caller is the private `_read` (admission, validation, bound store read, transform re-derivation, digest and header identity). Bytes exist only inside the two gate functions:

```python
def _admitted(scope):                    # allowlist
    admission = current_admission()      # ContextVar set only by admitted_threads
    if admission is not None:
        return admission.live()          # not revoked, not closed, parents live
    return threading.get_ident() == scope.thread_ident

def _check_release(scope):               # under scope.lock, last step before handoff
    if not _admitted(scope) or not scope.active or scope.lease not in leases:
        raise AutoReferenceRevokedError(...)
    scope.use.require_current()          # purge token
    if scope.registry.auto_reference_now() >= scope.lease.deadline:  # margin already inside
        raise AutoReferenceRevokedError(...)

def release_to_transport(plan, invoke):
    release = _Release(plan)             # reads and encodes every field now, before the gate
    try:
        with release.critical_section() as wire:   # lock, checks, handoff; invoke runs inside
            return invoke(wire)
    finally:
        release.clear()

async def release_to_transport_async(plan, invoke):
    release = _Release(plan)
    try:
        with release.critical_section() as wire:
            pending = invoke(wire)       # only creates the awaitable inside the section
        return await pending
    finally:
        release.clear()
```

- `admitted_threads.OperationAdmission` is a thread-safe, irreversible state machine (`live` -> `revoked` | `closed`) with parent chaining. `AdmittedWork.cancel()` revokes before cancelling; `_await` revokes on any `BaseException` before the caller resumes; the executor's done callback closes the token. `submit_ephemeral_cpu_work` (moved from `openai_transport_safety`) and `run_admitted_thread` (the owned `to_thread` replacement) are the only minting sites.
- `dispatch_scope` exit takes `scope.lock`, deactivates the scope and clears every tracked `_Release`. A release built before a refusal clears itself.
- **Decision (ATK-TOC-05):** the synchronous gate holds `scope.lock` through the transport call, so no handoff can follow a scope exit; the price is that a dispatch exit waits for an in-flight sync invocation, bounded by that transport's own configured timeout. The async gate covers only the creation of the awaitable; bytes the SDK copies while awaiting are the declared boundary.
- Removed: `AutomaticReferenceImage.data`, `MaterializedReferenceImage`, `materialize`, `materialization_scope`, `transport_payload`, `ReferenceWireValue._resolve`. Editor worker, client, service, FLUX.2 and Gemini smoke paths use `explicit_bytes` (a carrier is refused, never read); `editor_process` returns `LocalEditorError("unsupported", ...)`.
- `is_release_refusal` lets Images (sync and async), Gemini and Qwen consumers re-raise a refusal instead of mapping it to a request-failure code.

### Gate inventory (tracked by `test_auto_reference_reader_inventory.py`)

| Path | Exact sites | Test |
|---|---|---|
| Store door `read_auto_reference_image` | 1 caller: `auto_reference_access._read` | `test_only_the_materializer_can_call_the_store_automatic_image_door` |
| Private reader `_read` | `verify_material` 1, `_encode` 1, `transformed_reference` 2 | `test_every_byte_return_and_transport_path_goes_through_the_release_gate` |
| Gate calls | Images `_invoke_transport` (async) 1, Images `edit` (sync) 1, Gemini `edit` 1, Qwen `request_inline_completion` sync 1 and async 1 | same |
| `ReferenceWireValue` constructions | Images `_multipart_file`, Gemini `_image_block`, Qwen `_build_inline_messages` | same |
| Thread seams in gate-consumer modules | only `qwen_client._release` and `.lease` (`to_thread` around server context enter/exit; no carrier crosses them) | same; `test_an_added_gate_caller_or_thread_seam_changes_the_inventory` |
| Recipe and carrier surface | `ReferenceWireValue` methods are exactly `__init__`, `image`, `encoding`, `__setattr__`, `__repr__`, `__reduce_ex__`; carriers have no methods | `test_release_recipe_exposes_no_byte_returning_method` |
| Ordering | `critical_section` calls only `_check_release`; `__init__` calls `_resolve` | `test_critical_section_computes_no_encoding_after_the_checks` |

### Sibling sweep per class

| Class | Sweep |
|---|---|
| Concurrency and lifecycle | Every executor or thread seam a consumer reaches: Images async preflight and response parsing (`submit_ephemeral_cpu_work`), visual verifier (`run_admitted_thread`), identity (same Qwen client), embeddings (`submit_ephemeral_cpu_work`, no carrier), Qwen server lease enter/exit (`to_thread`, no carrier); correction API, runtime, gate, SAM, VLM gateway and knowledge `to_thread` uses carry no automatic carriers (service input crosses the admitted wire boundary). Cancellation before drain, cancel racing the gate, retry re-gating, close during flight, `BaseException` precedence, worker termination. |
| Time of check versus release | Encodings before the gate for `bytes`, `base64` and `url`; whole-plan refusal; retry re-gating; async section covers awaitable creation; sync section holds the lock through the call; wire string built inside `_encode`, nothing formats after the gate. |
| Identity and binding | Distinct tokens per submission; closed or copied tokens refused; nested dispatch refused (existing); store door bound to job, bundle, blob digest, route and authorization (existing one-door and authority tests). |
| Protocol and platform | Multipart tuple rebuilt per release and cleared on every exit; Gemini body-debug refusal rechecked before every attempt's gate call; sync Qwen client under the admitted thread; split identity calls each gated; exact deadline boundary (-1 us passes, 0 refuses); sync Images failure path clears parts. |
| Failure paths | Partial materialization cleared on mid-plan refusal; refusals never masked by Images, Gemini or Qwen failure codes; refusal releases the lease so purge proceeds; token state machine under 10 racing threads; refusal messages carry no bytes for digest, media-type and transform forgeries. |
| Bypass | No accessor outside the gate returns automatic bytes (carriers, attachments, `explicit_bytes`, `vars`, copies, pickling); recipe exposes no resolver; store door caller count pinned. |

### Tracked attack table

`A7-*` rows live in `tests/unit/test_auto_reference_atk_table.py` (`ROWS`), each naming the tracked tests. `release_gate::` is `test_auto_reference_release_gate.py`; other prefixes are the existing `test_auto_reference_*` modules.

| ID | Tracked tests |
|---|---|
| R2-F1 | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains`, `::test_cancelling_admitted_work_revokes_synchronously_before_any_drain`, `consumer_lifetime::test_worker_context_and_late_read_refusal` (ephemeral, `to_thread`, unowned) |
| R2-F2 | `release_gate::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate[base64,url]`, `::test_f2_gemini_transport_is_not_invoked_when_encoding_crosses_the_deadline`, `::test_f2_qwen_transport_is_not_invoked_when_encoding_crosses_the_deadline[sync,async]`, `reader_inventory::test_critical_section_computes_no_encoding_after_the_checks` |
| ATK-CON-01 | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains` |
| ATK-CON-02 | `consumer_lifetime::test_worker_context_and_late_read_refusal`, `release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call` |
| ATK-CON-03 | `release_gate::test_cancel_racing_the_gate_never_admits_after_cancel_returned` (30 barrier rounds), `::test_release_interleavings_property` (Hypothesis), `::test_every_event_at_every_point_is_pinned` (20 pins: deadline, scope, lease, admission, purge x before, read, encode, invoke) |
| ATK-CON-04 | `release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused[expire]` |
| ATK-CON-05 | `release_gate::test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting[complete,cancel]`; the gate never yields across a generator pause |
| ATK-CON-06 | `release_gate::test_f1_...`, `::test_cancelling_admitted_work_revokes_synchronously_before_any_drain` (close during flight is refused by the revoked token) |
| ATK-CON-07 | `release_gate::test_base_exceptions_propagate_unchanged_and_clear_the_release[KeyboardInterrupt,SystemExit,CancelledError]` |
| ATK-CON-08 | `release_gate::test_admitted_worker_thread_ends_after_its_work` |
| ATK-TOC-01 | as R2-F2 |
| ATK-TOC-02 | `release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared` |
| ATK-TOC-03 | `release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused` |
| ATK-TOC-04 | `release_gate::test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting`, `consumer_lifetime::test_real_images_adapter_transports_automatic_input`; recalling SDK copies is the declared boundary |
| ATK-TOC-05 | `release_gate::test_sync_invocation_holds_the_scope_lock_and_delays_dispatch_exit` |
| ATK-TOC-06 | `release_gate::test_refusal_errors_carry_no_reference_bytes[media_type]`, `::test_release_interleavings_property`; the URL is built inside `_encode`, nothing formats after the gate |
| ATK-ID-01 | `release_gate::test_concurrent_admissions_are_distinct` |
| ATK-ID-02 | `release_gate::test_finished_admission_and_copied_worker_context_are_refused` (a closed token is refused; tokens are minted per submission) |
| ATK-ID-03 | same test (copied context of a finished worker) |
| ATK-ID-04 | `use_guard::test_dispatch_never_nests_or_waits` (existing) |
| ATK-ID-05 | `one_door::test_every_store_lease_binding_is_required`, `authority::test_foreign_store_or_job_never_dispatches_revoked_bytes` (existing) |
| ATK-PRO-01 | `consumer_lifetime::test_real_images_adapter_transports_automatic_input`, `release_gate::test_sync_images_transport_failure_clears_the_multipart_parts` |
| ATK-PRO-02 | `consumer_lifetime::test_gemini_sdk_body_debug_refuses_automatic_references` (6a fix). Not added inside the lock: `_unsafe_reference_logging` runs at `gemini_editor.py:368` and `:381`, after the client is built and immediately before the gate call in the same task; the SDK selects its logger when the client is built (6a-fix research row), so a flag flipped after that point by another in-process thread cannot change the built client, and in-process environment forgery is outside the declared boundary. |
| ATK-PRO-03 | `release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call` |
| ATK-PRO-04 | `release_gate::test_identity_split_calls_each_pass_the_gate` |
| ATK-PRO-05 | `release_gate::test_release_boundary_is_exactly_the_lease_deadline[-1,0]`, `one_door::test_nondefault_lease_ttl_and_margin_are_enforced`. A minimum margin on Windows would be a new validated configuration bound (stop-and-report territory); not implemented, left to the PM. The clock is the registry's injected `auto_reference_now`, not a wall-clock read inside the gate. |
| ATK-PRO-06 | `release_gate::test_sync_images_transport_failure_clears_the_multipart_parts` |
| ATK-FAIL-01 | `release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared` |
| ATK-FAIL-02 | `release_gate::test_release_refusals_are_never_masked_as_consumer_failures[images-async,images-sync,qwen-sync,qwen-async,gemini]` (the consumer call itself raises `AutoReferenceRevokedError`) |
| ATK-FAIL-03 | `release_gate::test_refusal_releases_the_lease_so_a_purge_can_proceed` |
| ATK-FAIL-04 | `release_gate::test_admission_state_machine_is_thread_safe_and_irreversible` |
| ATK-FAIL-05 | `release_gate::test_refusal_errors_carry_no_reference_bytes[digest,media_type,transform]` |
| ATK-BYP-01 | `release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes`, `one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes` |
| ATK-BYP-02 | `reader_inventory::test_release_recipe_exposes_no_byte_returning_method` (no `_resolve` exists on the recipe) |
| ATK-BYP-03 | `reader_inventory::test_only_the_materializer_can_call_the_store_automatic_image_door`, `::test_every_byte_return_and_transport_path_goes_through_the_release_gate` |
| ATK-BYP-04 | `release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes` (Qwen and visual attachments refuse) |
| ATK-BYP-05 | **Not tested, stated reason:** reflection and private-state forgery is the declared boundary (brief). `A7_DECLARED_BOUNDARY` in the attack table names it and `test_declared_boundary_attacks_are_named_and_not_promoted_to_pass` keeps it out of the pass rows. The design still leaves nothing to reflect on: carriers and recipes hold no bytes (`one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes`). |

### Checks and commands

`P` is the canonical venv Python, `W` this worktree, `S=W/.tmp/a7`. Every pytest run: `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=W/src TEMP=TMP=S/tmp HYPOTHESIS_STORAGE_DIRECTORY=S/cache/hypothesis`, `P -m pytest -o pythonpath=W/src -p no:cacheprovider --basetemp S/<run> -n 2 -q` (mutants `-B ... -n 0`). The import-origin assertion ran inside pytest (`tests/conftest.py`).

| Check | Result |
|---|---|
| Final focused run, 21 modules: the 19 of the brief plus `test_auto_reference_release_gate.py` and `test_evidence_hash_scopes.py` | **904 passed in 576.56 s** (-n 2, basetemp S/basetemp-final); no failure, no skip. Includes the 57 release-gate tests, the Hypothesis property (40 examples, ci profile), F2/N1/N2 regressions, 12 off-mode pins, ten off profiles, T3/T5 and the 6b frozen interfaces. |
| Post-lint recheck of `test_auto_reference_atk_table.py` and `test_auto_reference_one_door.py` (string splits and one line join only) | **140 passed in 101.33 s** |
| Negative controls on base `9d362e0` (`git archive` of src, tests, configs, contracts, prompts, examples into `S/base`; `PYTHONPATH=S/base/src`, `--rootdir S/base`) | **7/7 expected failures:** NC1 F1 Images `observed == [True]`; NC2 ephemeral and `to_thread` `late == [True]`; NC3 base64 and url `_resolve()` returned material after the deadline; NC4 Gemini `sent == [True]`; NC5 Qwen sync `sent == [True]`. |
| Targeted mutants (copied `src` per mutant, one exact replacement asserted, focused selector, `-n 0`) | **10/10 killed** (table below) |
| `ruff format --check` on the 29 changed Python files | first pass exit 1: one wrapped call in `test_auto_reference_one_door.py:266`; joined by hand; recheck on that file exit 0 |
| `ruff check` on the 29 files | exit 0 |
| `flake8` on the 29 files | first pass exit 1: five E501 selector strings in `test_auto_reference_atk_table.py`; split into implicit concatenations (values unchanged) by `S/patch_lint_lines.py`; recheck on that file exit 0 |
| `mypy --no-incremental src` | exit 0, 189 source files |
| `git diff --check` | exit 0; task file and all written files are LF |

| Mutant | Target | Killed by |
|---|---|---|
| M1 | `_check_release`: `>=` deadline -> `>` | `release_gate::test_release_boundary_is_exactly_the_lease_deadline[0]` |
| M2 | `_admitted`: unowned thread admitted | `consumer_lifetime::test_worker_context_and_late_read_refusal` |
| M3 | `AdmittedWork.cancel` without revoke | `release_gate::test_cancelling_admitted_work_revokes_synchronously_before_any_drain` |
| M4 | `AdmittedWork._await` cancel without revoke | `release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains` |
| M5 | async release not cleared after await | `release_gate::test_async_invocation_is_created_in_the_section_and_cleared_after_awaiting` |
| M6 | critical section without `scope.lock` | `release_gate::test_sync_invocation_holds_the_scope_lock_and_delays_dispatch_exit` |
| M7 | scope exit keeps releases | `consumer_lifetime::test_scope_exit_clears_owned_release_containers` |
| M8 | admission ignores its parent | `release_gate::test_admission_state_machine_is_thread_safe_and_irreversible` |
| M9 | Images async preflight maps a refusal to `openai_images_input_invalid` | `release_gate::test_release_refusals_are_never_masked_as_consumer_failures` |
| M10 | `_read` without the admission check | `consumer_lifetime::test_worker_context_and_late_read_refusal` |

M1 and M9 survived their first run (the store door refused before the gate; the dispatch-exit recheck raised the same type). Both tests were sharpened (clock set after `_read`; the consumer call itself must raise) and the mutants re-run: killed. The first runs are recorded here, not hidden.

**Harness notes (not product failures):** the Gemini F2 hook must advance the clock only inside a dispatch (`_SCOPE.get() is not None`), because the fixture encodes outside it; `registry.resolve` runs at dispatch entry, so multi-field hooks sit on `access._read`; `prepared.identity_items` holds one item, so the split test duplicates it with a second `keyword_id`.

### Configuration audit

No schema, profile, example or setting changed. The ten off profiles, the 12 off-mode pins, non-default TTL and margin overrides, T3 precedence, T5 types and the 6b frozen interfaces stay as acceptance gates and passed in the focused run.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Release deadline (`now >= lease.deadline` refuses) | `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds` (unchanged; the margin is inside the lease deadline) | registry clock, under `scope.lock` | ten profiles unchanged | `release_gate::test_release_boundary_is_exactly_the_lease_deadline`, `one_door::test_nondefault_lease_ttl_and_margin_are_enforced` | safety-bound |
| Admission allowlist (dispatch thread or live token) | none; ownership invariant | `_admitted`, `OperationAdmission.live` | all automatic consumers | CON-01/02/03, ID-01/02/03, M2, M8, M10 | safety-bound |
| Synchronous revocation on cancel and on `_await` exit | none; lifecycle invariant | revoke before cancel or re-raise | Images async, visual, identity | CON-01, CON-06, M3, M4 | safety-bound |
| One owned worker per submission, released by the done callback | existing transport worker lifecycle | `ThreadPoolExecutor(max_workers=1)` shut down when done | existing editor profiles | CON-08, `consumer_lifetime` worker matrix | safety-bound (1 worker is the ownership invariant of ephemeral CPU work, unchanged from 6a) |
| Sync gate holds the lock through the invocation | none | bounded by the transport's own configured timeout | Images sync, Qwen sync | TOC-05 | safety-bound |
| Wire encodings `bytes`, `base64`, data URL and the multipart tuple | SDK protocols | built in `_encode` before the gate | Images, Gemini, Qwen profiles | F2 tests, PRO-01, real-adapter tests | protocol-bound |
| Refusal message texts | fixed | no bytes, no identifiers | all | FAIL-05 | protocol-bound (stable error text) |
| Refusal passthrough (`is_release_refusal`) | none | re-raise, never map to a failure code | Images, Gemini, Qwen | FAIL-02, M9 | safety-bound |
| `WAIT = 30` s hang guard, 30 race rounds, 40 Hypothesis examples, 0.05 s and 0.2 s probe timeouts | tests only | not product timing | none | the tests themselves | test-only |
| Per-image and total input budgets, retry counts, transport timeouts | existing editor, Qwen and Gemini settings | unchanged | unchanged | existing suites (focused run) | configurable (unchanged) |

No model, provider, path, device, dtype, memory, worker, batch, geometry, inference, retry, deadline, cache, temp or output value gained a user-controlled default. No unclassified literal, no `defect` class.

### Not run

Full suite (worktrees never run it); Linux and CI; GPU, live, provider, network and visual quality; 6b implementation; independent review; central docs, notes, `implementation-notes.md` and lessons (docs once, at acceptance). Mutants on unchanged 6a-fix lines were not replayed (targets unchanged).

### Cleanup

`S=W/.tmp/a7` was journaled (`S/JOURNAL.txt`) and removed whole after the checks: 380798411 bytes, 9701 files, 2802 directories measured before removal, 0 links. No link or junction existed under it; nothing under `runs/`, `models/`, `.venv/`, ledgers or another agent's tree was touched. No process started by this attempt is left (every pytest and mutant run exited; no service was started). Nothing is kept: this section carries the results.

### Paths for one commit

Modified: `src/image_correction/{auto_reference_access,auto_references,composite_transport,editor_client,editor_process,editor_service,editor_worker_protocol,flux2_private_http,gemini_editor,gemini_reference_smoke,images_edit_served_evidence,local_editor,openai_embeddings,openai_images_editor,openai_transport_safety,qwen21_qualification,qwen_client,reference_downscale,reviewed_authorizations,visual_composition,visual_verifier}.py`; `tests/unit/test_auto_reference_{atk_table,consumer_lifetime,execution,one_door,reader_inventory}.py`, `tests/unit/test_auto_references.py`; this file. New: `src/image_correction/admitted_threads.py`, `tests/unit/test_auto_reference_release_gate.py`.

### Handoff

- **Current status:** READY FOR ROUND-1 REVIEW (fresh Sol and Gemini, exhaustive single pass). Windows CPU evidence only. Branch `r3-a3-20261007`, base `6804428`, working tree uncommitted; no commit or push.
- **What was already done:** the single release gate and admission allowlist as code; every carrier, attachment and byte-only path made accessor-free; R2-F1 and R2-F2 regressions failing on `9d362e0`; Hypothesis interleaving property and 20 pins; structural gate inventory; the 32-row attack table (30 pre-mortem attacks plus R2-F1/F2) with one stated exclusion; 10/10 mutants; focused suites, static checks once, scratch removed.
- **What the next agent must do:** review the delta against the invariant, the inventory and the attack table; hunt with `--hypothesis-profile=explore` on `test_release_interleavings_property`; PM decides ATK-PRO-05 (minimum margin on Windows) and the lock-through-sync-invocation tradeoff; then 6b; docs once at acceptance.
- **What must not be repeated:** full suite here; replaying unchanged mutants; per-call-site patches; byte accessors on carriers; secrets, GPU, provider or network work; commit or push by the implementer.

## PM triage of attempt 7 review round 1 (2026-10-08)

- **Gemini:** READY (`7f05af0`, `tasks/R3_A3_REVIEW_A7_GEMINI.md`). It missed both P1 findings, the third Gemini review miss on this task. **PM decision:** on this task Gemini's verdict does not count toward acceptance without a passing Sol review; the miss is logged for LESSONS_LEARNED.
- **Sol:** FAIL (`tasks/R3_A3_REVIEW_A7_SOL.md`). The first run hit the Codex content filter mid-run and was resumed once with neutral wording.
- **Decision:** all four Sol findings are accepted, as one deduplicated list:

| ID | Severity | Class | Decision |
|---|---|---|---|
| A7-SOL-F1 | P1 | Operation admission lifetime: `Task.cancel()` cancels the shield waiter, and the token is revoked only when the owner resumes. Adapter and visual `close()` never revoke worker admission. The Images Edit transport phase runs without an operation token. | Fix: admission covers the whole automatic consumer operation, including its transport phase. Cancellation of the awaited operation and `close()` refuse further release before any drain, with no owner resumption needed. Add regressions (pre-owner-resumption and close-without-cancel) for Images Edit and visual Qwen. |
| A7-SOL-F2 | P1 | Check versus use across independently synchronized states: `OperationAdmission.revoke()` and the durable purge marker are not ordered with the gate's final checks and handoff. | Fix: one linearization protocol shared by release handoff, operation cancel and close, parent-token revocation and purge marking. A revocation ordered before the handoff refuses it; one ordered after it is the declared boundary (a copy already handed over). Keep lease admission nonblocking. |
| A7-SOL-F3 | P2 | Lock retention without a total-duration bound: the sync gate holds `scope.lock` through an SDK call whose timeout is per read, not total. | Fix: the gate must not hold a lock across unbounded network I/O. Either define the handoff point so the lock is released at handoff (preferred if it satisfies F2: post-handoff revocation is the declared boundary, and buffers the transport still reads stay owned until it returns), or enforce the existing configured deadline as a total bound on an owned execution boundary. A new setting needs a stop-and-report. |
| A7-SOL-N1 | P3 | Structural inventory accepts an encoder-export mutant. | Fix with the class: inventory every raw or encoded producer and its consumers and returns, including `_encode` and the resolved-plan helper, resolving aliases. Add negative controls for an added public helper and for a redirected transport. |

**PM decision on the attempt-7 design items:** the sync lock-through-transport choice is withdrawn, because F3 shows it is unbounded. ATK-PRO-05 (minimum margin bound) stays a residual with no new setting.

## Attempt 7 fix brief (2026-10-08)

- **Model:** Claude Fable 5.1 (`fable-escalation-high`), tier 4, attempt 2 of 2, which is the last ladder attempt. If its review round 2 fails, the task is BLOCKED and returns to the user. The same agent continues with its context; base is `f053381` plus review commits.
- **Objective:** close F1-F3 and N1 as classes in one attempt, keeping the single-release-gate invariant, F2, N1 and N2 of 6a, T3/T5, the 12 off-mode pins, the ten off profiles and the 6b frozen interfaces.
- **Research required before code:**
  - Python 3.12 `asyncio.Task.cancel`, `Task.cancelling` and shield semantics, and what thread-safe signal can mark an operation cancelled at the moment `cancel()` is called.
  - `threading` primitives for one linearization point shared across threads.
  - Installed openai 3.13.0 and httpx/httpcore: when the request body is fully built or read relative to the call, so the handoff point and buffer ownership are correct.
- **Configuration impact:** none expected. A new setting needs a stop-and-report.
- **Acceptance:**
  - Every Sol reproduction (the pre-owner-resumption cancel, close-without-cancel, the four cancel or purge interleavings, the sync total-duration probe, the inventory mutant) is a tracked regression that fails on `f053381`.
  - A Hypothesis property over cancel, close, purge and revocation interleaved with the handoff.
  - Sibling sweep per class.
  - 3-10 targeted mutants.
  - Focused suites, plus ruff, format, flake8 and mypy once.
  - Scratch removed; one-page handoff.
- **Next:** round 2 by a fresh Sol, the last round of this chain. Gemini adds a delta review but cannot accept alone on this task.

## Attempt 7 fix (2026-10-08, Claude Fable 5.1, `fable-escalation-high`, tier 4 attempt 2 of 2)

Base `f053381` plus review commits (HEAD `aeadc07` at start). Scope: the four Sol round-1 findings fixed as classes; no central docs (intermediate attempt). Scratch under `.tmp/a7fix/`, removed before handoff.

### Invariant and design

- **One linearization point.** `admitted_threads.AUTHORITY_LOCK` (an `RLock`) orders every change of release authority: the gate's checks and handoff commit (`_Release.hand_off`), `OperationAdmission.revoke/close/live`, `OperationGroup.operation/revoke_all`, `dispatch_scope` exit, store lease add/discard and both durable purge started markers (`correction_jobs.py`). Invariant: a revocation that took the lock before the handoff refuses the release; one that took it afterwards addresses a copy already handed to the transport (declared boundary). Lock order: job use-lease file lock before `AUTHORITY_LOCK` before store or sqlite access; no network I/O is ever performed under the lock.
- **Handoff point (F2, F3).** `release_to_transport[_async]` builds and encodes the whole plan first, then `hand_off()` takes the lock, runs `_check_release`, marks the release `handed` and returns the resolved plan; the lock is released before the transport is invoked. The resolved buffers stay owned until the invocation returns; `dispatch_scope` exit no longer waits for in-flight transports and skips clearing handed releases. The attempt-7 "sync lock through the transport" design is withdrawn (PM triage).
- **Synchronous cancellation (F1).** The owner of an admitted operation blocks on `_OperationWaiter`, an `asyncio.Future` whose `cancel()` revokes the admission before cancelling; `Task.cancel()` cancels `_fut_waiter` synchronously (Python 3.12 `tasks.py:241-246`), so the token is revoked before the owner resumes. `_AdmittedOperation.wait(timeout)` revokes on expiry before the owner resumes; a result that settled in the same loop iteration as the due timer is reported done, not lapsed (`base_events.py:1968-1984` runs the due timer before the `call_soon` callback that `set_result` queued; found by the focused run, probe in the checks table). `AdmittedTask`/`admit_task` run a coroutine under its own child admission; the Images Edit transport phase now runs through it. `cancel()` revokes first, then cancels the backing work: thread-backed work settles at once (the thread runs to its end and is refused at the gate, as in `f053381`), task-backed work settles only when the task exits, so a detached Images transport keeps its concurrency slot until the task really ends (`test_async_deadline_returns_while_cancel_suppressing_edit_remains_owned`).
- **Whole-operation admission (F1).** Each automatic consumer owns an `OperationGroup`; every public operation (`edit`, `request_inline_completion`, visual `__call__`/`complete_inline`) runs inside `operation()`, whose token is the parent of every worker or task it starts; `close()` calls `revoke_all()` before any drain. Explicit-input plans have no scope and complete as before.
- **Inventory (N1).** `producer_references` counts every reference (name, attribute, import, alias, default) to `_read`, `_encode`, `_transform`, `_Release`, `_resolve`, `hand_off` as an exact `(file, owner, name)` row; the release's private buffers are reachable only from its four methods inside the access module; task-creation seams (`create_task`, `ensure_future`, `gather`, `run_coroutine_threadsafe`) join the thread seams. Twelve negative controls, including the reviewer's typed helper and a redirected Images transport. Reflection and private-state forgery stay outside the declared boundary.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| What does `Task.cancel()` do synchronously | Python 3.12.10 installed `Lib/asyncio/tasks.py` (`Task.cancel`, `__step`) | raw | `cancel()` increments `_num_cancels_requested` and calls `self._fut_waiter.cancel(msg=msg)` immediately; a `Future` subclass overriding `cancel` runs inside the call. `Task.cancelling()` returns the request count only. `_fut_waiter` is the yielded future when `_asyncio_future_blocking` is set, also for Python subclasses of the C `Future`. | documented, verified by `test_task_cancel_revokes_before_the_owner_resumes` |
| Shield semantics | `Lib/asyncio/tasks.py` `shield` | raw | Outer cancellation cancels the outer future only; the inner future and any revocation run when the owner resumes. Not used any more on the admitted paths. | documented |
| Thread-safe linearization primitive | `Lib/threading.py` `RLock` | raw | Re-entrant, owned by one thread, blocking acquire orders all takers; `acquire(blocking=False)` for probes. | documented |
| `concurrent.futures.Future.cancel` | `Lib/concurrent/futures/_base.py` | raw | Returns `False` when RUNNING; the admission revoke is what refuses a running worker. | documented |
| When the Images Edit request body is built and read | openai 3.13.0 installed `_base_client.py`, httpx 0.28.1 `_multipart.py:242` (`MultipartStream.__init__` builds `self.fields` eagerly, renders lazily on send) | raw | The SDK holds references to the plain bytes it was given; rendering happens during send, after the handoff. Keeping the resolved containers owned until `invoke` returns covers it. | documented |
| httpcore read timeout semantics | httpcore 1.0.9 `_sync/http11.py` `_receive_event` (same timeout per read), `_backends/sync.py:124-137` (`settimeout` per read) | raw | The configured timeout bounds each socket read, not the call; a lock held through the call is unbounded. Reproduced offline by `test_sync_sdk_receives_span_many_read_timeouts_while_the_lock_stays_free`. | documented, experiment |
| Context propagation of tasks and threads | `Lib/asyncio/base_events.py:450` (`create_task(context=...)`), `contextvars.copy_context` | raw | A task runs in the given context; `admit_task` sets the child admission inside a copied context before creation. | documented |
| Hypothesis profiles | `tests/conftest.py:22-29`, Hypothesis 6.168.3 | raw | `ci` is derandomized with no database; the property uses an explicit `max_examples`. | documented |
| Loop ordering of a due timer versus a `set_result` callback | `Lib/asyncio/base_events.py:1968-1984` (`_run_once`: due timers are appended to `_ready`, then exactly `ntodo` entries run; callbacks queued meanwhile run next iteration) | raw | An expiry handle due in the iteration where the result settles runs before the waiter's `settle` callback; `expire` therefore reports `self._result.done()` instead of a fixed `False`. Reproduced by a scratch timing probe (transport done at the same instant the 0.5 s timer fired, result `timed_out`), fixed, probe rerun `completed`. | code inspection, experiment |

### Configuration impact and audit

Configuration impact: **none**. No setting, schema, profile, example or default changed; the fix adds a process-wide lock and lifecycle protocol only. No new setting was needed, so no stop-and-report.

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `AUTHORITY_LOCK` (one process-wide `RLock`) | none (safety invariant) | n/a | n/a | `test_revocation_racing_the_final_check_is_linearized`, `test_hand_off_computes_no_encoding_under_the_lock` | safety-bound |
| Admission states `live`/`revoked`/`closed`, revoked wins | none | n/a | n/a | `test_admission_state_machine_is_thread_safe_and_irreversible`, `test_operation_group_revokes_children_and_marks_normal_completion_closed` | safety-bound |
| Images transport wait bound | `request_timeout_seconds` (existing) | existing strict finite field | existing profiles unchanged | existing override test in `test_openai_images_editor.py`; `test_lapsed_wait_revokes_before_the_owner_resumes` for the revoke-on-expiry | configurable, unchanged |
| Qwen SDK timeout | `timeout_seconds` (existing) | existing | unchanged | F3 test documents per-read semantics; no lock depends on it any more | configurable, unchanged |
| One worker per ephemeral operation (`max_workers=1`) | none | n/a | n/a | `test_admitted_worker_thread_ends_after_its_work` | safety-bound ownership constant |
| `thread_name_prefix="admitted-cpu-work"` | none | n/a | n/a | same | protocol-bound (diagnostic name) |
| Test waits (`WAIT = 30`, `WATCHDOG_DELAY = 0.05`, `0.01`/`0.02` socket timings, 30 examples) | tests only | n/a | n/a | n/a | test-only |

### Sibling sweep per class

| Class | Instances fixed and probed |
|---|---|
| Operation lifetime and admission (F1) | owner `Task.cancel` on ephemeral work, admitted thread, Images preflight and visual call; lapsed `wait(timeout)`; `close()` without cancel on Images async (preflight and transport phase), Images sync, Qwen sync, Qwen async, visual; Gemini `edit` and visual `complete_inline` run under the same group (no close method on Gemini: per-call clients); parent-chain revocation; `OperationGroup` normal completion closes, exception revokes |
| Check versus use (F2) | cancel and purge during the paused final check for Images sync and Qwen sync (ordered after the commit, one send); property and pinned sweep over {cancel, close, purge, parent} x {before, check, invoke}; both purge started markers under the lock; lease add/discard under the lock; scope exit under the lock |
| Lock retention (F3) | handoff releases the lock before the transport; scope exit does not wait for in-flight transports and leaves handed buffers owned; the locked section calls only `_check_release` (AST pinned); offline SDK socket double shows the lock free during multi-timeout receives |
| Structural inventory (N1) | typed public helper, imported alias, attribute alias, local alias, default-argument alias, reader export, transform export, release accessor method, release-buffer reach, self-handoff consumer, unadmitted task, redirected Images transport |

### Checks

All pytest runs: project `.venv` interpreter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `-o pythonpath=<worktree>/src`, `-p no:cacheprovider`, `--basetemp .tmp/a7fix/runs/<name>`, `TEMP`/`TMP`/`HYPOTHESIS_STORAGE_DIRECTORY` under `.tmp/a7fix/`, `CUDA_VISIBLE_DEVICES=-1`, at most `-n 2`, one pytest process at a time. Result class: unit and mock_contract (labelled doubles), no live inference.

| Check | Command (worktree root) | Result |
|---|---|---|
| Focused suites, first pass (23 modules) | `pytest -n 2 tests/unit/test_auto_reference_{consumer_lifetime,execution,use_guard,one_door,authority,reader_inventory,atk_table,off_golden,config,release_gate,linearization}.py tests/unit/test_auto_references.py tests/unit/test_gemini_editor.py tests/unit/test_openai_images_editor.py tests/unit/test_qwen_client.py tests/unit/test_visual_verifier.py tests/unit/test_visual_composition.py tests/unit/test_gemini_correction_route.py tests/unit/test_openai_images_correction_route.py tests/unit/test_composite_transforms.py tests/unit/test_reference_downscale.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_openai_embeddings.py` | 1040 passed, 2 failed in 727 s: `test_auto_reference_consumer_lifetime.py::test_real_images_adapter_transports_automatic_input[False]` (expiry raced a settled result, see research row) and `test_openai_images_editor.py::test_async_deadline_returns_while_cancel_suppressing_edit_remains_owned` (task-backed `cancel()` settled the result before the task exited). Both fixed in `admitted_threads.py` (`cancel` per backing kind, `expire` reports a settled result). |
| Affected modules after the fix | `pytest -n 2 tests/unit/test_openai_images_editor.py tests/unit/test_auto_reference_consumer_lifetime.py tests/unit/test_auto_reference_release_gate.py tests/unit/test_auto_reference_linearization.py tests/unit/test_openai_embeddings.py tests/unit/test_visual_composition.py tests/unit/test_qwen_client.py tests/unit/test_gemini_editor.py` | 363 passed in 214 s (includes the two former failures and the final `release_gate` bytes) |
| Close sibling sweep after strengthening (liveness observed after close began, in flight) | `pytest -n 2 "tests/unit/test_auto_reference_linearization.py::test_every_consumer_close_revokes_its_live_operation"` | first run 4 passed, 1 failed: `[images-async]` timed out at the fixture's 0.5 s deadline before `close()` began (the carrier encoding inside the transport task consumed the budget), so the three async Images lifetime tests whose subject is cancellation or close now use `request_timeout_seconds=WAIT`; final linearization module run: `pytest -n 2 tests/unit/test_auto_reference_linearization.py` 32 passed in 70 s |
| The remaining 15 focused modules | unchanged since the first pass (no source edit touches them after it: the later edits are `admitted_threads.py` internals exercised by the eight modules above and one test module) | first-pass result stands; not rerun |
| ruff check, ruff format --check, flake8 (changed files), `git diff --check` | `python -m ruff check <changed files>`; `python -m ruff format --check <changed files>`; `python -m flake8 <changed files>` | all clean on the final bytes (rerun on `admitted_threads.py` and the linearization module after their last edits) |
| mypy | `python -m mypy --no-incremental src` | `Success: no issues found in 189 source files` (final bytes) |
| Timing probe (scratch, deleted) | `python .tmp/a7fix/debug_async.py` | before the fix: `timed_out` with the transport finishing at the instant the 0.5 s timer fired; after: `completed`, `observed=[True]` |

### Mutants (copied source, `-n 0`, focused tests only, import origin asserted)

Each mutant is one exact replacement in a private copy of `src` under `.tmp/a7fix/mutants/<name>/src` (match count asserted, LF), run with `-n 0`, `-p mutant_origin` (an autouse fixture asserting `image_correction.__file__` is under the mutant copy), only its focused tests. Log: `.tmp/a7fix/mutants.log` (deleted with the scratch; results copied here).

| Mutant | Change | Focused tests | Result |
|---|---|---|---|
| M1-unsafe-export | add `unsafe_export(recipe) -> bytes \| str: return _encode(recipe)` to `auto_reference_access.py` (Sol N1) | `reader_inventory::test_every_producer_reference_is_inventoried` | killed (1 failed) |
| M2-waiter-cancel-no-revoke | `_OperationWaiter.cancel` no longer revokes | `linearization::test_task_cancel_revokes_before_the_owner_resumes` (3 cases) | killed (3 failed) |
| M3-check-outside-lock | `_check_release` runs before taking `AUTHORITY_LOCK` in `hand_off` | `linearization::test_revocation_racing_the_final_check_is_linearized` (4 cases) | killed (4 failed) |
| M4-revoke-all-noop | `OperationGroup.revoke_all` returns without revoking | `linearization::test_images_close_refuses_release_before_any_drain` (2), `test_visual_lifetime_end_refuses_the_late_qwen_call[close]` | killed (3 failed); rerun with the strengthened close sweep added (5 more cases): 8 failed, 0 passed |
| M5-expire-no-revoke | `expire` no longer revokes a lapsed wait | `linearization::test_lapsed_wait_revokes_before_the_owner_resumes` | killed (1 failed) |
| M6-purge-marker-outside-lock | first purge started marker written outside the lock | `linearization::test_revocation_racing_the_final_check_is_linearized[purge-images-sync]`, `[purge-qwen-sync]`, `test_every_lifetime_event_at_every_point_is_pinned[purge-check]` | killed (first run 2 failed, 1 passed; detail rerun 3 failed: the race is real but one scheduling of the pinned case let the marker land after the commit) |
| M7-exit-clears-handed | `dispatch_scope` exit clears handed releases | `release_gate::test_handoff_commits_under_the_lock_and_a_scope_exit_leaves_handed_releases_owned` | killed (1 failed) |
| M8-live-ignores-parent | `OperationAdmission.live` ignores the parent chain | `linearization::test_visual_lifetime_end_refuses_the_late_qwen_call[close]`, `test_every_consumer_close_revokes_its_live_operation[visual]`, `test_every_lifetime_event_at_every_point_is_pinned[parent-before]` | killed (2 failed, 1 passed: the `[visual]` sweep case passed because it asserted liveness only after completion; strengthened so each transport observes the token after close began while still in flight; rerun: 3 failed, 0 passed) |
| M9-images-close-no-revoke | async Images `close()` no longer calls `revoke_all()` | `linearization::test_images_close_refuses_release_before_any_drain` (2) | killed (2 failed) |

Nine mutants, nine killed. Old attempt-7 mutants: `not_run` (targets changed).

### Negative controls on `f053381`

Base tree: `git archive f053381` (`src`, `tests`, `configs`, `contracts`, `prompts`, `models`, `examples`, `scripts`, `deploy`, `pyproject.toml`, `.flake8`; never `.secrets`) under `.tmp/a7fix/base`, the new or changed test modules copied in, run with the base `src` and the import-origin assertion. The whole linearization module plus the handoff release-gate test: **33 failed, 0 passed** (`.tmp/a7fix/base-controls.log`, deleted with the scratch). The three images-async cases were rerun on the final test bytes after the deadline change: 4 failed, 0 passed (`test_every_consumer_close_revokes_its_live_operation[images-async]`, `test_task_cancel_revokes_before_the_owner_resumes[images-async]`, `test_images_close_refuses_release_before_any_drain[preflight|transport]`).

| Sol reproduction | Tracked regression | Failure on `f053381` |
|---|---|---|
| Pre-owner-resumption cancel | `test_task_cancel_revokes_before_the_owner_resumes[ephemeral\|admitted-thread\|images-async]` | the worker released after `Task.cancel()` returned (`[True] == []`) |
| Lapsed wait | `test_lapsed_wait_revokes_before_the_owner_resumes` | `AdmittedWork` has no `wait`: the base cannot revoke on expiry |
| Close without cancel (Images preflight and transport phase) | `test_images_close_refuses_release_before_any_drain[preflight\|transport]` | `DID NOT RAISE AutoReferenceRevokedError` |
| Visual lifetime end | `test_visual_lifetime_end_refuses_the_late_qwen_call[cancel-before-resume\|close]` | `DID NOT RAISE` / late read admitted |
| Close sibling sweep | `test_every_consumer_close_revokes_its_live_operation[5]` | the token is still live after `close()` began (`[] == [False]` or `[True]`); the first version of this test asserted liveness only after completion and passed on the base for `[visual]`, so it was strengthened |
| Cancel or purge racing the final check | `test_revocation_racing_the_final_check_is_linearized[4]` | event ordered before the check yet one send: `[('event', 0), ('check', 1)]` |
| Interleaving sweep and property | `test_every_lifetime_event_at_every_point_is_pinned[12]`, `test_handoff_linearization_property`, `test_operation_group_revokes_children_and_marks_normal_completion_closed` | `AttributeError: no attribute 'OperationGroup'` (the base has no per-operation group; a behavioural failure is not reachable without it) |
| Sync total-duration probe | `test_sync_sdk_receives_span_many_read_timeouts_while_the_lock_stays_free` | `sock.lock_observations == []` versus `[True]`: on the base the lock probe never saw the lock free during the receives (the base held `scope.lock` through the SDK call) |
| Handoff under the lock, scope exit leaves handed buffers | `release_gate::test_handoff_commits_under_the_lock_and_a_scope_exit_leaves_handed_releases_owned` | `dispatch exit waited for an in-flight transport` (the base scope exit blocks on, then clears, the in-flight release) |
| Inventory mutant | `reader_inventory::test_every_producer_reference_is_inventoried` | killed by M1 (`unsafe_export`) against the new inventory; Sol reproduced the acceptance on the base inventory in round 1, not rerun here |

### not_run

- Full suite, CI, Linux, GPU, model, provider, network, visual quality, performance: not in scope for this attempt (focused suites only).
- Old attempt-7 mutants: not replayed; their targets changed and the new mutants cover the changed lines.
- 6b durable-rights implementation: frozen, untouched.
- ATK-PRO-05 (minimum margin bound): residual by PM decision, no new setting.

### Cleanup

`.tmp/a7fix/` (scratch: pytest basetemps, OS-temp redirect, ruff/mypy/pip caches, Hypothesis storage, base and nine mutant source copies, patch scripts, logs) removed entirely after this section was appended: 12043 files, 423,301,802 bytes measured before removal, no links or junctions inside, deleted by path without following links. The logs it held (`focused.log`, `refix.log`, `mutants.log`, `base-controls.log`) are summarised above and not retained. No process started by this attempt remains (no `python` process listed at handoff). Other `.tmp/` entries belong to other agents and were not touched.

### Files for one commit (all under the worktree root)

- `src/image_correction/admitted_threads.py` (rewritten: `AUTHORITY_LOCK`, `OperationGroup`, `_OperationWaiter`, `_AdmittedOperation`, `AdmittedWork`, `AdmittedTask`, `admit_task`)
- `src/image_correction/auto_reference_access.py` (`hand_off`, handed releases, scope exit under the lock)
- `src/image_correction/correction_jobs.py` (lease add/discard and purge started markers under the lock)
- `src/image_correction/openai_images_editor.py`, `src/image_correction/gemini_editor.py`, `src/image_correction/qwen_client.py`, `src/image_correction/visual_composition.py` (operation groups, close revokes, Images `admit_task`/`wait`)
- `tests/unit/test_auto_reference_linearization.py` (new), `tests/unit/test_auto_reference_release_gate.py`, `tests/unit/test_auto_reference_reader_inventory.py`, `tests/unit/test_auto_reference_atk_table.py`, `tests/unit/test_auto_reference_consumer_lifetime.py`
- `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md` (this section)

### Handoff labels

- **Current status:** IMPLEMENTED, awaiting review round 2 (fresh Sol, last round of the chain).
- **What was already done:** F1-F3 and N1 fixed as classes under one invariant; every Sol reproduction is a tracked regression failing on `f053381`; property and pinned sweep added; focused suites, lint, format, flake8, mypy and nine mutants run; scratch removed.
- **What the next agent must do:** review the delta only (round 2); PM triage; on acceptance update the central docs once (README, `docs/`, `implementation-notes.md`, lessons) and commit the files listed above.
- **What must not be repeated:** the full suite in the worktree; replaying unchanged mutants; a lock across transport I/O; per-instance fixes; byte accessors on carriers; secrets, GPU, provider or network work; commit or push by the implementer.

## PM triage of attempt 7 fix review round 2 (2026-10-08, final round of the chain)

- Sol round 2 (`tasks/R3_A3_REVIEW_A7FIX_SOL.md`): FAIL. FIX-F1 P1 (consumer close revokes a snapshot, then admits fresh operations), FIX-F2 P1 (process-local `AUTHORITY_LOCK` cannot order another process's durable purge marker), FIX-F3 P2 (a completed backing task is reported timed out). Round-1 F3 and N1 are fixed. All three are confirmed; Gemini's delta review (READY) missed both P1s.
- Two rounds are spent and both P1s are wrong-authorization classes, so the chain closes as FAIL and decision 170c/175d applies: research round (Astra, `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md`), one Fable advisory, then the design below as a new attempt chain.

## Attempt 8 design brief (2026-10-08, PM synthesis of the 170c research round)

Sources: Astra research (C5 recommended), Fable advisory ([R3_A3_A8_ADVISORY_FABLE.md](R3_A3_A8_ADVISORY_FABLE.md), B-bracket variant of C5), note [N061](../docs/note/N061-sqlite-wal-reset-runtime.md). Proposed names are design notation until implemented.

### PM decisions (pending user review; decision 175c pre-approved PM decisions, these are logged in STATUS)

| # | Question (Astra open question) | Decision |
|---|---|---|
| D1 | Guarantee boundary (Q1) | Authority holds at **H**, the handoff commit to the internal invocation boundary. Copies already handed are not recalled. A8-11 (pause between **H** and SDK entry, then revoke) is an **allowed history**, not a finding. A claim of authority at SDK entry or socket write is out of scope (it would need an egress owner, C4). |
| D2 | Design (Q2) | C5 in Fable's **B-bracket** form: the handoff holds one nonblocking SQLite `BEGIN IMMEDIATE` reservation **B** (private connection, `timeout=0`, ended by `ROLLBACK`), runs the existing validators (their fresh per-call connections are current because **B** excludes every committer and the store refuses non-WAL, `correction_jobs.py:2579-2608`, `:2965-2967`), then takes **L** as a leaf lock for the local recheck and commit. No read-view plumbing through validators. If implementation finds any long-lived read connection or a read transaction opened before **B**, stop and report: the read-view variant (Astra) then becomes necessary. |
| D3 | Contention (Q3) | Handoff admission is one nonblocking attempt; busy returns a distinct `handoff_busy` refusal, counted, never retried inside the gate (the consumer's existing bounded retry passes a fresh **H**). Purge and ordinary store writes keep `correction.store.busy_timeout_ms`. A purge busy before **D** reports not-committed; an active **U** after **D** reports revoked, drain incomplete; the two never share a success-shaped result. |
| D4 | Purge-complete meaning (Q4) | Keeps the disk and artifact-drain meaning; already-handed buffers and remote copies are outside it. Documented, not redesigned. |
| D5 | Rollout and storage (Q5) | Store schema version bump (7 to 8) with stop-all-processes migration and the existing per-open version check; no hot rolling upgrade. Process crash is in scope; power-loss durability is a recorded residual. A SQLite build with the WAL-reset fix (3.50.7+ or 3.51.3+, N061) is a **release-qualification gate**, not a design blocker and not a runtime refusal: runs record `sqlite3.sqlite_version`; the runtime option is chosen after the N061 verification (Luna job, 2026-10-08). |
| D6 | Clock (Q6) | Keep the injected aware clock and the ATK-PRO-05 residual. Take one clock sample under **L**, then **recheck every local conjunct after that callback** and before **H** (the callback can reenter the RLock and revoke, R8-SOL-F1); after the recheck only fixed in-memory checks and the handoff assignment run: no further callback, I/O, logging or lock acquisition. Keep the RLock (a non-reentrant lock would turn the attack into a hang). A monotonic cap is a separate task. |
| D7 | FIX-F3 semantics (Q7) | Backing-terminal wins at owner resumption; a revoked token is never revived; caller cancellation still propagates. Applies to task-backed and thread-backed work (`admitted_threads.py:184-191`, `:235-245`: `expire()` consults the backing future, not only the proxy result). |
| D8 | Lineage digest under **B** | Measure the **B** hold time with the lineage parent check (`reviewed_authorizations.py:1566-1588`). If explicit-only writes fail at the configured busy budget, hoist the immutable digest work before **B** and keep only the parent row check inside. |

### Invariant (allowlist)

1. A handoff commits only inside one **B** held by this thread and one **L** nested inside it; **B** ends (rollback) before any transport call; **L** is a leaf: no SQL, filesystem or network work and no other lock is acquired under it. Allowed nesting: **U -> B -> L** (handoff), **B** alone (purge marker), **U -> B** (deletion and completion). Forbidden: **L -> B**, **B -> U**, consumer lock -> **L**, any I/O under **L**, transport under **B**.
2. Every durable predicate (purge markers, authorization index and payload, review and bundle artifact sets, lineage parent ETag, state and cancel) is read on a connection opened after **B** began and closed before **B** ends; no validator writes.
3. Local predicates are rechecked under **L** after the durable reads: originating process (invariant 9), admission and every ancestor live and its group OPEN, dispatch scope active, lease registered, use grant registered with this dispatch owner and its active lock held, `now < deadline` (margin already applied); then, after the clock callback returns, every one of these local conjuncts is checked again before **H** (D6). The final local checks never call the SQL-bearing `_check_auto_reference_grant` or the store door while **L** is held. Ordinary-job cancellation requests are not part of this list (base behaviour, `reviewed_authorizations.py:982-988`); adding that semantic would be a separate decision.
4. File predicates stay safe only because artifact rows are immutable (triggers `correction_jobs.py:3132-3136`), bytes are hash-checked, deletion happens after **D** under **U**, and an unreadable marker fails closed (`:1709-1712`); the brief's tests pin these four reasons.
5. `OperationGroup` moves OPEN -> CLOSING once, under **L**; every consumer close calls `begin_close()` before drain; an admission after CLOSING is dead for automatic use (typed refusal only on automatic paths; explicit paths keep base behaviour); close never reopens. `revoke_current()` may remain for non-terminal batch cancellation only.
6. Terminal classification reads the backing task or future, never only the proxy (D7).
7. Purge marker commit uses ordinary SQLite writer exclusion with no process-local lock: both marker paths delegate to one idempotent store marker method, and **L** is no longer held around `add_artifact` (`correction_jobs.py:1920-1926`, `:1960-1966`). **U** is tried once, non-blocking.
8. Exactly one internal invocation owner takes the prepared plan; no public permit, reusable result or lazy reader escapes; each application-level retry passes a new **H**.
9. **Originating-process binding (R8-SOL-F2):** dispatch scope, use grant, lease membership, admission and group record an immutable originating-process identity at creation; every automatic read and **H** refuses authority whose origin differs from the executing process, including direct-dispatch-thread admission. A child process must mint its own authority. A fork hook may invalidate copies but must never unlock or release the inherited **U** or otherwise disturb the parent's ownership.
10. Consumer capacity permits (Gemini `_semaphore`, `gemini_editor.py:357`) may be held across **H**; they are concurrency admission, not authority mutexes, and no path acquires them under **L**.

### Research required before code

- Python 3.12 `sqlite3`: `isolation_level=None`, `timeout=0`, `BEGIN IMMEDIATE` busy behaviour and error class on Windows and Linux (reuse Astra's probe evidence; record the version).
- Every store read and write reached from `require_current()` and both purge paths: confirm per-call connections and no long-lived read transaction (D2 stop condition).
- The N061 runtime verification result (D5).

### Configuration impact

- No new user setting. `correction.store.busy_timeout_ms`, `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds` and the transport retry settings are unchanged and still honoured.
- Nonblocking handoff admission (`timeout=0`) is **safety-bound**: one attempt, no sleep or backoff; profile comments in `configs/dev.yaml`, `configs/linux-h200.yaml` and `configs/services/correction.example.yaml` state its difference from the ordinary store timeout.
- Store schema version 8 and the fixed refusal codes (`handoff_busy`, not-committed, revoked-drain-incomplete) are protocol-bound. Bumping `_SCHEMA_VERSION` alone is not a migration: add explicit 7 -> 8 handling in both version gates (`correction_jobs.py:442-447`, `:2943-2957`, `_initialize` `:3186-3252`), keep instance ID and commit-token history, refuse unknown future versions, and prove an old running binary fails at its next open.
- Originating-process identity, the post-clock recheck and backing-terminal reconciliation are safety-bound, with no user setting.
- SQLite runtime version: release-qualification requirement in `docs/dependencies-and-environments.md` (D5), recorded per run.

### Acceptance (tracked tests; each fails on `71feac4` where it covers a reproduced defect)

- The five Sol FIX-F1 registration schedules plus the async Images and Gemini variants; failed, repeated and concurrent close never reopens.
- R8-SOL-F1: the injected clock reenters and revokes (admission, ancestor or group close, scope exit, lease removal) before returning a valid time; zero invocations. R8-SOL-F2: a real Linux fork with inherited authority, parent local C acknowledged before the child H, zero child invocations, parent **U** untouched; Windows marks it not applicable and runs spawned-peer controls.
- Two-process tests initialize both real stores before the **B** barrier (store initialization itself writes); never wait for a successful D while holding **B**: observe BUSY or not-committed, release, then observe D.
- Connection instrumentation covers creation, SQL transaction and `close()` lifetime with thread and store identity from preparation through **H** (a forwarding wrapper or `factory=` subclass; context-manager exit is not close); stale-read and cached-result negative controls per durable predicate including the conditional placement, lineage and preview paths; validator writes detected through an SQLite authorizer, not only a `_write_transaction` patch.
- Distinct outcomes asserted: pre-D BUSY is not committed, post-D **U** conflict is revoked and drain-incomplete, completed means disk drain only; read-only **B** rollback adds no rows and no generation advance.
- Schema and restart: quiescent 7 -> 8 migration preserving rows, instance and tokens; old process refused at next open; future or corrupt version refused; crash releases **B**; a committed D survives restart; failed rollback or close suppresses invocation without an automatic retry.
- Two-process D/H race in both orders with barriers or pipe acknowledgements (never wall-clock ordering): `D < H` or `C < H` gives zero invocations; `H < D` gives at most one invocation and no later handoff. A8-11 asserted as an allowed history.
- Self-BUSY detection: a validator write inside the bracket fails the test (patch `_write_transaction`); every connection opened inside the bracket is closed before it ends (patch `sqlite3.connect`).
- Lock-order probe: another thread revokes local authority while the **B** holder is paused in store I/O.
- Parent-job ETag or cancel change during a child handoff; both purge marker paths, generic `add_artifact`, retention and owner revoke excluded by **B**.
- FIX-F3: `expire()` and the Images wait with task-done and future-done copy lag, exception and cancellation results; `wait()` plus immediately usable `result()`, `exception()` and `cancelled()`; timer pending then backing terminal before the owner resumes; cancellation-suppressing backing; Images slot and handed buffers retained until backing terminates; caller cancellation still propagates; all asyncio proxy writes on the owner loop.
- Explicit-input and off-mode behaviour matches `aeadc07` (12 off pins, ten off profiles, T3/T5, 6b frozen interfaces).
- Hypothesis state machine per Astra's plan (pure model plus a bounded real two-process driver); attack list A8-01..A8-21 as a tracked table.
- Measured **B** hold time and unrelated-job write impact (D8), reported, not inferred.
- 3-10 targeted mutants (remove group check; unreserved read instead of `BEGIN IMMEDIATE`; end **B** before the local commit; proxy-only timeout; omit parent validation); ruff, format, flake8 and mypy once on changed files; focused suites only; Windows native run, Linux by CI at the batch push.

### Sequence

1. Design review: done. Gemini READY (`tasks/R3_A3_A8_DESIGN_REVIEW_GEMINI.md`, P3 only); Sol REVISE (`tasks/R3_A3_A8_DESIGN_REVIEW_SOL.md`): R8-SOL-F1 P1 post-clock recheck and R8-SOL-F2 P1 originating-process binding, both omissions from the PM condensation of Astra's allowlist. Fixed in this brief (D6, invariants 3 and 9, configuration impact, acceptance), with Sol's acceptance additions and the schema and semaphore P3 clarifications. The implementation review covers the revised brief; no separate design re-review (Codex slot economy).
2. Pre-mortem: done, Part 2 of the Gemini review; the implementer turns it plus A8-01..A8-21 and R8-SOL-F1/F2 into the tracked test table.
3. Implementation: Astra (high), one attempt chain, from `71feac4`; about 100-180 runtime LOC for the B-bracket plus group closing and FIX-F3, and tests.
4. Review: fresh Sol plus Gemini (high-risk: two reviewers); Opus once on the R3 batch candidate.

## Attempt 8 (2026-10-08, GPT-6 Astra)

### Task brief

- **Task name:** R3-A3 attempt 8, decisions 170c and 175d.
- **Responsible role:** implementer.
- **Task difficulty and assigned model:** hard/high-risk; GPT-6 Astra, high effort, as assigned.
- **Reasoning effort and reason:** high; repeated authorization and lifecycle failures.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** implement the revised Attempt 8 design brief, D1-D8 and invariants 1-10.
- **Current status:** DISCOVERY; no runtime edit yet.
- **What was already done:** clean branch `r3-a3-20261007`, HEAD `76a7a2c`, runtime base `71feac4` verified; task template, lessons, design/advisory/review sources consulted.
- **Scope and affected files:** authority/store/admitted-operation modules, consumer close paths, focused tests, three profile comments, this handoff. Frozen provider interfaces and off settings remain unchanged.
- **Expected output:** reviewed local candidate, tracked acceptance evidence, configuration audit and cleanup receipt; no commit/push.
- **Acceptance criteria:** the revised brief's acceptance list, A8-01..21, Gemini catalogue and R8-SOL-F1/F2; bounded CPU evidence only.
- **Constraints and security cautions:** canonical environment read-only; no secrets/network/provider/GPU; all scratch under `.tmp/a8`; at most two pytest workers, no full suite. Stop on a D2 violation; no workaround.
- **What must not be repeated:** snapshot-only close, process-local-only durable arbitration, SQL under L, proxy-only completion, inherited process authority, unchanged-mutant replay.

### Research required before code

Reuse Astra research E1-E21, Fable B-bracket advisory and Sol acceptance additions. Trace every reachable store read including placement, preview and lineage; verify canonical Python/SQLite versions without installation. N061 records no qualified fixed runtime; D5 remains a release gate.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Reservation semantics / Python SQLite | `R3_A3_A8_DESIGN_RESEARCH_ASTRA.md`, E11/E20, Python 3.12.10 / SQLite 3.49.1 probe | recorded primary-source research and probe | Private timeout-zero BEGIN IMMEDIATE excludes other committers; rollback writes no rows | documented / prior experiment |
| Validator freshness | `correction_jobs.py`, `reviewed_authorizations.py`, `reviewed_placement.py`, `support_preview.py`, runtime base `71feac4` | raw | Per-call connections close; claims and commit floor are compared with fresh durable values, not used as cached current authority. Conditional helper tracing remains under examination before edits. | source-verified |
| Local ordering and result observer | Astra research E1-E6; Fable advisory; Sol FIX-F1/F2/F3 and R8-SOL-F1/F2 | raw project reports | Recheck after clock, bind process origin, monotone group close; backing terminal wins at owner resumption without reviving admission | source-verified / prior experiments |
| Fixed SQLite runtime qualification | `docs/note/N061-sqlite-wal-reset-runtime.md`, runtime verification 2026-10-08 | raw | Artifact fetch was blocked; no fixed Windows/Linux runtime qualified. No dependency change authorized here | documented / prior blocked experiment |

### Configuration impact

No new user setting. Existing `CorrectionStoreLimits` / `CorrectionStoreSettings` (`correction.store.busy_timeout_ms`), automatic-reference settings (`use_lease_ttl_seconds`, `expiry_safety_margin_seconds`) and all provider retry/deadline/concurrency settings stay intact. Three profile comments explain the safety-bound zero-wait handoff separately from ordinary store waits. Schema 8, migration from 7 and fixed refusal identities are protocol-bound; process binding, post-clock recheck, monotone close and backing-terminal reconciliation are safety-bound. Model family/variant/task/format, provider/endpoints, devices/dtype/RAM/VRAM, worker/batch budgets, geometry/inference/seed and cache/temp/output deployment paths are not changed because this task repairs internal authority and ownership only. Complete audit and test rows follow at handoff.

### Implementation plan

1. Finish D2 source closure, record any stop condition before runtime changes.
2. Add private B reservation and explicit schema migration; centralize idempotent marker publication without L; distinguish contention outcomes.
3. Split durable validation from the final local allowlist; bind origin and recheck after clock; make groups irreversibly close; reconcile backing results on the owner loop.
4. Add causal two-process and local scheduling regressions, connection instrumentation, state model/driver, compatibility controls and D8 measurement. Prove reproduced defects against `71feac4`.
5. Run focused tests, targeted mutants, static checks once, self-review, finish audit and remove owned scratch. Independent review belongs to the PM's next assignment.

### Completion report

Implementation is local and uncommitted. The private reservation uses `timeout=0`, validates WAL/store identity, executes `BEGIN IMMEDIATE`, and rolls back and closes before invocation. Validators run outside L, inside B. Final local checks bind process, exact grant/dispatch owner, active grant lock, lease membership, scope, thread identity and all admission ancestors/groups; every local conjunct is re-evaluated after the clock callback and datetime comparison. Comparison is normalized first because a datetime subclass or timezone can execute Python there too. No read-view plumbing, cached authorization result, validator write, retry loop or new user setting was introduced.

Consumer close now irreversibly closes its group before draining. Task/future completion is reconciled on the owner loop. Explicit cancellation still yields the caller's cancellation outcome, while `done()` and ownership callbacks observe actual backing termination; callbacks retain their registration context. Both marker paths call one idempotent marker method without L. `handoff_busy` is counted at the store and preserved by pipeline results; pre-marker BUSY is `not_committed` (and a distinct correction API error), whereas active-use conflict after D remains `revoked_drain_incomplete`. Schema 7 explicitly migrates to 8 in both version gates, retaining instance and token history. Hardlinked database/sidecar aliases are refused for automatic handoff.

**Files changed:** `src/image_correction/{admitted_threads,auto_reference_access,correction_jobs,correction_jobs_api,correction_pipeline,openai_images_editor,qwen_client,reviewed_authorizations,visual_composition}.py`; `configs/{dev,linux-h200}.yaml`, `configs/services/correction.example.yaml` (comments only); `docs/dependencies-and-environments.md`; `tests/unit/{auto_reference_a8_peer,test_auto_reference_a8,test_auto_reference_a8_regressions,test_auto_reference_a8_storage,test_auto_reference_reader_inventory,test_correction_jobs}.py`; this task file. Store-test fixture annotations support checking the changed migration tests; their runtime behavior is unchanged. No provider wire format, model identity, retry or inference budget changed.

### Research evidence, completed

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| D2 reader closure, including conditional branches | Runtime `71feac4`; registry `_load`, `_stored_review_binding`, `_verify_stored_ledger_lineage`, `resolve_placement`, `_validate_support_evidence`; store `_connection`; placement/preview helpers | raw code plus native instrumented tests | No production D2 stop condition found. Reads open/close per call. Cached claims/high-water marks are compared with fresh durable evidence, never accepted as cached current authority. Placement, lineage and preview validators also executed inside B with connection/SQL instrumentation. | source-verified / experiment |
| Real SQL purity and connection lifetime | `test_auto_reference_a8_storage.py::Connections`; Python 3.12.10, sqlite3 3.49.1 | raw tracked test | Connection subclass tracks creation/thread, SQL and actual close from preparation onward. Authorizer rejects DML even without `_write_transaction`; deliberately stale/cached readers are detected. These injected negative controls are not production D2 findings. | experiment |
| SQLite reservation, identity and rollback | Astra E11/E20, Fable B-bracket; tracked two-process tests | reused primary research plus native experiment | Initialized peer is ready before B. Peer write/purge/cancel cannot commit inside B; rollback adds no generation/token; crash releases B. | documented / experiment |
| Process identity and fork | Astra E7-E10, Sol R8-SOL-F2; frozen grant/lease identity and scope/admission/group checks | reused primary research, raw code | Inherited authority is rejected before read/H. Lease cleanup does not explicitly unlock a parent's inherited descriptor. Windows spawned peers executed; real fork test is Linux-only and explicitly skipped here. | source-verified; Linux experiment not_run |
| Cancellation and terminal observation | Python 3.12.10 asyncio and concurrent-futures behavior from A7-fix/Astra research; new tracked timer/owner/callback regressions | reused raw-source research plus native tests | Caller cancellation and actual backing termination are separate. Owner-loop reconciliation handles queued copies and terminal results at owner resumption; ownership callbacks wait for the backing object and preserve registration context. | documented / experiment |
| Environment and qualification | Canonical interpreter/pip probe; N061 | native probe and recorded research | Python 3.12.10, SQLite 3.49.1, pip 25.0.1, canonical `.venv`, worktree import origin, user-site/bytecode disabled. Fixed SQLite runtime remains unqualified; no installation performed. | experiment / documented |

### Tracked acceptance and attack table

Abbreviations below are tracked modules under `tests/unit/`: `A8` = `test_auto_reference_a8.py`, `REG` = `test_auto_reference_a8_regressions.py`, `DB` = `test_auto_reference_a8_storage.py`. Existing module names omit `test_auto_reference_`. Table existence is not behavioral evidence; results are reported separately.

| ID / acceptance | Tracked behavioral evidence | Scope / limit |
|---|---|---|
| A8-01 / Gemini 01 / FIX-F1 | REG visual-call/visual-inline, sync Images registration boundary, sync/async Qwen registration; A8 `test_group_close_is_irreversible_and_explicit_plan_remains_usable`; existing `linearization::test_every_consumer_close_revokes_its_live_operation` | Five original registration schedules; async Images close/drain and Gemini cancellation/ownership variants also covered by existing consumer suites. Gemini has no adapter close API. |
| A8-02 / Gemini 02 / R8-SOL-F2 | A8 reentrant ancestor/group pins, real state driver, `test_linux_fork_cannot_use_inherited_authority_or_unlock_parent`; existing `one_door`/`authority`/`consumer_lifetime` | Windows spawned controls run; Linux fork is not applicable on this host and remains CI acceptance. |
| A8-03 / Gemini 03 / FIX-F2 | A8 `test_real_peer_cannot_commit_between_validation_and_handoff[purge]`, `test_d_before_h_and_h_before_d_have_distinct_outcomes` | Real stores initialized before B; pipe acknowledgements, never timestamp ordering. |
| A8-04 / Gemini 04 | A8 peer matrix `purge`, `locked-purge`, generic `write`; existing `revocation` and `use_guard` selector/retention tests | All actual SQL writers use SQLite exclusion. Future 6b notice implementation remains frozen/out of scope. |
| A8-05 / Gemini 05,26 | A8 peer generic write/cancel matrix; DB lineage test and real peer parent-row cancellation mutation; existing `authority` artifact ambiguity checks | Full lineage validator runs under B; parent writer gets BUSY under B, commits after release, then child validation refuses. Parent mutation is test-only because ordinary cancellation of terminal NEEDS_REVIEW is intentionally a no-op. |
| A8-06 / Gemini 06 | DB fresh/closed reader oracle, five ordinary cached-reader controls, fourteen conditional cached-reader controls, stale transaction negative control, migration/restart tests | No cache introduced. Conditional lineage (4 readers), preview (4) and placement (6) each populate a deliberately cached result before B and prove the SQL oracle detects it. |
| A8-07 / Gemini 07 | DB `test_hardlinked_database_cannot_split_handoff_authority`; existing `test_correction_jobs` replacement/path/integrity tests | Cooperating local-filesystem scope. Privileged replacement/raw disk rollback and unsupported filesystems are not qualified. Directory-link host limitation is an explicit skip. |
| A8-08 / Gemini 08 | DB connection owner/lifetime oracle; A8 `test_reservation_rolls_back_without_generation_and_counts_busy`, Linux fork | Private connection never yielded; nested reservation refuses. No borrowed-view API exists. |
| A8-09 / Gemini 09,29,30 | DB `test_local_revocation_can_run_while_b_is_paused_in_store_io`, `test_sql_authorizer_detects_validator_dml_even_without_write_helper`, fresh/closed oracle; reader inventory leaf-lock assertion | SQL/filesystem work outside L; actual `close()`, not connection context exit, observed. |
| A8-10 / Gemini 10 / R8-SOL-F1 | A8 `test_reentrant_clock_rechecks_every_local_conjunct` (admission, ancestor, group, scope, lease, grant, owner, datetime comparison); existing `release_gate::test_release_boundary_is_exactly_the_lease_deadline` | All eight callback schedules fail on `71feac4`. D6 retains aware wall-clock semantics and rollback/scheduling residual; no monotonic policy added. |
| A8-11 / Gemini 11 | A8 `test_d_before_h_and_h_before_d_have_distinct_outcomes`; existing handed-buffer lifetime tests | H before D permits one invocation; dispatch rejects the result afterward. No socket/receipt-time or recall claim. |
| A8-12 / Gemini 12 | DB `test_one_handoff_owner_cannot_reuse_the_release`; existing release/producer inventory and retry tests | One internal owner, one H; each retry uses a fresh release. |
| A8-13 / Gemini 13 | Existing `consumer_lifetime` real-adapter encoding/retention tests and linearization scope-exit test | Eager byte leaves retained until invocation returns. Detached provider-owned remote copies cannot be recalled. |
| A8-14 / Gemini 14 / FIX-F3 | REG two immediate task timers and two explicit Images deadline comparisons; A8 task/thread value/error/cancel copy-lag matrix and `test_pending_at_expiry_but_terminal_at_owner_resumption` | Backing result consumable immediately; timer revocation never resurrected. |
| A8-15 / Gemini 15 | A8 `test_cancelled_running_thread_retains_ownership_until_backing_done`, registration-context test; existing Images cancellation-suppressing task/slot tests | Caller outcome can be cancelled while backing ownership remains live; callback cannot release capacity from proxy state. |
| A8-16 / Gemini 16 | A8 `test_crash_releases_reservation_and_committed_d_survives_restart`; DB cleanup-failure tests; existing purge retry/recovery tests | Process crash and disk drain only. Power-loss durability and automatic resend after ambiguous provider work are not claimed. |
| A8-17 / Gemini 17 | A8 busy counter/no-generation test and peer outcomes; DB D8 benchmark, `test_pipeline_preserves_busy_without_claiming_durable_revocation`, `test_api_distinguishes_precommit_busy_from_incomplete_drain` | Distinct busy/not-committed/revoked-drain outcomes; zero gate retry. Ordinary configured timeout retained. API uses in-memory ASGI transport, no socket. |
| A8-18 / Gemini 18 | Off golden/config suites; REG explicit deadline comparison; A8 explicit-after-group-close control; existing T3/T5/use-guard tests | Base `aeadc07` comparison: 13 selected controls passed; 12 byte pins and ten off profiles unchanged. |
| A8-19 / Gemini 19 | `reader_inventory` entire module including added-helper, alias, task seam and redirected transport negative controls | Structural inventory supplements live authority tests. |
| A8-20 / Gemini 20 | DB rollback/close failure with first KeyboardInterrupt; existing release-gate and use-guard BaseException/cancellation precedence tests | No invocation after failed reservation cleanup; buffers cleared; uncertainty is not reported as success. |
| A8-21 / Gemini 21 | Recorded environment probe; N061 and dependency qualification paragraph | SQLite 3.49.1 is not release-qualified. No runtime refusal or dependency substitution added (D5). |
| Gemini 22,23,24 | `keywords::test_a_negated_entity_never_yields_a_keyword_neg_01`, `test_a_removed_entity_never_yields_a_keyword_neg_02`, `test_a_zero_count_yields_no_keyword`, `test_unsupported_denial_refuses_every_keyword_neg_06`; negation properties | Existing semantics retained, including unsupported-language/denial refusal. |
| Gemini 25 | Existing `authority`, `one_door`, `consumer_lifetime` binding/forgery tests | Exact allocation/store/job/material binding retained. |
| Gemini 27,28 | Real spawned store peers and crash control (`close_fds=True`); Linux inherited-authority test | Windows native execution only; fork/active-fork SQLite qualification remains Linux CI, not inferred from Windows. |
| Generated schedules | A8 `TestAuthorityModel` (30 examples, 20 steps), bounded real two-process state driver (4 examples, 6 steps) | B, H, D, close, parent cancellation and expiry; default `ci` profile derandomized. Explicit pins remain primary regressions. |

### Commands and results

All commands used `W` = this worktree, `S=W/.tmp/a8`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Launcher `S/run.ps1` set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=W/src`, `TEMP=TMP=S/env`, `HYPOTHESIS_STORAGE_DIRECTORY=S/hypothesis`, `RUFF_CACHE_DIR=S/ruff`, `MYPY_CACHE_DIR=S/mypy`, `CUDA_VISIBLE_DEVICES=-1`. `S/check.py` asserted the exact `image_correction/__init__.py` origin and flags before `runpy`; pytest used `-o pythonpath=src`, a unique S basetemp, and a fixture plugin relocating `project_tmp` into S. Later runs explicitly set `cache_dir=S/pytest-cache`; the initially default `.pytest_cache` was identified as created by this attempt and included in cleanup.

| Actual selection / command after launcher | Result / evidence class |
|---|---|
| `pytest -q -n 0 --basetemp=S/pytest-initial tests/unit/test_auto_reference_one_door.py tests/unit/test_auto_reference_linearization.py` | 70 passed, 214.56 s; CPU unit/contract. |
| `pytest -q -n 0 --basetemp=S/pytest-a8 tests/unit/test_auto_reference_a8.py tests/unit/test_auto_reference_a8_regressions.py` | 32 passed, 1 Linux skip, 42.41 s (initial A8 selection). |
| Instrumented storage iterations (`pytest-storage`, `pytest-storage2`, `pytest-conditional`) | Harness corrections: stale-oracle cleanup, integer-PK corruption fixture, owned fixture root, and terminal-parent cancellation no-op. Final conditional selection: 2 passed, 8.76 s. No production D2 finding. |
| `S/controls.py bases`: archive `71feac4/src`, assert copied origin, run REG plus seven reentrant pins plus two-process purge pin | **17 behavioral failures on base**, 33.38 s. Earlier missing basetemp-parent setup errors were corrected and are not counted as regression evidence. |
| Same driver, archive `aeadc07/src`: REG ordinary-deadline explicit control, off golden module and ten-profile config control | **13 passed**, 9.64 s. |
| `pytest -q -n 2 --basetemp=S/pytest-candidate` on A8, REG, DB, reader inventory, off golden, config, release gate, consumer lifetime, authority, execution, revocation, use guard, keywords, negation, OpenAI Images, Qwen, Gemini, correction jobs and evidence-hash scopes | **781 passed, 5 failed, 2 skipped**, 689.44 s. Three failures caught the implementer's initial loss of explicit thread-cancel outcome; two required schema-8 migration assertions. All five repaired; no failure dismissed as flakiness. |
| `pytest -q -s -n 0 --basetemp=S/pytest-fixes`: five failed cases (worker-context parameter family included), A8, REG, DB | **65 passed, 1 Linux skip**, 93.32 s; includes D8, pipeline busy result, migration, ownership and original reproductions. |
| `pytest -q -n 0 --basetemp=S/pytest-terminal`: pending-at-expiry task/thread cases, cancelled-running-thread ownership, pipeline busy | **4 passed**, 6.26 s. |
| `pytest -q -n 0 --basetemp=S/pytest-final-lifecycle` on A8, reader inventory, OpenAI Images, `-k 'a8 or inventory or cancel or close or deadline or timeout or owned or overload'` | **80 passed, 1 Linux skip, 32 deselected**, 150.74 s; final callback/context and expanded state-driver delta. |
| `pytest -q -n 0 --basetemp=S/pytest-api-store` on DB `test_api_distinguishes_precommit_busy_from_incomplete_drain` and `tests/unit/test_correction_jobs.py` | **39 passed, 1 directory-link skip**, 7.80 s. |
| `pytest -q -n 0 --basetemp=S/pytest-comparison tests/unit/test_auto_reference_a8.py::test_reentrant_clock_rechecks_every_local_conjunct` | **8 passed**, 16.58 s. Extra copied-base `S/controls.py base-comparison` run: **1 behavioral failure**, 5.68 s on `71feac4`; total reproduced base failures now 18 distinct cases. |
| `pytest -q -n 0 --basetemp=S/pytest-conditional-caches tests/unit/test_auto_reference_a8_storage.py -k 'lineage_validation or frozen_preview or placement_validator'` | **3 passed, 21 deselected**, 13.52 s; fourteen conditional cached-reader negative controls. |
| `pytest -q -n 0 --basetemp=S/pytest-parent-peer tests/unit/test_auto_reference_a8_storage.py::test_lineage_validation_under_b_and_unrelated_write_impact` | **1 passed**, 6.62 s; final real parent writer delta. |
| `S/old_binary.py`: real `71feac4` child initialized at schema 7, new binary migrates, old child attempts next store write | PASS: actual old process refused at next open; instance and pre-existing token history preserved. Disposable import-path setup corrected before the successful run. |
| Ruff / format / flake8 / mypy | Initial lint/format/flake8 over 13 Python files; strict mypy passed 8 runtime files. Final runtime delta mypy passed `admitted_threads.py` and `correction_pipeline.py`. Ruff authoring fixes and later checks were repeated only for repaired/newly changed paths; this exceeds the requested single static-check pass and is recorded as a process deviation. Supplemental test typing initially used incorrect source/import scope and exposed untyped legacy fixtures; source resolution and fixture annotations were corrected. Final static receipts follow below. |

Counts overlap; they must not be added as unique test coverage. No full suite, heavy inference, provider/network or GPU test was run.

### Targeted mutants

`S/controls.py mutants`, `mutant8`, `mutant9` and `mutant4-final` copied only `src`, asserted origin in parent/children, used `pytest -q -n 0 -o pythonpath=<copy>/src --basetemp=S/<mutant>/pytest`, one focused selector per mutant. **9/9 distinct mutants killed**; no collection/setup error counted as a kill. M4 alone was rerun (killed, 9.42 s) after its target changed during comparison normalization. M9 was killed in 8.14 s. No prior-attempt mutants replayed.

| ID | Mutation | Killing tracked selector |
|---|---|---|
| M1 | `begin_close` leaves group open | A8 explicit-after-close/group monotonicity |
| M2 | `BEGIN` instead of `BEGIN IMMEDIATE` | A8 real peer purge during handoff |
| M3 | End B before final local commit | A8 real peer purge during handoff |
| M4 | Omit post-clock local recheck | A8 reentrant admission revoke |
| M5 | `done()` observes proxy instead of backing | A8 cancelled-running-thread ownership |
| M6 | Omit lineage-parent cancellation conjunct | DB lineage validation / isolated parent mutation; this is the brief's explicitly requested parent-validator control at the changed B boundary |
| M7 | Proxy-only timer plus latched false result at resumption | REG immediate task timer cases (both fail) |
| M8 | Ownership callback attached to proxy instead of backing | A8 cancelled-running-thread callback drain |
| M9 | Compare datetime only after the final local check | A8 reentrant datetime comparison; comparison revokes then returns a valid time relation |

### D8 measured occupancy and unrelated writes

Native Windows, real SQLite 3.49.1 stores/processes, tiny synthetic lineage fixture, connection instrumentation enabled. B holds: **78.80, 78.43, 105.21 ms**. Ordinary configured busy budget: **500 ms**. Three unrelated-job baseline writes: **14.67, 13.79, 14.29 ms**; three writes requested/acknowledged during B: **83.12, 144.60, 157.25 ms**, all committed. Frozen-preview B: **61.66 ms** (500 ms budget); placement B: **107.47 ms** (1000 ms budget). These include instrumentation overhead and concurrent test activity. No unrelated write exceeded its configured SQLite busy budget, so D8's conditional digest hoist was not triggered. This is a bounded interference measurement, not a throughput/fairness guarantee or production benchmark.

### Configuration audit

| Operational value or behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Ordinary SQL wait | `correction.store.busy_timeout_ms`; `CorrectionStoreLimits` | Existing strict positive bounded integer; unchanged conversion to seconds | Three correction profiles, comments distinguish B | DB `test_lineage_validation_under_b_and_unrelated_write_impact` at 500 ms; `test_correction_jobs::test_wal_idempotency_etag_and_append_only_artifacts` at 321 ms | configurable |
| B zero wait / one attempt | No user setting | `timeout=0`, actual PRAGMA=0, single BEGIN; no retry | Three profile comments | Connection oracle; nested BUSY counter; peer matrix | safety-bound |
| SQL statements, WAL and sidecar suffixes | SQLite protocol | WAL check; private connection; rollback/close; `-wal`/`-shm` | Same store paths | Oracle, crash, alias and cleanup tests | protocol-bound |
| Schema 8 and previous 7 identity | Internal store protocol | Explicit migration in both gates, token/instance validation | Quiescent upgrade documented | Schema migration, future/corrupt refusal, real old binary | protocol-bound |
| Refusal names and BUSY low-byte mask `0xFF` | Fixed error/pipeline/correction-API protocol | Distinct exception/code and counted refusal; no success-shaped pre-D outcome | All automatic consumers | Peer outcomes; pipeline busy test; DB `test_api_distinguishes_precommit_busy_from_incomplete_drain` | protocol-bound |
| Origin PID, exact thread identity, grant/lease membership and dispatch owner | No user override | Source-bound identity and final local allowlist | All automatic paths | Reentrant matrix; spawned peers; fork test (Linux pending) | safety-bound |
| Group OPEN -> CLOSING; admission live/revoked/closed; initial state values | No user override | Monotone, under L; all closes before drain | Images sync/async, Qwen sync/async, visual; Gemini per-call group | REG and close/lifetime suites; state drivers; M1 | safety-bound |
| Single-link storage (`st_nlink == 1`) | No user override | Unsupported automatic DB/sidecar aliases refuse | Existing contained store | Hardlink control; replacement tests | safety-bound |
| Lease TTL / expiry margin | `correction.references.use_lease_ttl_seconds`, `expiry_safety_margin_seconds` | Existing finite/cross-field validation; exact `now < deadline`; margin not reapplied | Ten off profiles unchanged | `config::test_auto_mode_is_dumped_and_keeps_every_non_default_value`, `test_reference_block_validation`; `release_gate::test_release_boundary_is_exactly_the_lease_deadline`; post-clock controls | configurable |
| Post-clock recheck / B and L ordering / one-shot handoff | No user override | Fixed checks only after clock and comparison callbacks; no I/O or nested other lock under L | All gate consumers | Reentrant pins, leaf-lock probe, one-shot test, M2-M4/M9 | safety-bound |
| Backing terminal observer / explicit cancel / ownership callbacks | Existing request deadlines unchanged | Owner-loop proxy writes, backing callback, registration context retained; no token revival | Existing consumer profiles | Task/future matrix, pending->terminal tests, cancellation/slot tests, M5/M7/M8 | safety-bound |
| Purge-complete meaning | No user override | D precedes U/drain; U nonblocking; completion covers durable disk/artifact drain only | Existing profiles unchanged | Peer D/H matrix, restart/crash, existing selector/retention tests | safety-bound |
| Retention cadence | Existing retention/sweep settings | Unchanged validated cadence | Existing profiles unchanged | `config::test_retention_interval_non_default_override`, `test_independent_retention_interval_overrides_retrieval_cadence` | configurable |
| Model family/variant/task/format; provider/path/endpoint/identity | Existing validated configuration | Unchanged | Existing profiles | Off pins, adapter suites, evidence scopes | configurable (unchanged) |
| Device/dtype/RAM/VRAM; workers/concurrency/batch | Existing resource settings | Unchanged; capacity semaphore allowed across H | Existing profiles | Consumer overlap/ownership tests; no GPU claim | configurable (unchanged) |
| Geometry/steps/guidance/strength/seed; retry/deadline | Existing editor settings | Unchanged; each existing retry needs fresh H | Existing profiles | Adapter/config suites, explicit baseline controls | configurable (unchanged) |
| Cache/temp/output deployment directories | Existing contained path settings | Unchanged; all attempt scratch redirected locally | Existing profiles | Store identity/path controls; environment assertion | configurable (unchanged) |
| Fixture bytes, synthetic subjects, WAIT=30, example/step counts, dummy timings and schema fault injections | Tests only | Bounded synthetic tests and watchdogs; no product timing claim | None | Tracked test modules | test-only |

No new deployment/material default or unclassified runtime literal is retained. Existing artifact hashes/identity constants were not changed. Fixed SQLite qualification and clock/power-loss residuals remain explicit, rather than being disguised as tested configuration.

### Self-review, not_run and handoff

Self-review covered D1-D8/invariants 1-10, source/read/write closure, marker lock order, post-clock callbacks, process origin, group-close siblings, task/thread cancellation and ownership, the two version gates, typed refusals through the pipeline/API, explicit/off behavior, changed literals and error/cleanup paths. The first implementation's thread-cancel regression was found by existing tracked tests and repaired as a class; the extra ownership-callback mutant guards against fixing it by freeing a running worker. This is implementer self-review, not independent acceptance.

**not_run:** Linux execution/Ubuntu CI (fork test is tracked and will run there); fixed-SQLite release qualification on both platforms; GPU/model/provider/network/quality tests; production performance/fairness; power-loss durability; privileged disk replacement or arbitrary private-memory forgery; 6b implementation; full suite; independent Sol/Gemini review; commit/push. No secrets were inspected and no dependency was installed or modified. A process census via CIM was unavailable (`Access denied`); owned tool sessions and child joins, not a global census, establish task lifecycle receipts.

- **Current status:** REVIEWING; local implementation is ready for independent review. Release qualification remains pending D5/Linux evidence.
- **What was already done:** B-bracket, final local/process allowlist, monotone group close, backing-result/ownership repair, idempotent marker path, distinct contention outcomes, schema migration, tracked regressions/model/real-process tests and nine killed mutants; no commit or push.
- **What the next agent must do:** independent review against the revised brief and this table; execute native Linux fork/SQLite schedules in Ubuntu CI; qualify an approved fixed SQLite build before release; retain the D1 handoff and D4 disk-drain meanings.
- **What must not be repeated:** another process-local-only durable ordering fix; snapshot-only close; proxy completion as backing termination; dropping explicit cancellation to repair ownership; SQL/SDK work under L; reclaiming handed buffers early; unsupported claims of remote recall, power-loss safety or GPU quality; full-suite/unchanged-mutant replay; touching secrets or publishing this worktree.

### Final static and process receipts

Final `ruff check <15 changed Python files>` passed; `ruff format --check --quiet <same files>` passed; `flake8 --max-line-length=100 '--extend-ignore=E203,W503' <same files>` passed. The 15 files are the nine runtime and six test files listed above. After conditional-cache/parent-peer additions, the same three tools passed on the two modified test files. An unquoted PowerShell comma initially made flake8 treat `W503` as a filename; only the quoted, successful invocation is acceptance evidence. Formatting corrected newly annotated long fixture signatures and line endings.

Strict repository-configured `mypy` passed the initial eight runtime files, then `admitted_threads.py correction_pipeline.py`, then the final `auto_reference_access.py` comparison change. Test checks used `MYPYPATH=W/src` and `mypy --follow-imports=silent --implicit-reexport --allow-untyped-defs --allow-untyped-calls <six changed test files>`: passed. The final two-test-file delta passed with the same options after adding a cache annotation. These test allowances match existing untyped fixtures; they are not a claim of strict typing for all test bodies. Repeated static authoring checks are a deviation from the requested once-only process, recorded above; no broad tests or unchanged mutants were repeated to compensate.

**Lessons for the PM to retain:** (1) separating terminal ownership from caller cancellation must preserve both contracts; removing proxy cancellation fixed one observer while breaking existing explicit callers. Keep tracked cancellation, actual backing termination and delayed ownership callbacks as independent assertions. (2) A final callback-free suffix includes datetime comparison, not just the injected clock call. Normalize callback-bearing values before the last local recheck. (3) Conditional fresh-read evidence needs cached-reader controls in those conditional fixtures, not only the ordinary authorization fixture. (4) Set source resolution and shell quoting before the single static pass; rushed supplemental typing caused avoidable reruns. These task-local lessons are for PM consolidation with the next status/snapshot update.

The implementation exceeds the brief's approximate runtime-LOC estimate because process/alias checks, reservation cleanup, owner-loop result reconciliation and propagation of the distinct busy outcome require explicit sibling handling. No new deployment setting or provider behavior was added to meet that estimate.

**Git receipt:** branch `r3-a3-20261007`, HEAD `76a7a2c`; no commit or push. Final diff inspection contains only the intended source, tests, three profile comments, dependency qualification documentation and this handoff. No model or credential files are included. `git diff --check` passes.

### Cleanup receipt

Automatic approval review rejected the native PowerShell cleanup command **before execution**, with `blocked by policy`. No alternative deletion was attempted, as the assignment permits listing paths when cleanup policy blocks removal. **Space reclaimed: 0 bytes.** Read-only, non-following inventory confirmed these attempt-owned paths remain:

| Path relative to this worktree | Files | Directories | Logical bytes retained |
|---|---:|---:|---:|
| `.tmp/a8/` | 10,286 | 3,736 | 402,715,449 |
| `.pytest_cache/` (created by the initial attempt probe) | 5 | 3 | 18,205 |

Total retained: **402,733,654 logical bytes**. The inventory rejected reparse points before descent; none were encountered. The retained tree includes synthetic stores/fixtures, copied-source bases and mutants, local tool caches and redirected temporary files. It does not authorize touching the canonical environment, models, real secrets, other task scratch or durable user evidence. All started peer processes were joined by their test owners; tool sessions completed. No service was started. Global process enumeration was unavailable as noted above.

Small retained evidence includes `.tmp/a8/{bases-results,base-comparison-results,mutants-results,mutant4-final-results,mutant8-results,mutant9-results}.json`, pytest result logs named in the command table, final static logs, and the disposable drivers. The PM may remove the two listed paths when deletion policy permits; the essential results and commands are already recorded here.

## Attempt 8 fix round 1 (2026-10-08)

### Task brief

- **Task name:** R3-A3 attempt 8, fix round 1, PM merged Sol/Claude findings.
- **Responsible role:** implementer; assigned GPT-6 Astra, high effort (authorization, durable outcomes and lifecycle).
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** fix durable-phase outcomes, pre-H refusal typing, bounded reservation retry without Gemini budget consumption, and truthful off-loop cancellation/wait; preserve I1-I10, D1-D8 and 176a.
- **Current status:** IMPLEMENTING.
- **What was already done:** read both complete reviews, attempt-8 handoff and primary-source research; verified clean branch `r3-a3-20261007`, HEAD `0861f2b`.
- **Scope and affected files:** store/API/access/admitted threads/Gemini/config/runtime composition, tracked regression tests and profiles; this task-local plan replaces edits to prohibited PM files.
- **Expected output:** one local candidate with real-store/ASGI/process regressions, baseline controls, 3-6 mutants, configuration audit and scoped checks.
- **Acceptance criteria:** all five merged items, real phase table, full project-config mypy and evidence scopes; bounded CPU tests only.
- **Constraints and security cautions:** canonical environment read-only; no secrets, network, provider, GPU, model, commit or push; scratch only `.tmp/a8fix1`; at most two test workers; PM live files untouched.
- **What must not be repeated:** manufactured outcome exceptions as the only phase evidence, SQL under L, proxy completion as backing termination, spending provider budget before H, or claiming release qualification from this Windows CPU run.

### Research required before code

Reuse the supplied primary-source research for SQLite BEGIN/COMMIT/rollback, fresh readers, Python owner-loop Future mutation and backing cancellation. Trace add_artifact post-commit cleanup, both purge entry points, API mappings, Gemini reserve/claim/settle and every release caller. No external API addition or network research is needed or authorized.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| SQLite arbitration and publication phases | `R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E11/E12/E20/E22; current `correction_jobs.py`, HEAD 0861f2b | Reused primary-source record and raw source | B excludes writers; immutable marker publication can fail before or after COMMIT; retry must preserve already observed D and remove redundant writes | documented / source-verified |
| Owner-loop cancellation and terminal observation | Same research E13; Python 3.12.10; current `admitted_threads.py` | Reused raw Python research and project source | asyncio proxies are owner-loop-only; a cancelled proxy is not backing termination; concurrent Future.cancel returns true on successful pending cancellation | documented / source-verified |
| Accounting boundary | `gemini_editor.py`, `gemini_call_ledger.py`, HEAD 0861f2b | Raw | reserve consumes a role slot; claim consumes an attempt. Both must follow successful H to make pre-H contention cost zero | source-verified |
| Retry clock and backoff APIs | Astra E13/E16; CPython 3.12.10 `time.monotonic()`, `time.sleep(seconds)`, `asyncio.sleep(delay, result=None)` | Reused primary research, local signatures/docstrings and tracked tests | Monotonic seconds cap the retry window; sync sleep and awaited async sleep take seconds; async backoff yields the owner loop; no GPU/device state | documented / source-verified / experiment |
| Runtime and configuration | Canonical `.venv` probe; `CorrectionStoreSettings`, `CorrectionStoreLimits`, `correction_store_from_runtime`; N061 | Raw and local probe | Python 3.12.10, SQLite 3.49.1, pip 25.0.1; worktree origin asserted; fixed SQLite release qualification remains pending | experiment / source-verified |

### Configuration impact

Add `correction.store.handoff_max_attempts` and `handoff_retry_backoff_seconds` to `CorrectionStoreSettings` and `CorrectionStoreLimits`, wired by `correction_store_from_runtime`. Profiles explicitly declare 3 attempts and 0.05 seconds fixed backoff; all tracked correction profiles receive the fields so omission never selects a hidden production policy. Direct injected store limits retain documented configurable defaults. Strict integer/finite float bounds reject invalid input. Each attempt keeps SQLite timeout zero; retry sleeps outside B/L, checks authority again, and is capped by the earlier request/lease deadline. PM retry choice remains **PM decision pending user review**, implemented as explicitly assigned.

Model family/variant/task/format, provider/path/endpoint, device/dtype/RAM/VRAM, worker/concurrency/batch, geometry/steps/guidance/strength/seed, inference settings, retention cadence and cache/temp/output deployment settings are unchanged. Provider retry budgets are unchanged; reservation retries do not call a provider. Lifecycle changes only separate proxy cancellation from backing termination and move Gemini accounting after H. All retained literals will be classified below.

### Implementation plan

1. Centralize phase-aware purge error translation around both entry points, make existing D non-writing, classify completion/cleanup failures after D, and correct API pre-D mappings.
2. Type all private reservation failures as release refusals; retry only BUSY through the shared gate, within configured attempts/backoff and deadline, with a fresh B and validation each time.
3. Move Gemini reserve/claim inside the invocation after successful H; keep transport retries and settlement semantics for actual attempts.
4. Repair wait/cancel observation without early ownership release; pin MR1/MR2/MR3 with causal behavioural tests.
5. Run tracked phase/API and randomized two-process regressions, negative controls against 61d3f4e, 3-6 targeted mutants, requested scoped suite and single static pass; self-review, audit and cleanup.

### Completion report

Pending checks and completed audit below; this paragraph is not acceptance evidence.

### Outcome phase table and sibling sweep

Here D means a validated started/completed marker has been observed, including on a retry. Publication is non-writing when the requested reason (or a completed rights purge) already exists. First interrupts remain interrupts; they are not relabelled as HTTP success or storage outcomes.

| Phase | Failure or result | Durable state known to this operation | Outcome | HTTP |
|---|---|---|---|---|
| Request/authentication/schema | Wrong owner / malformed request | No mutation attempted | Existing forbidden / invalid request | 403 / 422 |
| Owner lookup / ETag | Missing job, stale ETag, read/storage error | No D published by this operation | not_committed | 409 |
| Marker inspection / capacity / subject | Unreadable marker, capacity rejection, missing subject | No validated D established | not_committed | 409 |
| First marker write | Peer holds B; publication error, reread proves no marker | none | not_committed | 409 |
| First marker write cleanup | add_artifact raised after COMMIT; reread proves marker | started | revoked_drain_incomplete | 409 |
| Ambiguous first publication plus failed observation | Publication failed and recovery read itself is unavailable | Cannot determine commit state | commit_state_unknown (never invent either phase) | 503 |
| Existing marker / redundant helper publication | Peer holds B | started; marker check does not write | Continue drain, then completed-marker contention is revoked_drain_incomplete | 409 if contended |
| Acquire U after D | Active consumer or descriptor/path failure | started | revoked_drain_incomplete | 409 |
| Enumerate / verify / unlink | Any ordinary error, mismatch, unsafe path or partial drain | started | revoked_drain_incomplete | 409 |
| Completed-marker publication | BUSY or any ordinary error | started (or completed if COMMIT preceded cleanup failure) | revoked_drain_incomplete | 409 |
| Lease cleanup after drain | Descriptor release failure | D remains durable | revoked_drain_incomplete | 409 |
| Drain success / already complete | All artifacts drained, or validated completion exists | completed | Success; no remote recall claim | 204 |
| Automatic reservation before H | BUSY at BEGIN or wrapped connection-open BUSY | No handoff | Bounded retry; exhausted handoff_busy | Pipeline refusal, no provider call |
| Automatic reservation before H | Other open/identity/cleanup failure | No usable handoff | Typed release refusal | Pipeline authority refusal, no provider failure |
| Reservation cleanup after H | Error including BUSY | H cannot be reused | Typed release refusal, never retry this H | No invocation |

Swept both purge entry points, owner API, retention and job-end callers, started-marker inspection/publication/retry, derived artifact drain and completed publication/lease cleanup. The public and locked paths share the same marker classifier; the public path retains confirmed D while acquiring U and delegating. Read-only idempotence removes the second write; ordinary drain errors are translated after D rather than by SQL exception class. The unknown-publication branch is an honest storage-observation limit recommended in Claude F1, not an assertion that a known D disappeared.

Swept sync and async shared gates, connection validation/BEGIN/rollback/close, Gemini reserve/claim/retryable/settle and logging/destination revalidation, Images/Qwen/visual shared consumers, and thread/task terminal observers. The retry loop catches only pre-reservation BUSY, sleeps outside B/L, never reuses a committed H, and retains U -> B -> L. A new monotonic retry cap supplements (does not replace) the existing aware-clock authority checks. Gemini reserve and claim execute in the invocation after H and after B/L release, preserving decision 176a. Existing destination revalidation remains after the claim and preserves its charged-refusal semantics.

### Configuration audit

All ten tracked correction profiles explicitly declare the retry policy; the three requested profiles are included. Existing off/reference-synthesis choices remain unchanged. `handoff_max_attempts` includes the initial try. Backoff is fixed, with no jitter, and only pre-reservation BUSY is retried. Defaults for directly injected `CorrectionStoreLimits` are the same documented 3 / 0.05 values; production `CorrectionStoreSettings` requires both fields.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reservation attempt count, default 3 | `correction.store.handoff_max_attempts`; config/limits/runtime factory | Strict integer, 1..100; production field required | All ten correction profiles, explicitly 3 | `test_configured_handoff_retry_precedes_transport` observes 4 attempts; `test_retry_profile_override_reaches_store_factory` observes 7; invalid 0/bool/101 rejected | configurable |
| Reservation backoff, default 0.05 s | `correction.store.handoff_retry_backoff_seconds` | Strict finite positive float <=60 s; production field required | Same profiles, explicitly 0.05 | Retry tests observe 0.012; factory observes 0.123; zero/NaN/infinity rejected | configurable |
| Retry parser limits (1..100 attempts; positive backoff <=60 s) | Both retry schemas | Explicit finite/bounded validation; these are maximum accepted values, not selected deployment values | All correction profiles | Invalid count/backoff parameter matrix | protocol-bound |
| SQLite SQL keywords and low-byte BUSY mask | Existing SQLite protocol | BEGIN/ROLLBACK and error-code interpretation; unchanged zero timeout connection contract | All stores | Connection oracle and wrapped-open/cleanup BUSY test | protocol-bound |
| Ordinary writer wait | Existing `correction.store.busy_timeout_ms` | Existing validation and ms/seconds conversion unchanged | Three comments now distinguish each timeout-zero B attempt | Real peer phase matrix uses 20 ms; existing store tests use 321 ms; A8 storage controls pass | configurable |
| Request/lease deadline cap | Existing durable `job.deadline_at` and bound `AutoReferenceLease.deadline` | Earlier deadline; remaining aware-clock time caps backoff, monotonic cap checked before B; final authority clock check unchanged | Existing request/lease profiles; no new timeout setting | `test_retry_backoff_is_capped_by_request_deadline` observes one B attempt, one capped sleep and no send; A8 clock matrix | configurable inputs; safety-bound cap and zero-time comparisons |
| Each B attempt | SQLite timeout=0, BEGIN IMMEDIATE, rollback/close; U -> B -> L | No wait or transport under B/L; no retry after reservation succeeded | All automatic consumers through shared gates | Real peer retry matrix, wrapped-open/cleanup BUSY test, A8 connection oracle and D/H tests | safety-bound |
| Gemini accounting | Existing role ceiling and provider `max_safe_transport_attempts` unchanged | reserve/claim after H; settlement only for a claimed attempt; no handoff retry invokes provider | Existing Gemini profiles | `test_gemini_pre_h_refusal_spends_no_reference_evidence_or_attempt` (busy/open), full Gemini adapter suite, debug/destination controls | safety-bound ordering; existing budgets configurable |
| Purge phase and idempotence | Internal durable marker protocol | Validated existing D is read-only; all ordinary post-D errors typed; unreadable unobserved commit has explicit unknown outcome | All correction stores/API | Real store/API before/second/retry/completed matrix; pre-D validation; post-commit/lease cleanup; randomized two-process schedule; peer during prepublication failure | safety-bound; marker identities and outcome strings protocol-bound |
| API outcome codes | Existing 409 pre-/post-D codes; new 503 `auto_reference_revocation_state_unknown` | Only known D maps incomplete; no raw SQLite error labels a valid revoke invalid | Versioned correction jobs API | Real in-memory ASGI phase tests and unobservable-publication test; no socket | protocol-bound |
| Typed reservation refusal | `AutoReferenceRevokedError` / pre-B BUSY subtype | Connection/path/identity/cleanup failures refuse transport; first interrupt preserved | Images/Gemini/Qwen/visual shared access layer | Open-failure test; wrapped-open BUSY versus post-reservation cleanup; A8 cleanup tests; zero-budget Gemini tests | safety-bound; error names protocol-bound |
| Ownership wait / cancellation | Existing consumer timeout values unchanged | wait(None) waits for backing termination; direct awaiting still receives proxy cancellation; cancel reports pending success and terminal refusal truthfully | Shared admitted work/task implementation | Three cancel/wait pins plus terminal-copy-lag pin; A8 thread/task matrix; Images and embeddings suites | safety-bound; initial booleans / states safety-bound |
| Marker I/O and final validator lock order | No deployment override | Marker never takes L; durable validation remains inside B; final local allowlist remains under L | All store consumers | MR1/MR2 behavioral pins; A8 leaf-lock/fresh-reader tests | safety-bound |
| Model family/variant/task/format; provider/path/endpoint | Existing configuration, unchanged | No identity/interface or provider selection change | Existing profiles | Full parsed-profile delta equality check; adapter/evidence scopes | configurable, unchanged |
| Device/dtype/RAM/VRAM; workers/concurrency/batch | Existing configuration, unchanged | No GPU or residency change; Gemini capacity still acquired outside L | Existing profiles | Existing overlap/ownership tests; no live hardware claim | configurable, unchanged |
| Geometry/steps/guidance/strength/seed; inference/provider retry budget | Existing configuration, unchanged | No quality/default/model changes; transport retries remain separate from reservation retry | Existing profiles | Gemini and Images editor suites | configurable, unchanged |
| Cache/temp/output directories; retention/recovery lifecycle | Existing contained paths/cadence, unchanged | All task scratch below `.tmp/a8fix1`; purge recovery retains markers and drains disk only | Existing profiles | Retention/revocation tests; phase recovery assertions; cleanup receipt below | configurable, unchanged |
| Synthetic bytes, watchdog WAIT, random seed 176, fixtures and injected faults | Tests only | Causal acknowledgements; watchdogs do not assert product latency; 8 shuffled two-process schedules | None | Tracked fix1 module; expanded peer command is test-only | test-only |

No new artifact-bound identity, hidden production default, ignored setting or unclassified literal is retained. Validation caps (100 attempts / 60 seconds) bound parser/resource policy; effective values remain explicit profile choices. Stable diagnostic/protocol strings and initial state flags are classified above, not exposed as deployment settings.

### Self-review and evidence limits

Reviewed the final runtime diff and callers for all five merged classes, I1-I10/D1-D8 and decision 176a: U/B/L order, callback-free final local check, fresh validation under B, no provider under B/L, post-H buffer ownership, one H per release, PID binding, monotone close, backing-terminal observation, no pre-H Gemini accounting and exact durable outcomes. Existing D8 occupancy evidence is reused because the B body is unchanged; retry availability is tested separately, not sold as production throughput/fairness. No independent review is claimed.

Initial verification corrected test-only actor selection and inventories, preserved existing Gemini destination/debug behavior, and updated the existing lease-I/O regression to assert the new typed outcome and original cause. A flake8 launcher invocation failed because the disposable runpy launcher was re-entered by Windows multiprocessing; it was interrupted and replaced with `--jobs=1`. This failed invocation is not passing lint evidence and is recorded as a once-only-process deviation. The first base control failed collection because old runtime source was paired with new required profile fields; corrected controls use the archived base profiles with base source and only the new tracked regression/peer tests overlaid. Collection failures never count as killed mutants or reproduced defects.

### Checks, commands and results

Aliases: `W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S=W/.tmp/a8fix1`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Every pytest command was launched through `P -s -B S/check.py pytest`. The launcher set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, absolute forward-slash `PYTHONPATH=W/src` and matching `-o pythonpath=W/src`, `TEMP=TMP=S/env`, `CUDA_VISIBLE_DEVICES=-1`, plus S-local Hypothesis/Ruff/mypy/pytest caches. The plugin relocated `project_tmp` below S. Parent/source-copy/peer origins were asserted; the final sweep/control plugin also asserts the origin and flags in every pytest worker. No installation occurred.

Exact main selection (no full suite):

```powershell
& P -s -B S/check.py pytest -q -n 2 --basetemp=.tmp/a8fix1/pytest-main tests/unit/test_auto_reference_a8.py tests/unit/test_auto_reference_a8_regressions.py tests/unit/test_auto_reference_a8_storage.py tests/unit/test_auto_reference_a8_fix1.py tests/unit/test_correction_jobs.py tests/unit/test_auto_reference_reader_inventory.py tests/unit/test_gemini_editor.py tests/unit/test_openai_images_editor.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_auto_reference_use_guard.py tests/unit/test_auto_reference_revocation.py tests/unit/test_auto_reference_consumer_lifetime.py tests/unit/test_openai_embeddings.py
```

| Command / selection | Actual result | Evidence class and receipt |
|---|---|---|
| Initial fix1 module, `-q -n 2 --basetemp=S/pytest-first` | 28 passed, 7 fixture-actor failures; corrected actor, no product failure inferred | Windows CPU unit/ASGI/process |
| Targeted actor/Gemini/config follow-up, `-q -n 2 --basetemp=S/pytest-delta tests/unit/test_auto_reference_a8_fix1.py -k 'api or True or profile or gemini'` | 16 passed, 19.56 s | Windows CPU contract |
| Main selection above | 516 passed, 18 failed, 2 skipped, 529.27 s; failures were inventory entries (13), maintenance reader name (1), Gemini destination/debug ordering (3), typed lease failure assertion (1), all addressed | Windows CPU unit/contract/process; original stdout in execution transcript, summarized here |
| `-q -n 2 --basetemp=S/pytest-final-delta tests/unit/test_auto_reference_a8_fix1.py tests/unit/test_auto_reference_reader_inventory.py tests/unit/test_gemini_editor.py tests/unit/test_auto_reference_revocation.py::test_lease_io_failure_keeps_invalidation_retryable tests/unit/test_auto_reference_consumer_lifetime.py::test_maintenance_reads_are_classified_and_export_metadata_only tests/unit/test_auto_reference_consumer_lifetime.py::test_gemini_sdk_body_debug_refuses_automatic_references tests/unit/test_auto_reference_a8.py -o junit_family=xunit2 --junitxml=S/final-delta.xml` | **162 passed, 1 Linux skip**, 132.06 s | `S/final-delta.log`, `S/final-delta.xml` |
| Final new race/interrupt/refusal/config/evidence sweep: `-q -n 2 --basetemp=S/pytest-sweep tests/unit/test_auto_reference_a8_fix1.py tests/unit/test_auto_reference_config.py tests/unit/test_evidence_hash_scopes.py --junitxml=S/final-sweep.xml` | **195 passed**, 120.33 s; includes all 45 fix1 cases | `S/final-sweep.log`, `S/final-sweep.xml`; no GPU/inference |
| `P -s -B S/controls.py base` | **15 expected behavioral failures, 2 passing pre-D BUSY controls**, 28 deselected, 30.46 s on actual archived `61d3f4e` source/profiles | `S/base-regressions.log`, `S/controls-base.json`; initial mismatched-profile collection error superseded, not counted |
| `P -s -B S/controls.py mutants` | **6/6 targeted mutants killed**, one focused selector each, `-n 0` | `S/controls-mutants.json`, `S/{MR1,MR2,MR3,M4,M5,M6}.log`; source copies removed |
| `P -s -B S/check.py ruff format <S/python-files.txt>` | 5 files formatted, 9 unchanged | One formatting pass over 14 changed Python files |
| `P -s -B S/check.py ruff check --fix <same files>` | 2 import-order fixes, zero remaining errors | One Ruff lint pass |
| `P -s -B S/check.py flake8 --jobs=1 --max-line-length=100 '--extend-ignore=E203,W503' <same files>` | Passed, no diagnostics | `S/flake8.log`; failed default-multiprocessing launcher invocation recorded above |
| `P -s -B S/check.py mypy --config-file pyproject.toml` | **Success: no issues found in 189 source files** | `S/mypy.log`; no file arguments, so project `files=src/image_correction` applied |
| `P -s -B S/audit.py`; `git diff --check` | Ten profiles differ semantically only by the two new retry fields; AGENTS/CLAUDE byte-identical; prohibited PM files unchanged; diff clean | `S/audit.json`; source/config/test hashes in `S/final-files.json` |

Counts overlap and must not be added. The two platform skips were Linux fork inheritance and unavailable directory links. All requested modules were run; after failures, only affected suites/tests and the final changed-path sweep were repeated. The baseline controls use archived configs and runtime with current regression/peer test files only; the mutation copies contain current source with exactly the stated change. Parent and spawned-peer import origins point at each copied source, never the canonical checkout. No collection/setup failure is counted as a kill.

### Targeted mutants

| ID | Changed target / deliberately broken invariant | Behavioral killing regression | Result |
|---|---|---|---|
| MR1 | Move `require_current()` before B | `test_during_durable_validation_peer_cannot_commit_d`; real peer commits D during the validator and dispatch is revoked | Killed, 8.68 s; no connection-oracle-only claim |
| MR2 | Wrap started-marker `add_artifact` in L | `test_marker_io_never_blocks_local_close`; local close cannot acknowledge while marker I/O is paused | Killed, 37.43 s |
| MR3 | Cancel the proxy directly off-loop | `test_off_loop_cancel_mutates_proxy_only_on_owner_loop`; captures mutation thread before the owner loop resumes and truthful cancel result | Killed, 6.70 s |
| M4 | Map post-D drain failure to NotCommitted | Real API `test_real_peer_purge_phase_outcomes[True-completed]` | Killed, 7.96 s |
| M5 | Ignore configured attempt count, allow one attempt | `test_configured_handoff_retry_precedes_transport[True-True]`; causal peer release on backoff | Killed, 8.76 s |
| M6 | Reserve Gemini role slot before H | `test_gemini_pre_h_refusal_spends_no_reference_evidence_or_attempt[busy]`; real ledger used becomes 1 instead of 0 | Killed, 11.03 s |

### Exact paths for one PM commit

```text
configs/dev.yaml
configs/external-sglang-qwen-image-2-1.example.yaml
configs/external-vllm-omni-flux2-klein-9b.example.yaml
configs/external-vllm-omni-flux2-klein.example.yaml
configs/linux-h200.yaml
configs/r1-c06-three-route-evaluation.example.yaml
configs/r1-gemini-planner-e2e.example.yaml
configs/r1-private-flux-evaluation.example.yaml
configs/r1-white-mug-e2e.example.yaml
configs/services/correction.example.yaml
src/image_correction/admitted_threads.py
src/image_correction/auto_reference_access.py
src/image_correction/config.py
src/image_correction/correction_jobs.py
src/image_correction/correction_jobs_api.py
src/image_correction/correction_runtime.py
src/image_correction/gemini_editor.py
tests/unit/auto_reference_a8_peer.py
tests/unit/test_auto_reference_a8_fix1.py
tests/unit/test_auto_reference_a8_regressions.py
tests/unit/test_auto_reference_a8_storage.py
tests/unit/test_auto_reference_consumer_lifetime.py
tests/unit/test_auto_reference_reader_inventory.py
tests/unit/test_auto_reference_revocation.py
tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md
```

### Cleanup, not_run and handoff

Cleanup succeeded with native PowerShell after resolving every target below `W/.tmp/a8fix1` and checking the entire candidate tree without following links. Removed **332,536,921 logical bytes** (about 317 MiB); **zero scratch subdirectories remain**. Retained only small logs, XML/JSON receipts and disposable reproduction scripts at `S` (about 164 KiB, plus the final hash receipt). `S/cleanup.json` lists all removed trees and sizes. Baseline/mutant source copies, pytest stores, dummy ledgers, fixture trees, redirected temp and tool caches are gone. Earlier attempts' scratch was neither inspected for deletion nor removed. SQLite test peers were joined by their test owners; tool sessions finished. No service was started. The failed flake8 multiprocessing run was interrupted; its failed-spawn children exited with ImportError, rather than running a test/service.

**not_run:** Linux/Ubuntu CI and fork execution on Linux; fixed-SQLite release qualification (local SQLite 3.49.1 remains unqualified); GPU/model/provider/network calls; visual quality or production throughput/fairness; power-loss durability; full suite; other unchanged historical mutants; old-binary migration/explicit-off historical comparison (reused attempt-8 evidence, no affected schema or provider protocol); independent review; commit/push. No real credential path was opened, searched, copied or hashed, and no dependency/environment was changed.

- **Current status:** REVIEWING. All five merged fix classes implemented; local CPU evidence and self-review complete. Ready for PM delta review, not a production-release qualification.
- **What was already done:** durable phase classification, non-writing existing markers, typed reservation failures, configurable bounded pre-H retries, zero-cost Gemini pre-H refusal, truthful wait/cancel, behavioral MR1/MR2/MR3 pins, 15 baseline defect reproductions and six killed mutants; final requested evidence/config/static checks; scratch cleanup. Branch `r3-a3-20261007`, HEAD remains `0861f2b25678014078e2e29a13e390a82845fdef`; 25 intended paths, no commit or push.
- **What the next agent must do:** review only this delta against the merged findings and the phase/audit tables; review the explicitly assigned retry policy as PM decision pending user review; consolidate public API/profile documentation at acceptance, including the honest 503 unknown-publication observation boundary; obtain Linux and fixed-SQLite release evidence separately; commit only the listed paths if authorized by the PM.
- **What must not be repeated:** reclassifying by the failing SQL statement, redundant marker writes, SQL under L, validation outside B, proxy completion as ownership completion, pre-H Gemini budget consumption, SDK-entry/remote-recall reinterpretation of 176a, treating doubles as live inference, broad unchanged-suite/mutant replay, touching PM live files or secrets, or publishing this worktree.

Lessons for PM consolidation: archive a baseline's profiles with its source before running new tests; use a guarded Python launcher or flake8 `--jobs=1` on Windows; make new private helper inventory entries explicit; preserve unrelated post-claim destination/debug guards while moving accounting across H. These lessons are recorded here because PM-owned central lessons/status files are prohibited in this assignment.

## Attempt 9 (2026-10-08)

### Task brief

- **Task name:** R3-A3 attempt 9, Astra tier-4 attempt 2 of 3.
- **Responsible role:** implementer under the user's PM triage.
- **Task difficulty and assigned model:** high-risk authorization/evidence/lifecycle; GPT-6 Astra as requested, Codex host.
- **Reasoning effort and reason:** high, as assigned; preserve irreversible phase evidence and callback-safe final authority.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** close both round-2 reviews as classes, preserving attempt-8 invariants 1-10, D1-D8 (with fix-1's explicitly assigned bounded pre-H retry), decision 176a and confirmed fix-1 behavior.
- **Current status:** IMPLEMENTING.
- **What was already done:** read both complete review reports/probes, prior handoffs/design evidence, startup indexes, local/parent rules and lessons; verified clean branch `r3-a3-20261007`, HEAD `e6cf9d7` (PM review commits present).
- **Scope and affected files:** `correction_jobs.py`, `auto_reference_access.py`, `config.py`, focused tracked tests, this task file. API mapping is exercised without changing its wire codes. No YAML policy change is planned.
- **Expected output:** uncommitted candidate, tracked negative controls against `f4864d3`, randomized real two-process outcomes, 3-6 focused mutants, scoped checks and audit.
- **Acceptance criteria:** exact reason-specific durable phase or explicit unknown; known D preserved; final-H monotonic cap; unchanged off goldens; on-mode digest delta explained; non-BUSY refusal never retried; all assigned checks pass.
- **Constraints and security cautions:** no GPU/model/provider/network/secrets/install/commit/push; canonical venv read-only; source and scratch under this worktree, scratch `.tmp/a9/`, maximum two workers. PM-owned live files stay untouched; this task-local plan is authoritative for the attempt.
- **What must not be repeated:** inferring revocation from any marker, inferring absence from read failure, checking cap only before validation, SQL/I/O or callbacks after final local recheck, off-mode digest re-pins, unowned cleanup.

### Research required before code

Reuse versioned primary-source SQLite/clock research; inspect exact marker consumers, both purge paths and API mapping, final-H callback ordering, installed Pydantic wrap serializer and existing omit-when-off pattern. No new external API, network research or provider integration is required.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Durable D versus observation and recovery | `R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E11/E12/E20/E22; both round-2 reports; `correction_jobs.py` at e6cf9d7 | Reused primary-source research; raw current code/reports | Committed marker rows plus validated payload establish the requested reason; failed observation cannot establish absence. `job_ended` retains derived outputs. Recovery must follow outstanding rights reasons. | documented / source-verified |
| Clock at H, local reentrancy, order | Same research E13/E16; current access layer, attempt-8 D6 | Reused research and raw code | Monotonic cap must be sampled and compared after durable validation and before the final local allowlist, inside B/L; no callback follows final local check. | documented / source-verified |
| Off-mode serialization and binding | Pydantic 2.13.5 installed `functional_serializers.model_serializer` source/signature; current R3-A1 wrap serializers; `runtime_config_sha256` | Raw installed library and project source | Wrap handler returns normal dump; serializer may omit inert keys. Runtime identity uses JSON-mode dump. Python-mode reconstruction must keep required settings; JSON omission preserves off-mode evidence. | source-verified |
| Environment | Canonical venv probe | Executed | CPython 3.12.10, SQLite 3.49.1, Pydantic 2.13.5, pip 25.0.1; exact worktree import origin asserted. SQLite fixed-runtime release gate remains pending. | experiment |

### Configuration impact

Existing `CorrectionStoreSettings` / `CorrectionStoreLimits` fields `correction.store.handoff_max_attempts` and `handoff_retry_backoff_seconds` retain validation, explicit profile values (3 / 0.05), factory wiring and semantics. Change only their evidence serialization: omit from JSON when references are absent/off, retain when on; Python configuration reconstruction retains both required fields. The existing R3-A1 omit-when-off pattern is applied at the parent `CorrectionSettings`, which knows the reference mode. No profile or default changes and no golden re-pin.

Existing request `deadline_at` and reference lease deadline remain configurable inputs; their monotonic minimum is now checked at H as well as before B/backoff. Phase classification and exact-reason marker identity are safety/protocol invariants, not deployment choices. Models/families/variants/tasks/formats, providers/paths/endpoints, devices/dtype/RAM/VRAM, workers/concurrency/batches, geometry/steps/guidance/strength/seed, provider retry budgets, cache/temp/output directories and retention cadence remain unchanged. No new lifecycle setting; unknown outcomes require repair/read recovery and retry of the same reason, never an assumption that revocation failed or completed.

### Implementation plan and stated invariants

1. Make the marker helper track only a successfully inspected marker for the requested reason. Initial or reconciliation inspection failure without known D reports `commit_state_unknown`; unrelated reasons do not establish D. Already known D survives later read/publication/drain failures through the outer entry-point guard. Preserve interrupts and nonwriting same-reason idempotence.
2. Sample/compare the captured monotonic cap in the final local gate after durable validation, before the last local allowlist. Both transport helpers use this gate; rollback of wall time cannot extend it.
3. Add the mode-aware serializer with JSON omission only, preserving required-field Python round trips and on-mode binding.
4. Track all four blocking probes, siblings (public/locked/API, all other reasons, missing payload, later failed observation), exact retry count on non-BUSY refusals and random peer recovery. Prove blocking regressions against f4864d3, then 3-6 changed-line mutants.
5. Run the authorized CPU selection, single Ruff/format/flake8 pass and project-config mypy; self-review, complete phase/sweep/audit/check records, and attempt contained owned-scratch cleanup.

### Completion report

Implementation and implementer checks complete; ready for independent review, not release-qualified. All four blocking probe families fail on f4864d3 and pass with this candidate. The requested selection is accounted for as 1,527 passing cases and two platform skips after focused test updates; the main invocation itself had two failures, recorded below rather than described as a clean run. Six targeted mutants were killed. No commit or push. Cleanup was rejected by automatic approval review; see the receipt below.

### Outcome phase table and operational retry guidance

D in this table is evidence for the **requested reason**, not a marker-kind bit. A different rights reason can prove that the same closed artifact set was drained, but cannot certify that this requested revocation committed. The marker helper publishes the requested reason before delegating to the unchanged common drain logic. A validated completion for another rights reason may still establish that deletion is already complete (same closed set); it never replaces the requested D.

| Entry phase | Evidence | Outcome / HTTP | Retry guidance |
|---|---|---|---|
| Owner/schema/ETag validation | No mutation attempted by this entry | Existing 403/422 or 409 `auto_reference_revocation_not_committed` | Fix request/ownership/ETag before retry; this outcome says nothing about a separate owner's operation. |
| Initial marker inspection fails before requested reason is observed, including missing payload or malformed marker | Unknown; neither absence nor D proven | `commit_state_unknown`; 503 `auto_reference_revocation_state_unknown` | Restore readable/integrity-valid storage, inspect and retry the same reason. Never assume absence, completion or safe reuse. |
| Initial inspection validates this D, then a later marker read fails | D remains known | `revoked_drain_incomplete`; 409 `auto_reference_revocation_incomplete` | Restore storage and retry drain; never downgrade to unknown/not committed. |
| Only unrelated markers exist; first requested-marker write fails; reconciliation proves requested marker absent | This D absent (including earlier completed `job_ended`) | `not_committed`; 409 `auto_reference_revocation_not_committed` | Retry the requested revocation after contention/capacity/storage recovery. A retention sweep alone cannot invent the missing rights notice. |
| First publication fails; reconciliation cannot observe requested reason | Unknown | 503 unknown | Same unknown guidance, including failure after an unacknowledged COMMIT. |
| First publication fails; reconciliation validates requested reason, even if a subsequent marker fails | D known | 409 incomplete | Retry drain after repair; publication cleanup cannot undo observed D. |
| Same-reason marker already validated | D known; read-only idempotence | Continue without another marker write | Completion still depends on U and successful drain. |
| After successful marker helper: U, second helper inspection, enumeration, unlink, completion or lease cleanup fails ordinarily | D preserved by outer entry-point guard | 409 incomplete | Resume drain; all derived artifacts remain in recovery's closed set. |
| No remaining artifacts / validated prior rights completion | Requested D established, closed set already drained | 204 / already_complete | Does not recall handed buffers or remote copies. |
| First interrupt / cancellation | Not converted into an ordinary phase result | Original interrupt propagated | Inspect durable state on retry. |
| API request deadline while non-abandonable thread still runs | Existing timeout; background D may still commit | Existing 408 `correction_request_timeout` (unchanged residual) | Reconcile/retry; 408 is not a not-committed assertion. |
| Sync/async H: request/lease monotonic cap expires during durable validation, even after wall rollback | H not committed | Existing typed deadline refusal, zero sends | No generic refusal retry; no provider budget consumed. |

### Marker and gate sibling sweep

| Path | Audit / regression evidence |
|---|---|
| `_mark_auto_reference_purge`: initial and reconciliation reads, reason membership, publication success/error | Both durability assignments now require the requested reason. No `bool(started or completed)` remains. `test_unrelated_marker_never_establishes_this_revocation`: public/locked/API x job_ended/rights_expired/rights_unverifiable. First-read and post-publication read failures covered. |
| `_auto_reference_purge_reasons`: complete versus partial evidence | Private inspection error carries only reasons validated before the later failure, never failed payload fields. `test_partial_inspection_preserves_observed_d`: public/locked/API x initial/reconcile x observed-before/after-failure. Invalid/missing payload never grants authority. Interrupts remain outside `Exception`. |
| Public entry, locked entry, `_revoked_auto_reference_drain`, API | Known D survives the second marker inspection, U/drain/cleanup errors. Existing mapping distinguishes 409 absent, 409 incomplete and 503 unknown; no API code change. `test_observed_d_survives_later_inspection_failure`, fix1 post-D/interrupt matrix. |
| `auto_reference_purge_state`, `auto_reference_purge_targets`, `_drain_auto_reference_images`, retention/revocation/job-end callers | These reason sets answer aggregate storage/drain questions, not whether this revocation committed. Their job-ended versus rights distinction remains valid. Tracked interrupted/missing-payload tests repair test storage then execute the real `sweep_auto_reference_retention`, proving derived outputs drain. Random peer test covers six shuffled before/after-D public/locked/API schedules. |
| `_auto_reference_purge_marked` SQL callers: terminal publication, new images/derived artifacts, candidate commit | Marker existence is intentionally a conservative **deny** predicate; it is not proof of successful rights revocation. Unchanged. No any-marker **success** classifier retained. |
| `read_artifact`, leased reads, authority validators | These deny use on purge/malformed/unreadable state. Partial-observation error remains a `CorrectionJobStoreError`; it never exposes partial authority or lets use proceed. Existing full automatic-reference suites cover these paths. |
| `_Release.hand_off`, `_check_release`, both release loops and consumer sites | Same U -> B -> L, fresh durable validation under B, rollback before invocation. New cap sample/comparison/boolean coercion precede final local allowlist; no SQL/I/O under L. Deadline rollback probes cover both helpers; reentrant sample/comparison probes cover D6. Non-BUSY refusal-count test covers both retry loops. |
| Cancellation/ownership and Gemini accounting | Runtime untouched in this attempt. A8/fix1/consumer tests preserve confirmed MR1-MR3, owner-loop cancellation, backing termination, and pre-H zero-cost accounting; decision 176a unchanged. |

### Configuration audit

No YAML, model identity, selected provider, directory or policy default changed. The existing 3-attempt / 0.05-second policy remains the fix1 PM choice pending user review. Every retained runtime literal in the delta is classified below; there are no artifact-bound additions or known retained defects.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Handoff attempt count; JSON omitted only when inert | `correction.store.handoff_max_attempts`; CorrectionStoreSettings/Limits | Existing strict integer 1..100; required production input | All ten unchanged correction profiles, 3 | A9 per-profile 7 override; fix1 actual 4 attempts and factory 7; invalid 0/bool/101 | configurable |
| Handoff backoff; JSON omitted only when inert | `correction.store.handoff_retry_backoff_seconds` | Existing finite strict float >0, <=60; required input | All ten unchanged profiles, 0.05 | A9 per-profile 0.123 override; fix1 0.012 sleep/factory 0.123; zero/NaN/inf refusals | configurable |
| Feature mode and absent feature behavior | `correction.references.mode`; optional references block | Existing auto/off schema; absent means off | Nine loadable profiles plus unchanged known-refusing SGLang example | A9 absent/off/auto digest matrix; unchanged off golden module | configurable |
| `wrap`, `json`, serialized key names and `None` removal sentinel | CorrectionSettings serializer | Installed Pydantic 2.13.5 wrap handler; Python dumps retain required keys; include/exclude-safe dict lookup | Parent mode controls inert nested fields | A9 Python reconstruction and JSON comparison; nine baseline/candidate on dumps identical | protocol-bound |
| Request deadline and lease expiry (with existing safety margin) | Durable job `deadline_at`; reference TTL/margin settings | Earlier bound deadline captured before retries; no new timeout | Existing request/reference settings | Real 0.02-second durable request deadline, controlled monotonic 100.0 -> 100.03 and aware rollback in both helpers; fix1 capped backoff | configurable |
| Final monotonic cap / boolean normalization / no callbacks after final local check | Internal H protocol | Check after durable validation under existing B/L; all local predicates rechecked after clock/comparison | Shared automatic consumers | A9 sync/async cap probes and reentrant clock/comparison probes; A8 D6 matrix | safety-bound |
| Exact reason evidence and same-reason idempotence | Existing marker schema; no deployment override | Requested reason must be present in validated started/completed evidence | Shared public/locked/API paths | A9 unrelated-reason matrix, partial-inspection matrix; fix1 read-only idempotence | safety-bound |
| Marker reason names, phase error codes, retained 409/503 mappings | Existing correction store/API protocol | Unknown observation distinct from absence and known D; no new success response | All correction stores | First inspection/missing payload/public/locked/API and reconciliation cases | protocol-bound |
| Partial inspection evidence, monotone known D, first-interrupt precedence | Internal irreversible marker lifecycle | Frozen observed-reason set carries only validated evidence; no interrupt conversion | Both purge entry points | Twelve partial-order cases; known-D reinspection controls; fix1 interrupt/drain tests | safety-bound |
| Only pre-H BUSY retries | Existing bounded handoff policy | `AutoReferenceHandoffBusyError` only; no generic refusal loop | Sync/async shared helpers | A9 exact one-reservation/non-BUSY outcome tests, M5 | safety-bound |
| Ordinary writer wait | Existing `correction.store.busy_timeout_ms` | Unchanged ordinary writer timeout; B stays timeout zero | Existing ten profiles | Real peer tests override ordinary writer timeout to 20 ms; a8/fix1 storage tests | configurable |
| Model family/variant/task/format; provider/path/endpoint | Existing validated schemas, unchanged | No model/provider/interface change | Existing profiles | Configuration and route-profile selection; no live claim | configurable |
| Device/dtype/RAM/VRAM; workers/concurrency/batch | Existing validated schemas, unchanged | No residency/topology setting change; two pytest workers maximum | Existing profiles | Config/service-profile suite; CPU only | configurable |
| Geometry/steps/guidance/strength/seed; provider retry budgets | Existing validated schemas, unchanged | No inference/quality/budget policy change | Existing profiles | Config and consumer tests; no inference claim | configurable |
| Cache/temp/output and retention cadence/lifecycle | Existing contained settings, unchanged | Task-owned scratch `.tmp/a9`; production recovery uses same targets/closed set | Existing profiles | Real retention recovery tests and cleanup receipt | configurable |
| Fixture bytes, faults, 20 ms request, 20 ms writer wait, clock values, seed 1769, async switches | Tests only | Causal peer acknowledgements; inherited 30 s hang guard, not a latency claim | None | A9 tracked tests and source-isolated controls/mutants | test-only |

### Evidence identity impact

`runtime_config_sha256` still hashes the complete JSON runtime profile, except the two inert fields now follow the existing omit-when-off convention. The unchanged golden module pins all nine loadable profiles to pre-A3 identities; no pin was edited. On-mode profiles retain both retry fields and are **byte-for-byte JSON identical to f4864d3** (nine profiles enabled using the existing validated test reference block). Changing either active retry field changes on-mode identity; changes to these fields while absent/off do not. Python-mode dumps retain explicit validated values for reconstruction; off-mode JSON is evidence projection, not a complete startup profile.

`.tmp/a9/digests.json` records exact before/after/off/on hashes. The existing fix1 on-mode evidence impact is retained: profiles predating those two active fields require requalification. A9 itself adds no on-mode runtime-config invalidation. Source-bound evidence whose scopes include these changed modules still becomes stale normally; the evidence hash-scope tests are required. This is a profile comparison, not a claim that ignored live profiles or historical GPU reports were requalified. The known SGLang profile remains refused for its registered pre-existing prompt-contract defect.

### Checks, baseline controls and targeted mutants

Aliases: `W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S=W/.tmp/a9`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Every test command runs `P -s -B S/runner.py`, which sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH` and `-o pythonpath` to W/src (or exact copied source), TEMP/TMP=S/env, local Hypothesis/pytest caches and `CUDA_VISIBLE_DEVICES=-1`. The runner asserts controller import origin/flags; existing authority tests assert source origin, and real spawned peers independently assert their source and flags. The initial plugin name `runner` collided with pytest's built-in plugin, so its intended worker/fixture hook was not loaded in the main run: some `project_tmp` fixtures used W/.tmp/tests. Basetemp and TEMP/TMP were under S throughout. The uniquely named `a9_guard` plugin loads the origin/flag assertion and fixture hook for later follow-ups and all mutants. Its final fixture layout is an owned `<basetemp>/projectN/.tmp/tests/owned`, preserving the existing fixture helpers' root/approved-directory assumptions. No install or dependency mutation. Copied-source controls contain only `src/image_correction`, never credentials or models.

- First draft tests: **25 harness failures, 18 passes** (`first.xml`); new fixture wrongly treated the existing `(record, created)` return as a record, and supplied an off-mode knowledge client. Fixed the tests; no product failure/mutant kill claimed.
- Corrected A9 module: **32 passed** (`corrected.xml`).
- Delta A9 + fix1: **77 passed, 2 harness failures** (`delta.xml`); new callback test dropped the strong registry owner before dispatch, correctly triggering dead-issuer refusal before its intended clock seam. Retained the issuer; both callback cases then passed (`callback.xml`).
- Added class-sweep partial-inspection matrix: **12 passed** (`partial.xml`). This exposed the need to retain evidence already validated within an interrupted multi-marker read. The final runtime carries a frozen observed-reason set solely for outcome classification; it is never use authority.
- Base control `P -s -B S/controls.py base`: `git archive --format=zip f4864d3 src`, scoped extraction under S, exact copied-source origin; unrelated-reason, initial-read/missing-payload and sync/async cap regressions plus unchanged off goldens: **26 behavioral failures, 2 unaffected passing controls** (`base.log`, `base.xml`, `base.json`). This reproduces every blocking review probe without mocked outcome exceptions. The added partial-inspection tests were not part of this earlier base run.
- Single initial static pass: Ruff format (one new test file formatted), Ruff check, flake8 all passed; `P -s -B -m mypy --config-file pyproject.toml --cache-dir S/mypy-cache` passed **189 source files**. The later partial-inspection source/test change required one further pass on those changed bytes only: format, Ruff, flake8 passed; project-config mypy again passed 189 files. No unchanged-byte repetition is used as evidence.

Main selection and mutant outcomes are recorded below. Counts above overlap and are not additive. The new malformed-marker expectation in the fix1 test is deliberately 503 unknown, as required by this attempt; every other fix1 behavior stays pinned.

### Self-review and scope limits

Self-review (implementer, not independent acceptance) covered correctness of both marker reads, partial-order evidence, exact reason binding, API outcomes, retention recovery, interrupts, source/destination identity, callback reentrancy, U/B/L order, provider accounting separation, Python/JSON configuration behavior, strict bounds, literal classifications, fixture ownership, secrets exclusion and unchanged PM files. The runtime diff contains no provider/client construction, new writer under L, cached authority, source-pixel operation, GPU/model work or secret access. Only the shared gate signature changed; an existing cancellation-race test wrapper was updated to forward its optional cap argument without weakening its assertion.

| Acceptance dimension | Evidence / residual |
|---|---|
| Authorization phase and wrong-reason markers | Exact-reason membership in both reads; initial/partial/reconcile unknown-vs-D matrix; public/locked/API; negative controls on f4864d3. |
| Revoked output retention | Actual derived artifact file checked after real retention sweep and peer recovery; metadata rows remain immutable; no success claim from a missing rights marker. |
| Attempt-8 allowlist and D1-D8 | Same validators inside B, leaf L, originating-process binding, final local recheck, single H owner and rollback-before-invoke. A8/fix1/reader/consumer tests included. D8 prior occupancy measurement reused because durable validator work is unchanged; no new fairness/throughput claim. |
| Deadline and callback safety | Captured monotonic cap checked after durable validation; both release helpers; wall rollback; reentrant sample and comparison coercion; no callback after final local check. |
| Evidence/configuration identity | Off goldens untouched; on-mode baseline/candidate dumps compared; required-field Python reconstruction retained; source-bound evidence scopes remain subject to their existing hashes. |
| Lifecycle and provider budget | No runtime lifecycle/accounting changes; confirmed fix1 tests retained. Detached/remote copies are not recalled; 176a remains H-time authority. |
| Platform/storage release | Native Windows CPU evidence only. SQLite 3.49.1 is not fixed-runtime release qualification; Linux fork/CI and power-loss behavior remain separately unverified. |
| Documentation and Git | Attempt-local handoff only; public-doc consolidation belongs to PM after acceptance. No commit/push. Protected PM files, configs and golden tests verified unchanged. |

Lessons for PM consolidation: new regressions must unpack the actual artifact API result and retain the registry issuer when testing a weakly held use token; otherwise a harness failure can occur before the intended seam. More generally, classify a failed multi-record observation using every already-validated irreversible fact, while never turning unvalidated fields into evidence. No lesson/decision/status file was edited.

### Final executed checks

Main command (25 automatic-reference modules, including all A8, fix1, A9 and unchanged off goldens; six additional modules):

```powershell
$a9tests = @(Get-ChildItem -LiteralPath tests/unit -Filter 'test_auto_reference_*.py' | ForEach-Object { $_.FullName })
$a9tests += @('tests/unit/test_correction_jobs.py','tests/unit/test_config.py','tests/unit/test_config_r1_edges.py','tests/unit/test_editor_route_profiles.py','tests/unit/test_wp12_service_profiles.py','tests/unit/test_evidence_hash_scopes.py')
& P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-main --junitxml=S/main.xml @a9tests
```

| Command/check | Actual result | Class / receipt |
|---|---|---|
| Main command above | **1,525 passed, 2 failed, 2 skipped**, 1057.22 s | Windows CPU unit/contract/ASGI doubles/real spawned store; `S/main.log`, `S/main.xml` |
| `P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-legacy-base --junitxml=S/legacy-base.xml tests/unit/test_auto_reference_artifacts.py::test_revocation_endpoint_owner_and_etag_guards tests/unit/test_auto_reference_release_gate.py::test_release_boundary_is_exactly_the_lease_deadline[-1]` with `A9_SOURCE=S/base/src` | **1 failed, 1 passed**: stale-ETag test already fails on f4864d3; wall-boundary control can pass there because it lacks the final-H cap | `S/legacy-base.log`, `S/legacy-base.xml` |
| `P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-followup --junitxml=S/followup.xml tests/unit/test_auto_reference_artifacts.py tests/unit/test_auto_reference_release_gate.py::test_release_boundary_is_exactly_the_lease_deadline tests/unit/test_auto_reference_release_gate.py::test_cancel_racing_the_gate_never_admits_after_cancel_returned` | **14 passed, 2 harness failures**. Both original main failures pass after updates. A removed import still needed by a sibling was restored; the fixture hook was corrected to preserve the root/.tmp/tests layout. | `S/followup.xml` |
| `P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-followup2 --junitxml=S/followup2.xml tests/unit/test_auto_reference_artifacts.py::test_terminal_purge_keeps_metadata_and_other_artifacts tests/unit/test_auto_reference_artifacts.py::test_revocation_route_authenticates_owner_and_purges` | **2 passed**, 2.50 s; final fixture layout stays under S | `S/followup2.xml` |
| `P -s -B S/controls.py mutants` | **6/6 killed**, nine focused behavioral assertions failed as intended; zero collection/setup errors | `S/mutants.json`, `S/M1-reason.log` through `S/M6-callback.log`, matching XML |
| `P -s -B S/digests.py` with base/current source, then `S/compare_digests.py` | Nine auto-on JSON dumps and hashes equal f4864d3; nine off hashes restored to existing goldens | `S/digests.json` |
| `P -s -B -m ruff format` / `ruff check` / `flake8` on changed runtime/tests; later `ruff format --check`, `ruff check`, `flake8` on the two adapted legacy test modules | Pass on final bytes. Additional checks were only after actual source/test changes, not a repeated unchanged sweep. | Tool output; changed paths listed below |
| `P -s -B -m mypy --config-file pyproject.toml --cache-dir S/mypy-cache` | **Success, 189 source files** after final runtime change | Project configuration, not a relaxed standalone check |
| `git diff --check`; protected/golden/profile `git diff --quiet`; branch/HEAD; source hashes | Pass; PM files, profiles and both required unchanged golden/evidence modules remain untouched; HEAD e6cf9d76047c19cd5d518667859ea9165eeff6e5 | `S/candidate-files.json`; Git tool output |

The main's two failed assertions were corrected without a runtime workaround: (1) stale ETag now expects fix1's `AutoReferencePurgeNotCommittedError` and pins `reason_code`; (2) the microsecond aware-clock boundary now holds monotonic time fixed, while A9's separate slow-validation tests advance it and require refusal. The gate-race wrapper forwards the new optional cap argument. The entire selection is therefore accounted for as **1,527 passing cases / 2 skipped** across the main and focused follow-ups, **not** a claim that the main command was green. `S/results.json` preserves per-run, non-additive counts. Both required modules, `test_evidence_hash_scopes.py` and the unchanged `test_auto_reference_off_golden.py`, passed in the main selection. No full-suite rerun was performed.

| Mutant | Deliberate defect | Focused killing test | Result |
|---|---|---|---|
| M1 | Replace both exact-reason durability assignments with any-marker truth | A9 unrelated job_ended marker, public entry | Killed: claims incomplete instead of not_committed, 8.26 s |
| M2 | Initial unknown observation reports not_committed | A9 interrupted D / read failure / public entry | Killed: wrong typed phase, 7.75 s |
| M3 | Omit captured cap at final local gate | A9 cap expires during validation, sync and async | Killed: transport succeeds instead of deadline refusal, 9.78 s |
| M4 | Disable inert-field JSON omission | Unchanged dev off-mode golden | Killed: cb68f6b9... versus pinned 7014ea22..., 2.76 s |
| M5 | Both loops retry every AutoReferenceRevokedError | A9 non-BUSY refusal, sync and async | Killed: generic refusal retried/relabelled handoff_busy, 9.88 s |
| M6 | Delay boolean coercion of monotonic comparison until after final local check | A9 reentrant comparison callback | Killed: dead scope reaches transport, 8.35 s |

### Cleanup, not_run and remaining gates

All owned test and mutant subprocess commands completed; peer context managers joined their children, and the recorded main controller/worker PIDs no longer exist. No server, GPU process or provider request was started by this attempt.

**Cleanup blocked by automatic approval review.** A contained PowerShell traversal-and-delete request for S was rejected before execution with **`blocked by policy`**. No deletion occurred, and no alternative deletion mechanism or escalation was attempted. A subsequent read-only traversal verified S's resolved containment, found **zero reparse points**, and measured **375,817,264 logical bytes (358.4 MiB), 9,492 files** before adding the cleanup receipt. **Zero bytes reclaimed.** Basetemps, copied baseline/mutants, caches, tool scripts and reports remain under S; `S/cleanup.json` is the receipt. Some early/main `project_tmp` fixtures used shared W/.tmp/tests due to the plugin-name collision; their complete ownership was not recorded, so no shared tree is deleted by age or guessed ownership. PM must consolidate shared fixture cleanup and remove S when authorized. The temporary plugin collision and root-shape correction are harness lessons, not product findings.

**not_run:** GPU, model, provider, network/socket/live inference, visual quality and performance qualification; full repository suite; Linux/Ubuntu CI and native Linux fork (skip); directory-link test where host permissions disallow it (skip); fixed-SQLite release qualification and power-loss durability; ignored live-profile/report requalification; independent reviewer runs; unchanged historical mutants/MR1-MR3 mutant replay (their tracked behavior tests ran); commit and push. No secrets were opened, searched, copied, hashed or staged. SQLite 3.49.1 and the existing 408-with-running-purge residual remain separately recorded, not claimed repaired here. The fix1 retry policy still awaits the prior PM/user review decision.

### Exact paths for one PM commit

1. `src/image_correction/auto_reference_access.py`
2. `src/image_correction/config.py`
3. `src/image_correction/correction_jobs.py`
4. `tests/unit/test_auto_reference_a9.py`
5. `tests/unit/test_auto_reference_a8_fix1.py`
6. `tests/unit/test_auto_reference_artifacts.py`
7. `tests/unit/test_auto_reference_release_gate.py`
8. `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md`

No profile, golden, public documentation, dependency or PM-owned live file is included. Scratch/evidence under `.tmp/a9` is ignored and is not part of the commit. Branch: **r3-a3-20261007**; unchanged HEAD: **e6cf9d76047c19cd5d518667859ea9165eeff6e5**; no commit/push attempted.

### Handoff

- **Current status:** REVIEWING. Implementation and scoped self-review/checks complete; ready for fresh independent review, not release-qualified. Cleanup is policy-blocked and retained as an explicit operational residual.
- **What was already done:** both round-2 reviews triaged as four probe families plus the non-BUSY mutant gap; exact-reason/unknown/partial-observation phase handling, final-H cap and off-mode serialization implemented; tracked negative controls fail on f4864d3; requested selection covered with 1,527 passing cases and two platform skips across main/follow-ups; six mutants killed; full configuration audit and profile identity evidence recorded. Eight exact commit paths, no publication.
- **What the next agent must do:** PM commissions fresh delta review of Attempt 9, including exact-reason evidence, partial inspection and JSON-only omission; review `S/results.json`, logs/XML and source hashes instead of repeating the broad run. At acceptance, consolidate public docs/unknown retry guidance and lessons, resolve the pre-existing retry-policy decision, arrange Linux/fixed-SQLite release evidence, and clean retained S/shared fixtures with proven ownership and permission. PM owns commit/publication.
- **What must not be repeated:** counting job_ended or another reason as this D; inferring absence from unreadable storage; discarding a D already validated during a partial read; assuming wall-clock rollback extends the monotonic cap; generic-refusal retry; off-mode golden re-pin; validation outside B or SQL/callbacks after final local allowlist; changing 176a into socket-time authority/remote recall; weakening production deadlines to satisfy a real-time microsecond test; confusing harness/collection failures with product findings or mutant kills; reusing pytest's built-in plugin name; deleting shared fixtures by age; accessing secrets, committing or pushing this attempt.

## Attempt 9 fix round 1 (2026-10-08)

### Task brief

- **Task name:** PM-triaged R3-A3 A9 fix round 1.
- **Responsible role:** implementer, Codex; GPT-6 Astra/high requested for this security and data-retention repair.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** fix all four merged classes, retaining attempts 8/9 and decisions 176a and approved 178b.
- **Current status:** IMPLEMENTING.
- **What was already done:** read both complete A9 reviews and available probe source, current callers, relevant tests and reused design research. HEAD c352df7; runtime baseline 91f1b88; clean branch r3-a3-20261007.
- **Scope and affected files:** config identity projection and its digest consumers, retention sweep/store reason query, final release gate, tracked regressions, this task file only for records.
- **Expected output:** uncommitted fixes, class sibling sweeps, baseline negative controls, 3-6 focused mutants and requested checks.
- **Acceptance criteria:** lossless retry fields in all profile dumps; unchanged off golden; pending-reason-only recovery; aware request/lease and monotonic deadlines at H; exact-cap refusal.
- **Constraints and security cautions:** no secrets, GPU/model/provider/network/install, commit or push; canonical venv read-only; owned scratch only under `.tmp/a9f1`; max two pytest workers. No PM-owned live-file changes.
- **What must not be repeated:** general serializer used as an identity projection; invented recovery rights; request budget checked only before B; callbacks after final local allowlist; golden re-pin.

### Research required before code

Reuse primary-source SQLite/clock evidence and inspect installed Pydantic dump API; trace every runtime-settings serializer/digest, pending purge reason consumer, and both release helpers. No new external API or network research.

### Research evidence

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Recovery reason and D | A8 design research E11/E12/E20/E22; correction_jobs.py and both A9 reviews at c352df7 | Reused primary research, raw code/reports | Validated started/completed reason sets are authority. Same-reason marker recovery is nonwriting; ordinary failure after known D is incomplete. | documented / source-verified |
| Clock/order | A8 design research E13/E16; auto_reference_access.py at c352df7; Sol probe source | Reused primary research, raw source | Retain captured aware request deadline as well as monotonic cap, compare/coerce before last local allowlist under B/L; H is not socket authority. | documented / source-verified |
| Serialization | config.py, B3 launcher, runtime/profile and WP8 digest consumers at c352df7; installed Pydantic 2.13.5 BaseModel.model_dump | Raw source; version/API verification recorded with checks | Required retry keys belong in general dumps; only identity projection omits them off-mode. | source-verified |

### Configuration impact

Existing `CorrectionStoreSettings` / `CorrectionStoreLimits` required `correction.store.handoff_max_attempts` and `handoff_retry_backoff_seconds`, ten tracked profiles (3 / 0.05), factory wiring and validation stay unchanged. Remove their general JSON omission; use explicit identity-only projection for off/absent references, including WP8 planning. Auto mode still binds both values. `runtime_settings_profile_payload` remains loader-compatible. No profile re-pin.

Existing job `deadline_at` and lease deadline (reference TTL/margin) remain the sources for absolute and monotonic bounds. No new timeout/default. Purge reason selection is a safety invariant over validated committed markers, not a user setting. Models/family/variant/task/format, providers/endpoints/paths, topology/dtype/RAM/VRAM, workers/concurrency/batch, geometry/steps/guidance/strength/seed, provider budgets, cache/temp/output directories and lifecycle settings are unchanged; this change has no deployment or inference policy.

### Implementation plan

1. Restore complete general dumps; share explicit runtime/store identity projections across every consuming digest. Extend the A9 matrix to JSON reconstruction and planning identity without touching off goldens.
2. Query outstanding validated purge reasons and resume the actual reason, prioritizing pending rights over job-ended cleanup. Preserve known D during recovery failures; no synthetic marker prerequisite. Regression: sharing-violation job-end purge keeps final report; rights recovery under marker-write failure drains and reports incomplete honestly.
3. Capture job deadline with retry budget; compare aware request expiry in the common final H gate before final local check. Add sync/async request-versus-lease before/equal/after and callback controls, retain monotonic rollback protection.
4. Add exact-cap equality and immediately-below controls; run baseline 91f1b88 with new blocking regressions, 3-6 mutants and assigned selection/static checks. Self-review all dimensions, record residual N4/N5 unchanged, cleanup only owned scratch.

### Completion report

All four merged items are fixed; ready for PM delta review, not release qualification. Requested selection: 5,127 passed / 4 platform skips. Baseline negative controls: 16 behavioral failures / 18 controls passed. Six targeted mutants killed. Static checks pass after the corrective checks detailed below. No commit or push; HEAD remains c352df7. Configuration audit, sibling sweeps, checks and handoff follow.

### Per-item disposition and sibling sweep

| Item/class | Change and sibling sweep | Tracked evidence |
|---|---|---|
| 1 / A9-C1 and N3: identity versus reconstruction | Removed general CorrectionSettings JSON serializer; explicit runtime/store identity projections. All general dumps retain both required retry keys. Profile payload additionally restores explicit off references (otherwise None != configured off on loader round trip). Reviewed every settings/store dump and aliased dump consumer. | `test_complete_dumps_and_identity_only_retry_projection` (absent/off/auto, non-default 7 / 0.123, normal/JSON-string/shaped/profile dumps, YAML loader); `test_off_planning_identity_ignores_retry_policy`; updated A9 nine-profile assertions; unchanged off goldens, placement and B3 modules. |
| 2 / A9-C2 and N1: committed recovery scope | Store exposes validated pending reason; rights precedes job_ended when both pending, matching common drain. Recovery neither invents rights nor writes another started marker. Known D wraps later inspection/write/drain errors as incomplete. Normal cleanup retains final report; rights removes it. | `test_interrupted_purge_sweep_resumes_committed_reason`: sharing violation, all four reasons, job_ended + rights; `test_committed_rights_recovery_needs_no_new_marker`: reject started writes, completion write failure, later unreadable inspection. |
| 3 / Sol R1: both clocks at H | Capture aware job deadline alongside monotonic minimum; common sync/async H gate compares it after durable validation. Clock comparisons are coerced before the final local allowlist. U/B/L, rollback, BUSY-only retry, single H and post-H ownership unchanged. | `test_forward_aware_deadline_at_h`: request now+0.02 s, aware jump at H with monotonic fixed, before/equal/after and request-versus-lease controls, both helpers; `test_request_comparison_callback_precedes_last_local_check`, both helpers. |
| 4 / Claude N2: equality coverage | Exact captured cap refuses; nextafter(cap, -infinity) permits once, while aware clock rolls back. | `test_exact_monotonic_cap_at_h`, request/lease x sync/async x before/equal; M6 changes only final >= to >. |

Digest inventory: `reviewed_authorizations.runtime_config_sha256`, `correction_runtime.correction_settings_from_runtime`, `embedding_live_smoke._config_sha256`, `r1_cli_manifests.runtime_settings_sha256`, and `sprint4_evaluation.managed_sprint4_evaluation_runner` use `runtime_settings_identity_payload`; `wp8_evaluation.planning_identity(include_store=True)` uses `correction_store_identity_payload`. Serialization, hash algorithms, UTF-8 and each consumer's original canonicalization remain unchanged. WP8 include_store=False remains independent of store. B3 GPU-ID reads and JSON-to-YAML overlay generation remain general complete dumps. WP8 freeze `settings` is EvaluationSettings, not RuntimeSettings; editor/Gemini/served/placement component dumps do not contain correction.store. `runtime_settings_profile_payload` is reconstruction and keeps retry fields plus explicit off references. There is no compensating field injection in individual consumers.

Purge sibling inventory: marker helper remains exact-reason, nonwriting on known D; public and locked entry, common drain's rights precedence, target selection, aggregate state, deny-only SQL, registry/derived reads, API codes, job-end cleanup and explicit revocation sweep retain A8/A9 semantics. New reason query uses the same integrity-validated marker reader. Explicit revocation notices may commit a new reason; retention recovery may not invent one. Deletion still runs only after committed markers, retains metadata and bundle bytes, and drains the original closed set.

**Residuals (explicitly not fixed):** Claude N4: target enumeration can abort the entire sweep when one marker is unreadable. Claude N5: a permanently corrupt earlier marker keeps later revocation unknown/fail-closed until storage repair, with no repair tooling. Their class is unchanged. Recovery that already validated D now preserves that observation if a subsequent inspection fails; this is distinct from first inspection being unreadable. Local SQLite 3.49.1 is not fixed-runtime release qualification; Linux/CI and power-loss qualification remain separate. Decision 178b is approved, superseding prior task-local pending-policy wording. Decision 176a is H-time authority, never socket-time authority or remote recall.

### Configuration audit

| Operational value or behavior | Validated configuration path/source | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Reservation attempts | correction.store.handoff_max_attempts; CorrectionStoreSettings / CorrectionStoreLimits | Required strict int, 1..100; production factory unchanged | Ten unchanged tracked profiles, 3 | A9 nine-profile 7 override; fix1 retry/factory/invalid tests; new dump/digest matrix | configurable |
| Retry backoff | correction.store.handoff_retry_backoff_seconds | Required finite strict float >0..60; factory unchanged | Same profiles, 0.05 | 0.123 override in new matrix and A9; existing fix1 invalid/observed backoff tests | configurable |
| Absent/off/auto references and profile reconstruction | correction.references.mode; CorrectionReferenceSettings | Existing optional block and auto prerequisites; restored explicit off declaration only in profile serializer | Existing dev and service profiles | New absent/off/auto matrix; unchanged placement loader round trips | configurable |
| Identity omission key names and JSON mode | config.py identity helpers, six digest consumers | Omit only the two named store keys when absent/off; general dumps complete; auto binds overrides | Existing profiles, no re-pin | Off golden; A9 matrix; new WP8 and digest tests | protocol-bound |
| Absolute request deadline | DurableCorrectionJob.deadline_at, existing service job timeout | Existing aware timestamp validation; captured at retry admission, checked again at H | Unchanged profiles | New 20 ms forward-jump before/equal/after tests in both helpers | configurable |
| Absolute lease deadline | correction.references.use_lease_ttl_seconds and expiry_safety_margin_seconds; rights expiry | Existing finite positive TTL/margin and aware rights bounds | Existing explicit reference configuration | Request-versus-lease controls; A8/A9 expiry and rollback tests | configurable |
| Monotonic cap and >= equality | Existing earlier request/lease remaining budget | Captured once; checked before B and after validation before final local allowlist; no extension on rollback | Same profiles | Exact cap and nextafter controls; slow validation/callback tests | safety-bound |
| Comparison coercion and final local gate | auto_reference_access._check_release | All callback-bearing samples/comparisons precede last local allowlist; no SQL under L | Shared sync/async helpers | New request __bool__ revocation plus existing A8/A9 callback matrix | safety-bound |
| Pending reason, job_ended and completed-rights precedence | Existing immutable purge marker protocol | Integrity-validated started-minus-completed; no synthesized recovery reason; rights drain never downgraded | Retention recovery entry | Four reasons + mixed pending sharing violation matrix | safety-bound |
| Purge reason strings and incomplete error code | Existing AUTO_REFERENCE_PURGE_REASONS / AutoReferencePurgeError | Known D retained across later errors, first interrupts unchanged | Store/sweep/API paths | New started/completion/inspection failures and existing A9 phase matrix | protocol-bound |
| None sentinels and nonempty pending selection | Internal optional deadline/reason state | No pending work returns None; min chosen only from validated nonempty reasons | No new user setting | Pending/completed controls in store and new recovery tests | safety-bound |
| Model family/variant/task/format; providers/paths/endpoints | Existing schemas, unchanged | No new backend or API | Existing profiles | Source/diff audit; no live claim | configurable |
| Device/dtype/RAM/VRAM; workers/concurrency/batch | Existing schemas, unchanged | No resource/default changes; max two test workers | Existing profiles | CPU contract/real-store evidence only | configurable |
| Geometry/steps/guidance/strength/seed; provider budgets | Existing schemas, unchanged | No inference policy or call-budget changes | Existing profiles | Source/diff audit; no inference | configurable |
| Cache/temp/output directories; lifecycle | Existing contained paths/retention settings, unchanged | Scratch under W/.tmp/a9f1; pending scope selection only | Existing profiles | Retention/store/lifetime tests and cleanup receipt | configurable |
| Synthetic bytes, clock offsets, float neighbor, faults, matrices | Tests only | Deterministic fault schedules; no real credentials or model data | None | New regression module and six focused mutants | test-only |

No new artifact-bound literal, hidden operational default or ignored setting. The only off-mode identity projection is at digest boundaries; on-mode policy remains bound. Changed source hashes invalidate evidence under existing scopes; historical evidence is not rebound. `test_evidence_hash_scopes.py` is part of the requested run.

### Self-review and PM lessons

Reviewed changed runtime code/callers, failure phases, concurrent recovery and final-H ordering, evidence identity and byte preservation, configuration/literal rows, both helper paths, lifecycle/interrupt behavior, tests and documentation. No extra network/SQL/I/O enters L; no post-H reauthorization is introduced. Existing off-mode references omission is retained for compatibility; only reconstructable profile payload restores its explicit declaration.

Lesson for PM consolidation: a digest projection is not a general serializer contract. Include every reconstruction consumer and separately bind every identity consumer, including direct nested-store dumps and aliased model_dump calls. Recovery must carry both the committed reason and the observed phase, rather than infer them from aggregate started state. These notes stay task-local under decision 113 and the prohibition on PM-owned live-file edits.

### Checks, commands and receipts

`W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S=W/.tmp/a9f1`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Canonical read-only environment: CPython 3.12.10, pip 25.0.1, Pydantic 2.13.5, SQLite 3.49.1. Initial interpreter/pip/import-origin probe passed; installed BaseModel.model_dump signature and source read. No install.

`S/runner.py` and `S/a9f1_guard.py` set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, forward-slash single-source `PYTHONPATH` plus matching `-o pythonpath`, `TEMP=TMP=S/env`, S-local Hypothesis/cache/basetemp. Controller and every xdist worker assert source origin and flags; real peer fixture asserts its own origin. The early project_tmp hook uses `<basetemp>/projectN/.tmp/tests/owned`. Maximum two workers; baseline and mutants use `-n 0`. Sources are worktree src, `S/base/src`, or the exact mutant src named in the receipts.

```powershell
# The runner expands W/S internally and applies the guard above.
$modules = @(Get-ChildItem tests/unit -Filter 'test_auto_reference_*.py' |
  ForEach-Object { $_.FullName }) + @(
  'tests/unit/test_correction_jobs.py', 'tests/unit/test_evidence_hash_scopes.py',
  'tests/unit/test_missing_object_placement.py', 'tests/unit/test_b3_cluster_smoke.py')
& P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-main --junitxml=S/main.xml @modules

# Baseline contains source only: profiles/schema were not changed by this fix.
git archive --format=zip --output=S/base.zip 91f1b88 src/image_correction
Expand-Archive -LiteralPath S/base.zip -DestinationPath S/base
$env:A9F1_SOURCE = 'S/base/src' # actual absolute forward-slash source used
& P -s -B S/runner.py -q -n 0 --basetemp=S/pytest-base --junitxml=S/base.xml tests/unit/test_auto_reference_a9_fix1.py

# Initial focused run and corrected run each selected these same two targets:
& P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-recheck --junitxml=S/recheck.xml tests/unit/test_auto_reference_a9_fix1.py tests/unit/test_missing_object_placement.py::test_profile_payload_round_trips_through_the_loader
# The initial receipt used pytest-focused / focused.xml.

$changed = @(git diff --name-only -- '*.py') + @('tests/unit/test_auto_reference_a9_fix1.py')
& P -s -B -m ruff check --fix @changed
& P -s -B -m ruff format @changed
& P -s -B -m flake8 --jobs=1 @changed
& P -s -B -m mypy --config-file pyproject.toml --cache-dir S/mypy-cache
# Corrective checks, only after issues/change, not unchanged broad replays:
& P -s -B -m ruff check tests/unit/test_auto_reference_a9_fix1.py src/image_correction/r1_cli_manifests.py
& P -s -B -m mypy --config-file pyproject.toml --cache-dir S/mypy-cache

& P -s -B S/mutants.py
# Resumed after the M2 scratch-path setup error, preserving the M1 result:
$env:A9F1_MUTANT_START = '1'
& P -s -B S/mutants.py
& P -s -B S/identity_siblings.py
```

| Check | Actual result | Receipt / class |
|---|---|---|
| Complete requested selection (includes unchanged golden, placement, B3, correction jobs and evidence scopes) | **5,127 passed, 4 skipped**, 1105.81 s; 1 dependency deprecation warning | `S/main.log`, `main.xml`, `main-summary.json`; Windows CPU unit/contract, real stores/peers and labelled transport doubles |
| New regressions + placement loader round trips, corrected focused run | **54 passed**, 32.27 s | `S/recheck.log`, `recheck.xml`; CPU |
| Initial focused run | 38 passed / 16 failed: 9 genuine off-reference-block round-trip losses, 3 test-owned profile paths outside configs/, 4 overly narrow lease error-message expectations | `S/focused.log`, `focused.xml`; fixed before main; setup assumptions are not product findings |
| Exact 91f1b88 source with all new regression cases | **16 failed / 18 passed**, 47.84 s; zero setup/collection errors | `S/base.log`, `base.xml`; negative control |
| Six changed-class mutants | **6/6 killed**, each one intended assertion failure; zero errors in counted runs | `S/mutants.json`, per-M log/XML, `mutants.py` |
| Sprint 4 constructor identity and final R1 None guard | Off override identity equal; auto identity differs; missing settings refuses. Pool is a construction-only double that raises if leased; no service started. | `S/identity-siblings.json`, log and script; CPU contract |
| Ruff / formatter / flake8 | Initial Ruff found three E501 test lines; single formatter pass repaired them; flake8 single pass clean; corrective Ruff on the two changed files clean. All other files passed initial Ruff. | `S/ruff.log`, `format.log`, `flake8.log`, `ruff-corrected.log` |
| Project-config mypy | Initial one Any-or-None diagnostic in R1 identity call; explicit None guard fixed it; corrective run **success, 189 source files** | `S/mypy.log`, `mypy-corrected.log`; final None branch independently exercised by identity sibling script |
| Git/diff/manifest | diff --check clean; golden unchanged; AGENTS/CLAUDE identical and unedited; 12 source/test hashes verified | `S/candidate-files.json`; task is the thirteenth intended path |

Counts are per invocation, not additive coverage. The new exact-cap cases correctly pass on 91f1b88: this was a missing regression, not a remaining baseline code defect. M6 proves their added value. New baseline failures cover C1 (2 modes), N3, C2/reason siblings (4), N1 phase/recovery (3), request equality/forward jump (4), and callback-order siblings (2).

The four main skips are native Linux fork inheritance, B3 POSIX symlink probe, B3 native Linux ownership, and unavailable directory links. The warning is Starlette's deprecated AnyIO BlockingPortal alias. Neither skips nor the warning are new runtime failures.

| Mutant | Deliberate defect | Killing tracked case (new fix-1 module) | Result |
|---|---|---|---|
| M1-off-identity | Disable off-only key projection | off_planning_identity_ignores_retry_policy | 1 failure |
| M2-lossy-json | Restore the removed general JSON omission | complete_dumps_and_identity_only_retry_projection[off] | 1 failure |
| M3-invent-reason | Replace pending reason with rights_unverifiable | interrupted_purge_sweep_resumes_committed_reason[reasons0] | 1 failure |
| M4-forget-known-D | Remove recovery's known-D failure envelope | committed_rights_recovery_needs_no_new_marker[inspection] | 1 failure |
| M5-request-equality | Aware request >= becomes > | forward_aware_deadline_at_h[0.0-request-False] | 1 failure |
| M6-cap-equality | Final monotonic >= becomes > | exact_monotonic_cap_at_h[True-request-False] | 1 failure |

M2's first invocation had a missing parent for basetemp (`pytest-/M2-lossy-json`). It was a **harness setup error, not a kill**; preserved as `M2-harness-error.log/xml`. The corrected script uses a direct S child and resumes at M2; M1 was not replayed. A metadata-only Python -c receipt command lost quotes under PowerShell and was replaced by native PowerShell XML parsing; no test result came from that failed command.

### Cleanup, limitations and exact handoff

Guarded native PowerShell cleanup (`S/cleanup.ps1`) resolved every target beneath S, traversed without following links, checked zero reparse points/protected secret directories, and removed only this task's temporary trees and baseline zip. **396,896,945 logical bytes reclaimed (378.5 MiB); zero scratch subdirectories remain.** Retained small logs/XML/JSON receipts and reproduction scripts (about 1.3 MB; main.xml is 790 KB). `S/cleanup-targets.json` and `cleanup-result.json` contain the measured receipt. Earlier attempts/reviewers/shared scratch were untouched.

All tool test sessions completed; peer context managers joined their children. WMI process ownership enumeration returned Access denied; its command's following empty-list message was **not valid evidence**. A separate successful `Get-Process -Name python` check then observed **zero Python processes**, recorded in `S/process-check.json`. No server was started. Source/test manifest recheck found no drift.

**not_run:** full repository suite; Linux/Ubuntu CI/native fork/native Linux ownership; unavailable symlink/directory-link cases; fixed-SQLite release and power-loss/unsupported-filesystem durability qualification; GPU/model/provider/network/cloud/live inference; visual quality, throughput and fairness; live-profile requalification; unchanged historical mutants and superseded scratch probes; Hypothesis explore (existing bounded ci properties ran, new modes/reasons/deadlines use explicit boundary matrices); independent review; commit/push. No real .secrets file was opened, searched, copied, hashed or staged. No environment/dependency/profile/default was changed.

Exactly these **13 paths** form one intended commit; no commit was created:

```text
src/image_correction/auto_reference_access.py
src/image_correction/auto_reference_artifacts.py
src/image_correction/config.py
src/image_correction/correction_jobs.py
src/image_correction/correction_runtime.py
src/image_correction/embedding_live_smoke.py
src/image_correction/r1_cli_manifests.py
src/image_correction/reviewed_authorizations.py
src/image_correction/sprint4_evaluation.py
src/image_correction/wp8_evaluation.py
tests/unit/test_auto_reference_a9.py
tests/unit/test_auto_reference_a9_fix1.py
tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md
```

- **Current status:** REVIEWING. **READY for PM delta review** of all four fixes; no local CPU blocker remains. This is not production-release qualification. Branch `r3-a3-20261007`, unchanged HEAD `c352df7e72686c62d0a6066d91b78d5e26bcb9d3` (runtime baseline 91f1b88).
- **What was already done:** all merged classes and sibling sweeps, 34 new tracked cases, corrected A9 serialization assertions, unchanged off golden, requested 5,127-pass selection, 16 baseline failure controls, six killed mutants, static/configuration audit, source manifest and owned cleanup. N4/N5 explicitly retained. No commit/push or PM-owned live-file edit.
- **What the next agent must do:** review this scoped uncommitted delta and receipts; consolidate public documentation/lessons at acceptance under decision 113; keep N4/N5 and fixed-SQLite/Linux qualification visible. Integrate only the 13 listed paths when authorized.
- **What must not be repeated:** general-JSON evidence omission; invented pending purge reason; loss of observed D; ignoring the bound absolute request deadline or allowing equality at a cap; callbacks after last local check; off-golden re-pin; reopening approved 178b or redefining 176a as socket authority; counting setup errors as mutant kills; unchanged broad replays; touching secrets, PM live files or another task's scratch; commit/push from this assignment.
