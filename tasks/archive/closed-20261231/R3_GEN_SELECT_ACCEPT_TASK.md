> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SELECT-ACCEPT a1: generation verification, identity, ranking, selection

## Task brief

- **Task name:** R3-GEN-SELECT-ACCEPT attempt 1 (GEN-SELECT-ACCEPT, task 8 of `tasks/GEN_PIPELINE_TASK_SPLIT.md` on main).
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** hard, high-risk (evidence binding, false-pass prevention). Claude Code CLI worker, Sonnet 5.5. Reviewers: a fresh Opus CLI session and Gemini.
- **Reasoning effort and reason:** high; a wrong pass is a false pass that the leading-product quality target forbids.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** generation verification without SOURCE (original trusted ledger only), per-candidate identity judgement, a report-only DINO identity metric, a deterministic total-order ranking and a manual selection that never changes a verdict. Requirements: R-009 pass rule, R-165, R-218, R-221, R-222. Design: N078 sections 1 (step 5), 3.5, 4, 5, 6, 8.
- **Current status:** READY FOR REVIEW (attempt 1 implemented and self-reviewed; nothing committed).
- **What was already done:** N078, the pre-mortem catalogue (`gen-w3-premortem-gemini-20261010.md`, section 1) and the INT code listed in "Research evidence" were read at base `7be1b36`.
- **Scope and affected files:** see "Files changed" in the Completion report.
- **Expected output:** code, tracked tests (pre-mortem table, Hypothesis properties), this task file, one-page handoff.
- **Acceptance criteria:** unverifiable and partial satisfaction never pass (property test); ranking is a total deterministic order (property test with ties, NaN, None, equal seeds); manual selection never changes a verdict and refuses out-of-range or wrong-type input; one verdict per candidate; bytes changed after verification are refused; pre-mortem 1.7 negation and count cases are tracked tests; 3-10 mutants on the pass rule, ranking and byte binding.
- **Constraints and security cautions:** no commits; no `.secrets` access (the DINO key is referenced by name only, tests use dummies); no network, GPU or provider calls; the orchestrator, job states, selection deadline behaviour and API are out of scope (GEN-PIPELINE); `generation_pipeline` blocks other than `acceptance` are not edited; docs once, at acceptance (none edited in this attempt).
- **What must not be repeated:** n/a (first attempt).

User words (acceptance is checked against these):

- "nếu dc bạn sinh nhiều ảnh mỗi request nếu dc nha": several images per request, the best chosen automatically, with a manual option.
- "còn độ đo này tui muốn bạn làm auto nha": the identity metric is automatic.
- Main target: leading-product quality, fully automatic, an unverifiable result never passes.

### Research required before code

1. `visual_verifier.py` request types, builder, provenance fields and byte checks; `observation_verify.py` system text and status enums; `verification_contracts.py` provenance.
2. `result_gate.py` outcomes; `auto_reference_audit.run_identity_judgement` and its fail-closed rules; `generation_planning.is_trusted_generation_ledger`.
3. `dino_server.py` request and response schema and authentication; how the receiver checks the service key.
4. How the correction verifier counts R-218 automatic passes, so generation counting matches it.
5. Which evidence hash scopes contain the edited files.

### Configuration impact

- **Settings (new, all under `generation_pipeline.acceptance`):** `identity_metric` (`off|report|gate`; `gate` is refused for every value, so there is no `calibration_artifact` field), `selection` (`automatic|manual`), `selection_deadline_seconds`, `dino` (null, or the DINO client: `base_url`, `allow_remote_endpoint`, `api_key_file`, `tls_ca_bundle_file`, `model`, `connect_timeout_seconds`, `read_timeout_seconds`, `total_deadline_seconds`, `max_attempts`, `retry_backoff_seconds`, `max_response_bytes`).
- **Schema/source:** `src/image_correction/config.py`. **Profiles:** `configs/dev.yaml` and `configs/linux-h200.yaml` (the only tracked profiles with `generation_pipeline`; there is no other `h200*.yaml`) declare `identity_metric: report`, `selection: automatic`, `selection_deadline_seconds: 3600`, `dino: null`. `tests/config_factories.py` gets a factory.
- **Committed default decision:** `report` with `dino: null` means the metric is `not_configured` (recorded per candidate, never a silent skip presented as measured, never a verdict change). PM decision pending user review.
- **Digest effect:** (a1, superseded by the merge below) the section was omitted from dumps at the baseline. After the merge the `generation_pipeline` block is always in the digest, so adding `acceptance` changes the dev and linux-h200 pins.
- **Evidence:** `visual_verifier.py` and `observation_verify.py` hash scopes change (the stale-route list is in the Completion report).

## Completion report (attempt 1)

**Result.** Implemented and self-reviewed against the single-pass checklist; not committed (the PM stages). 293 new or updated tests pass; every failure in the delta sets reproduces identically at base `7be1b36`.

**Files changed.**
- New source: `generation_acceptance.py`, `dino_identity_client.py`.
- Edited source: `visual_verifier.py` (request, provenance and report types, `build_generation_call`, `verify_generation_live`, `_dispatch` extraction), `observation_verify.py` (`GEN_VERIFY_SYSTEM_TEXT`, generation user text and assembler, NFC-only restatement for generation), `config.py` (`GenerationDinoClientSettings`, `GenerationAcceptanceSettings`, `acceptance` section, key-ownership entry, digest-omission rule, labelled URL validator).
- Profiles: `configs/dev.yaml`, `configs/linux-h200.yaml`. Test config: `tests/config_factories.py`, `tests/unit/test_generation_retrieval_config.py` (three payloads gain the required `acceptance` block).
- New tests: `test_generation_acceptance.py`, `test_generation_verification.py`, `test_dino_identity_client.py`, `test_generation_acceptance_config.py`, `generation_acceptance_doubles.py` (labelled doubles).

**Research evidence.**

| Source (base `7be1b36`) | Raw/summary | Finding | Class |
|---|---|---|---|
| `visual_verifier.py:150,728` edit request and `build_observation_call` | raw | Edit request needs SOURCE and preservation goals; its provenance requires `source_sha256` (`verification_contracts.py:336`), so generation needs separate types | code inspection |
| `observation_verify.py:42-56,87,391` | raw | Answer sets are fixed per `RequirementKind` (negative has present/absent answers); the edit text speaks of SOURCE and an edit | code inspection |
| `verification_contracts.py:403` `is_trusted_verifier` | raw | Trust follows relation and configured scope; simulation evidence is never trusted | code inspection |
| `result_gate.py:32` `FinalResultStatus` | raw | Four outcomes reused as the verdict statuses | code inspection |
| `auto_reference_audit.py:280` `run_identity_judgement` | raw | Unjudged or failed is `unknown`; only match plus consistent confirms | code inspection |
| `generation_planning.py:25` `is_trusted_generation_ledger` | raw | Complete status and trusted coverage; reused as the ledger gate | code inspection |
| `dino_server.py:204,261` and `service_boundary.py:223` | raw | `POST /v1/embeddings`, body model/input/encoding_format/output_format, `X-Dino-Protocol` and `X-Dino-Identity` headers, error body `{error:{code}}`, Bearer check by `wrap_inbound_app` | code inspection plus contract tests against the real app |
| `automatic_review.py:820` `record_automatic_pass`, `verifier_switch.py:45` | raw | Correction counts one automatic pass per job; `VerifierMeasurementRecord(passed, human_label, unverifiable)` is the false-pass input. Generation counts one pass per candidate with a PASSED verdict (`verdict_measurement_flags`) | code inspection |

**Hash scopes made stale by editing `visual_verifier.py` / `observation_verify.py`.** Any recorded report whose scope lists them must be re-recorded: `flux2_private_http.py` (~284, 314), `gemini_reference_smoke.py` (~292, 365), `images_edit_served_evidence.py` (~282, 312), `qwen21_qualification.py` (~397, 427), `scripts/wp9_gemini_diagnostic.py` (~71, observation_verify only). `tests/unit/test_evidence_hash_scopes.py` and `test_auto_reference_reader_inventory.py` pass unchanged. No tracked report fixture was re-recorded here (live recordings are `not_run`).

**Checks.**

| Check | Result |
|---|---|
| New/updated tests (5 files) | 293 passed |
| Delta set (25 files: hash scopes, configs, goldens, verifier, composition, retrieval, one-door/guard/release gate) | 1570 passed, 24 skipped, 31 failed: 30 in `test_images_edit_served_evidence.py` and `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job`; identical at base |
| Second delta set (16 files: revocation, mock isolation, TLS, service boundary, DINO service) | 912 passed, 8 skipped, 10 failed: `test_b3_tls_qualifier.py` (9), `test_wp12_service_boundary.py` (1); identical at base |
| `ruff format --check` (12 changed files) | `12 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` (project config, `src/image_correction`) | `Success: no issues found in 234 source files` |

Base comparison: a scratch copy of the tree with only my edited files restored from `7be1b36` (read-only `git show`), same venv; the failing tests failed the same way (30 of 73 in the served-evidence file, 10 in the TLS and service-boundary files, the Windows launcher test).

**Mutants (12, copied allowlist tree, focused tests only, 1 worker).** All killed: M1 unverifiable adds no reason, M2 identity ignores consistency, M3 cap no longer blocks (killed at collection by the verdict constructor re-check, so its focused test was not reached), M4 generator digest unbound, M5 report digest unbound, M6 satisfied order reversed, M7 tier ignored, M8 DINO used when off, M9 bool accepted as index, M10 coverage unchecked, M11 mismatch only soft, M12 seed order reversed.

**Configuration audit.**

| Value | Path | Validation | Profile/example | Override or failure test | Class |
|---|---|---|---|---|---|
| identity metric | `generation_pipeline.acceptance.identity_metric` | `off/report/gate`; `gate` refused; `off` with a client refused | dev, linux-h200: `report` | `test_generation_acceptance_config.py` | configurable |
| selection default | `acceptance.selection` | `automatic/manual` | `automatic` | same | configurable |
| manual wait | `acceptance.selection_deadline_seconds` | int 1..604800, no bool | `3600` | bounds and override tests | configurable |
| DINO client | `acceptance.dino` (null or block) | all 11 fields explicit | `null` | per-field override and refusal | configurable |
| endpoint, key, CA, model | `dino.base_url/allow_remote_endpoint/api_key_file/tls_ca_bundle_file/model` | loopback HTTP or HTTPS plus approval; `.secrets` direct child; CA only with HTTPS; key not shared across clients | `null` block | URL, key and sharing tests | configurable |
| timeouts, attempts, backoff, size | `dino.connect/read/total_deadline_seconds`, `max_attempts`, `retry_backoff_seconds`, `max_response_bytes` | ranges, finite, deadline covers retries | `null` block | bounds tests; retry and deadline tests in `test_dino_identity_client.py` | configurable |
| route, protocol header and version, retryable statuses, error-code and bearer grammar, media types, error body cap | `dino_identity_client.py` constants | wire contract of `dino-v1` | n/a | contract and failure tests | protocol-bound (error body cap: safety-bound) |
| `_MAX_CANDIDATES = 64` | `generation_acceptance.py` | bounds one job's verdict list | n/a | `verdicts_invalid` test | safety-bound |
| reason codes, `PASS_REASON` | `generation_acceptance.py` | fixed vocabulary | n/a | verdict tests | protocol-bound |
| test dummies (keys, model name, colours, sizes) | tests only | n/a | n/a | n/a | test-only |

No `defect` literal remains. Nothing in `generation_acceptance.py` chooses a model, device, timeout or path.

**PM decisions pending user review.**
1. `gate` is refused for every configuration (no calibration field); it can be added when a calibrated threshold artifact exists.
2. Generation verification supports only the observation-first protocol on local Qwen; the Claude route and the full-payload V06 protocol return explicit unsupported errors.
3. `report` with `dino: null` records `not_configured` per candidate (not a skipped metric); it never changes a verdict.
4. (Superseded at the merge: the omit-when-off rule is gone; `acceptance` is part of every digest and two pins changed, see the merge subsection.)
5. Identity `contradicts` or `unknown` gives `needs_review`; `mismatch` gives `not_completed`; a missing judgement gives `completed_unverified`.
6. Manual selection names a candidate by `candidate_index`, not by rank position.
7. A guarded automatic-reference carrier is never read by DINO: the metric is `unavailable: automatic_reference_guarded`.
8. Edited GEN-RETRIEVAL's config test file only to add the now-required `acceptance` payload in three places.
9. In native preprocessing mode the DINO service refuses sides that are not multiples of its patch size (`patch_geometry_mismatch`, recorded as `unavailable`); the tracked DINO profiles use `processor` mode, so this does not apply to them.

**not_run.** Live DINO, Qwen and Gemini calls, GPU runs, and any real-image quality or false-pass measurement (CPU contract doubles only); the guarded automatic-reference carrier through the DINO path (only the `automatic_reference_guarded` branch exists, covered by inspection); re-recording of the stale hash-scope reports; the full suite (CI is canonical); Windows plus Ubuntu CI; mutant replays beyond the 12 listed; investigation of the 40 failures that reproduce at base.

**Handoff labels.**
- *Current status:* implemented, self-reviewed, ready for the Opus and Gemini reviews; nothing committed.
- *What was already done:* source, tests, profiles, factory, mutants, base comparison of the failing delta tests.
- *What the next agent must do:* review exhaustively (coverage table); re-record the five stale hash-scope routes when live evidence is next recorded; wire the orchestrator (GEN-PIPELINE) to `accept_generation_candidates`, `select_candidate` and `verdict_measurement_flags`.
- *What must not be repeated:* the base-versus-worktree comparison of the 40 pre-existing failures; the 12 mutants (replay only if the pass rule, ranking or byte binding changes).

## Merge of `12e6ecf` (integration branch `r3-integration-20261008`)

**Conflicts and resolutions** (a1 is `47cd2c5`; the merge is staged, not committed):
- `src/image_correction/config.py`: INT replaced the old `GenerationPipelineSettings(FrozenConfigModel)` and `_omit_off_generation_pipeline` with `GenerationPipelineSettings(GeneratorRegistrySettings)` carrying `retrieval` and `enhancement`. Resolution: kept `GenerationDinoClientSettings` and `GenerationAcceptanceSettings` where they were, deleted my old pipeline class, the omit function, `_ACCEPTANCE_BASELINE_DEADLINE_SECONDS` and `is_committed_baseline`, and added `acceptance: GenerationAcceptanceSettings` to the unified class (one definition per setting). The key-ownership entry for the DINO client merged cleanly and reads `pipeline.acceptance.dino`.
- `configs/dev.yaml`, `configs/linux-h200.yaml`: one `generation_pipeline` block with `retrieval`, `enhancement`, then `acceptance` (values unchanged: `report`, `automatic`, `3600`, `dino: null`).
- `tests/unit/test_generation_retrieval_config.py`: taken exactly as INT has it (`git diff 12e6ecf` on the file is empty). Its `_off_enhancement()` helper already dumps every dev section except `retrieval`, which now includes `acceptance`, so my three `acceptance` additions were redundant.
- Added the `acceptance` block (same four keys, commented) after `enhancement` in `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/qwen-image-2-1.example.yaml` and `configs/external-sglang-qwen-image-2-1.example.yaml`.
- `tests/unit/test_generation_acceptance_config.py` reworked: the tracked-profile, pipeline-block and digest tests now use the unified class and the always-in-digest rule (the omit-rule tests were replaced by "acceptance is part of the dump and changes the digest").

**Pins.** The omit-when-off rule is not reintroduced. `tests/unit/test_auto_reference_off_golden.py` recomputed with its own procedure (`runtime_config_sha256(load_runtime_settings(profile, ROOT))`, import origin asserted to be this worktree's `src`): `configs/dev.yaml` `9e99585c...` to `bf5247d0...dfe`, `configs/linux-h200.yaml` `fb65c245...` to `12aaf2a9...2e1`; the other seven pins and the three gate-fixture pins are unchanged. Reason: the merged block is always dumped and now contains `acceptance`.

**Checks after the merge** (slot limiter, `-n 2`): see the reply; failures matching the known pre-existing INT list are not mine.

## Attempt 2 (a2): fixes for the PM-triaged first reviews

Status: READY FOR REVIEW (delta re-review only; nothing committed, `git add` only). Reviews: Opus `tasks/R3_GEN_SELECT_ACCEPT_A1_REVIEW_CLAUDE.md` (FAIL, F-01/F-02 P2), Gemini (PASS, two P3 notes).

### Invariant (F-01, bug class: evidence bound only by its producer)

Every report, identity judgement and verdict is accepted only when bound to: (a) digests the acceptance code computes itself from the exact rows it expects (`ledger_requirements_sha256`, `references_sha256`, the ledger's `original_prompt_sha256`), never the digest a report declares; (b) the candidate bytes digest and index; (c) the job id (through the request id `<job>-c<index>`); (d) for identity evidence, the candidate digest, the owner run id and each reference digest. `CandidateVerdict` re-checks all of it at construction (provenance against its own fields, counters against the report's check statuses, identity evidence against the verdict, a pass against the whole allowlist). `GenerationAcceptanceResult` re-derives one job, one ledger, unique indexes and the total order; `best` is recomputed, never read from a position.

### Fix table

| ID | Class | Fix | Tracked tests |
|---|---|---|---|
| F-01 (a) rewritten rows | binding | `GenerationVerificationProvenance` gains `requirements_sha256`, `original_prompt_sha256`, `references_sha256` (producer: `verify_generation_live`, from the dispatched request); `judge_candidate` recomputes all three from ledger and references (`verification_requirement_binding_mismatch`) | `test_f01a_*` (5 rewrites, references, digests agree with the real verifier) |
| F-01 (b) identity reuse | binding | `IdentityEvidence` carries `candidate_sha256`, `owner_run_id`; each item `reference_sha256`; checked in `judge_candidate` and in the verdict | `test_f01b_*` |
| F-01 (c) forged verdict | binding | `CandidateVerdict` re-checks provenance, counters, identity and a full pass at construction (new fields `ledger_sha256`, `requirements_sha256`, `original_prompt_sha256`, `references_sha256`) | `test_f01c_*` (reproduced `replace` forgery, seven field changes) |
| F-01 (d) hand-built result | binding | the result constructor refuses a foreign job, mixed ledgers, duplicate indexes and any order other than the derived one; `best` is re-derived | `test_f01d_*`, 2 Hypothesis properties (tamper cases; permutations) |
| F-02 | deadline | each attempt runs under `asyncio.timeout(remaining)` (`deadline_exceeded`); `embed(..., deadline_monotonic)` takes the earlier of the job and client deadline; the driver and `measure_dino_metric` pass the job deadline | `test_f02_*` (slow-body and slow-error-body transports, job deadline, expired deadline sends nothing, driver flow) |
| F-03 | failure path | `identity_failure` on `judge_candidate` appends `identity_failed_<code>` (`judge_missing`, `judgement_failed`) | `test_f03_*` |
| F-04 | config | `resolve_selection` consumes `selection` and `selection_deadline_seconds`; `GenerationSelection.selection_status` gains `deadline_default` (237 b); `dino_identity_client_from_settings` reads `dino.api_key_file` and `dino.tls_ca_bundle_file`; `credential_paths["generation_dino_service"]` registered; the "request may override" wording is removed (no override exists) | `test_f04_*` in both files |
| F-05 | tests | DINO-after-criteria test; the pass property now varies identity items, judged or not, references and verifier trust | `test_f05_*`, `test_property_only_the_complete_evidence_passes` |
| Gemini F-01 | input | `candidate_request_id` refuses an empty job id | `test_candidate_request_id_refuses_an_empty_job_id` |
| Opus N-1 | latent | the label subject test is whole-word (optional plural), not substring; the branch is now tested | `test_requirement_label_names_its_subjects_by_whole_word` |
| Opus N-3 | lifecycle | a release refusal behind `VisualVerifierError.__cause__` propagates; an unexpected DINO client exception is that candidate's `client_failed` cause | two driver tests |

### Sibling sweeps (decision 130)

- Binding inputs of a verification call: ledger digest, rows, prompt, candidate bytes and request id were bound or are now; the references were one further unbound input and are now bound. Left unbound because the consumer cannot recompute them: `prompt_sha256` (system plus user text) and the verifier or planner identity (trust derives from settings-built provenance and is covered by the trust case of the pass property).
- Identity evidence is also bound to reference bytes (not only keyword ids), and `judge_reference_identity` re-checks the candidate bytes before judging.
- Deadline: the verifier (`_dispatch`) and identity (`remaining_seconds`) already honoured the job deadline; DINO was the only stage without it. The error-body read shares the attempt bound.
- Construction paths: `dataclasses.replace` and direct construction of verdict, identity and result objects were probed; a result tampered with by `object.__setattr__` still selects the derived best.
- Ignored settings: every `acceptance` field now has a reader (`identity_metric` in ranking and metric, `selection` and `selection_deadline_seconds` in `resolve_selection`, `dino.*` in the factory and client).

### Configuration audit delta

| Value | Path | Validation | Profile/example | Override or failure test | Class |
|---|---|---|---|---|---|
| selection mode | `acceptance.selection` | `automatic/manual` (unchanged) | dev, linux-h200, 3 examples (comments updated) | `test_f04_automatic_*`, `test_f04_manual_*` | configurable |
| manual wait | `acceptance.selection_deadline_seconds` | 1..604800 (unchanged) | `3600` | `test_f04_deadline_default_*` and the boundary test (non-default 120 and 600) | configurable |
| DINO key | `dino.api_key_file` | direct `.secrets` child (unchanged) | `dino: null` | the factory reads the configured path; unreadable gives `service_key_unavailable`, invalid gives `service_key_invalid` | configurable |
| DINO CA | `dino.tls_ca_bundle_file` | HTTPS only, project-contained (unchanged) | `dino: null` | the resolved path is used; garbage and absent give `tls_ca_bundle_unavailable`; `../` is refused at validation | configurable |
| job deadline into DINO | `deadline_monotonic` argument | finite number | n/a | `test_f02_*` | protocol-bound |
| credential registry key `generation_dino_service` | `resolve_runtime_settings` | direct `.secrets` child | n/a | `test_f04_the_key_path_is_registered_*` | protocol-bound |

No literal was added that chooses a model, device, timeout or path. The digest pins did not change (only YAML comments were edited; the golden test passes).

### Checks

Slot limiter, `-n 2`, worktree `src` (import origin asserted), basetemp under `.tmp/gsa2/`; counts and the `ruff` and `mypy` output are in the reply. Explore-profile Hypothesis on `-k property` passed (4 properties) before the last edits (references digest, N-1, N-3).

Mutants (copied allowlist tree, focused tests): 14, all killed. M1 requirements digest unchecked, M2 prompt digest unchecked, M3 identity candidate binding dropped, M4 verdict ignores the report candidate digest, M5 result skips the order check, M6 DINO attempt unbounded, M7 job deadline ignored, M8 deadline boundary exclusive, M9 DINO ahead of the verdict criteria (the a1 survivor M-R3), M10 identity cause not recorded, M11 automatic accepts a manual choice, M12 factory ignores the CA bundle, M13 references digest unchecked, M14 release refusal mapped to a cause. M1 and M9 were replayed on the final code.

### PM decisions pending user review (a2)

1. `automatic` selection refuses a manual choice (`manual_selection_not_enabled`); there is no per-request override. A request override needs a product decision.
2. In `manual` mode a choice at or after the deadline is refused (`selection_deadline_expired`), and the deadline instant itself counts as expired. `resolve_selection` returns `None` while waiting; the orchestrator supplies `waited_seconds`.
3. The DINO key is read once when the client is built (eager), not per call.

### not_run and residuals

- not_run: live DINO, Qwen and judge calls; GPU; real-transport httpx timing (a mock transport with `asyncio.sleep` was used, and the whole-call bound does not depend on httpx per-chunk semantics); the full suite (CI is canonical); the real `.secrets` loader on an existing key file (the Windows ACL probe; the factory is tested with an injected reader, and with the real loader only for an absent file); re-recording of the stale hash-scope reports (same list as a1, `visual_verifier.py` was edited again).
- Residual for GEN-PIPELINE: Opus N-2 (one `VerifierMeasurementRecord` per prompt versus per-candidate flags), and wiring `resolve_selection`, the factory and `deadline_monotonic` into the orchestrator.
- Handoff labels. *Current status:* a2 implemented and self-reviewed. *What was already done:* the table above. *What the next agent must do:* a delta re-review of the fix-table rows. *What must not be repeated:* the 14 mutants unless the binding, order or deadline code changes.

## Attempt 3 (a3): redesign of the verdict's identity binding (A2-F01)

Status: READY FOR REVIEW (delta re-review only; nothing committed, `git add` only). Review: Opus `tasks/R3_GEN_SELECT_ACCEPT_A2_REVIEW_CLAUDE.md` (FAIL, one P2: A2-F01).

### Invariant (A2-F01, bug class: obligation derived from evidence instead of from the bound inputs)

A verdict is a pass only if, for its own `references_sha256`: with no references (`references_sha256(())`) it claims no identity judgement (`identity_total == 0`, `identity_matches == 0`, no evidence); with references `identity_total >= 1`, every reference has identity evidence bound to this candidate (bytes digest, request id `<job>-c<index>`) and to exactly these references (`IdentityEvidence.references_sha256`), and each is a confirmed match. Construction refuses anything else (`verdict_binding_invalid` for a dropped, zeroed, foreign or other-reference obligation; `verdict_pass_incomplete` for a pass without every match). The obligation is read from the verdict's own references digest, which the report binding already fixes, never from the presence of evidence.

### Fix table

| ID | Fix | Tracked tests |
|---|---|---|
| A2-F01 (1) obligation zeroed after `judge_missing` | `_require_bound_evidence`: references digest other than "none" requires `identity_total >= 1` | `test_a2f01_a_verdict_with_references_cannot_drop_its_identity_obligation` |
| A2-F01 (2) `mismatch` verdict, evidence and total dropped | same check; no-references digest refuses any claimed judgement | same test |
| A2-F01 (3) evidence judged for other reference bytes | `IdentityEvidence.references_sha256` (set by `judge_reference_identity`); compared in `judge_candidate` (`identity_reference_mismatch`) and in the verdict | `test_a2f01_a_verdict_cannot_carry_identity_judged_for_other_references`, `test_f01b_the_judge_stamps_...` |
| class hunt | Hypothesis: mix every field of 54 genuine verdicts (with and without references, report outcomes, identity states) plus foreign evidence into any verdict via `replace`; an accepted pass must equal a genuine pass in every rule field | `test_property_a_replace_copy_passes_only_as_a_genuine_pass_of_its_references` (default and `explore`) |
| N-A caps | `GenerationAcceptanceResult` refuses verdicts that disagree on `cap_reasons` (`verdicts_span_caps`). Proof of the limit: a verdict cannot prove job state, so a lone forged verdict, or a result where every verdict was changed alike, is not detectable here (residual, below). The ranking fixtures now draw caps once per job | `test_a2_na_a_verdict_whose_caps_were_dropped_...`; pools and `test_ranking_orders_...` use one job's caps |
| N-B | label rows "Oscar"/"car" (lookbehind) and "two cars" (plural) | `test_requirement_label_names_its_subjects_by_whole_word` |
| N-C | trust boundary stated in the module docstring and the `CandidateVerdict` docstring | docs only |

### Sibling sweep (decision 130)

- Identity: `IdentityEvidence` also refuses duplicate keyword ids and a non-digest references digest (`test_a2f01_identity_evidence_is_validated`); a verdict without references cannot claim evidence or a total; swapping the references digest to "none" is refused.
- Report side is unchanged (a2 hunt found no forged pass); the new property re-covers it with mixed donors.
- Caps are the only verdict field not provable by the constructor; the hunt holds them fixed (an uncapped donor equals the flipped copy, so a varied cap would only restate N-A).
- Not closable by any constructor re-check (recorded, not fixed): two genuine judgements of one candidate and references with different outcomes, and hand-built `IdentityEvidence` or `GenerationVerificationProvenance` with matching digests.

### Configuration audit

No setting, profile, literal or default was added or changed (`references_sha256` is a protocol-bound digest of existing inputs; `verdicts_span_caps` is a fixed error code). Configuration impact: None, because the delta only tightens construction-time checks on existing types. Digest pins are unchanged (no YAML edit; the golden test passes).

### Checks (slot limiter, `-n 2`, worktree `src` import origin asserted, basetemp under `.tmp/gsa3/`)

| Check | Result |
|---|---|
| Delta tests: the same 8 files as the a2 review | 439 passed, 1 skipped (Windows symlink privilege) |
| Explore Hypothesis, `-k "property or a2"`, `test_generation_acceptance.py` | 10 passed |
| `ruff format` | first run reformatted 2 files; `ruff format --check` then: `3 files already formatted` |
| `ruff check` (3 changed files) | `All checks passed!` |
| `mypy` (`src/image_correction`) | `Success: no issues found in 235 source files` |

Mutants (copied allowlist tree, `test_generation_acceptance.py`, `-x`), 7, all killed: M1 `identity_total >= 1` check removed, M2 verdict ignores evidence references digest, M3 `judge_candidate` ignores it, M4 judge stamps a wrong digest, M5 result cap check removed, M6 label lookbehind dropped (the a2 survivor M-C), M7 no-references verdict may carry evidence.

### Wiring notes for GEN-PIPELINE (N-C and the reviewer's wiring note)

- Trust only the output of `judge_candidate` (and `rank_candidates` over it). Never deserialize, rebuild or `replace` a verdict, report or identity evidence and treat it as proof; the constructors prove consistency, not origin.
- Keep the job's caps as job state: compare `cap_reasons` of the selected verdict with the caps passed to the driver before reporting a pass.
- Build the DINO client per job (`dino_identity_client_from_settings` reads the key eagerly). A `DinoIdentityClientError` (for example `service_key_unavailable`) must be recorded as an `unavailable` metric with that cause. Passing `dino_client=None` records `not_configured`, which would misreport a configured client, so the orchestrator needs either a failing client double or a driver cause parameter; the metric never changes a verdict. Residual for GEN-PIPELINE.
- Still open from a2: Opus N-2 (one `VerifierMeasurementRecord` per prompt versus per-candidate flags) and wiring `resolve_selection`, the factory and `deadline_monotonic`.

### not_run

Live DINO, Qwen and judge calls; GPU; the full suite (CI is canonical); the author's a2 mutants M1-M14 (not replayed: binding code for reports, order and deadline is unchanged); re-recording of stale hash-scope reports (no scoped file was edited in a3).

Handoff labels. *Current status:* a3 implemented and self-reviewed. *What was already done:* the table above. *What the next agent must do:* delta re-review of A2-F01, N-A, N-B and N-C only. *What must not be repeated:* the 7 mutants unless the identity binding, result checks or label code changes.
