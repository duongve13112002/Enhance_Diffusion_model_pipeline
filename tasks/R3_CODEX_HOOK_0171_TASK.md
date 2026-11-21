# HOOK-0171 Codex PostModelRequest compatibility (R-261)

## Brief header

- **Goal:** Accept the admitted Codex 0.171 PostModelRequest wire contract, preserve sampling context accounting, and make the model-free host probe attest to adapter receipts.
- **Done check:** Schema-derived regressions are red on `6e74b8bf` and green on the change. Three to five changed-line mutants are killed. Scoped Ruff, format and mypy pass. The PM can reproduce old-guard refusal and new-guard success using the host probe.
- **Scope:** Codex hook adapter, receipt reader and its callers as needed, host probe, verbatim schema fixture with provenance, owned tests/doubles, tooling README and this task file. C7 remains under its independent review. Identify any necessary overlap before editing.
- **Run limit:** Target 90 minutes and about 50 tool calls after approval. Stop and report past 80. One foreground pytest command at a time through the canonical limiter with at most two workers. No network, installs, live model calls, GPU, credentials or Git writes.
- **Trivial:** No.

## Step 0

### Unknowns and failure modes

- The PM's primary-source comparison identifies five new required keys and reports 143 rejected observations. The raw upstream artifact and its SHA-256 are unavailable in the inspected tracked tooling and named task inputs. A reconstructed schema could encode the wrong required keys, nullability or status combinations.
- `identity()` enforces per-event key sets and currently binds `session_id` to the policy thread. The brief requires both identifiers to bind when known. The pre-mortem proposes distinct identifiers. Local policy preparation has a fresh `launch_id` and an optional `thread_id` and supplies no Codex `turn_id`.
- `observe()` writes a context receipt for each model observation. `read_receipts()` takes the last context observation. A later compaction can replace useful sampling context unless the reader uses request kind. Shape-invalid input must leave only the failure receipt.
- The host probe currently invokes the guard directly for PreToolUse controls. It needs a positive PostModelRequest input, per-launch receipt validation and cleanup on failure. Direct adapter receipt evidence and actual Codex dispatch are separate checks.
- The three existing non-model guards share identity validation. Audit their key allowances and denials against the pinned contract before changing their behavior. Preserve the existing worker sandbox and qualification gate.

### Questions for PM approval, ranked

1. **Offline schema provenance.** Where are the verbatim `rust-v0.171.0` schema bytes and expected upstream SHA-256? Proposed: supply an exact in-project input path with the tag, upstream path, hash and the PM's key-set comparison for the three sibling events. Pin the supplied bytes and validate the hash before creating the matrix.
2. **Thread identity.** If the 0.171 source shows legitimate distinct `session_id` and `thread_id` for this launch mode, what binding is authoritative? Proposed: retain the brief's equality of both fields to a known policy thread. For a fresh turn, validate identifiers and bind the receipt to the launcher-observed thread at readback. Bring any proven incompatibility to the PM before changing that rule.
3. **Nullable fields.** The current shared guard accepts null `transcript_path`, while the brief limits nullable PostModelRequest fields to `error`, `response_id` and `token_usage`. Proposed: use that limit for PostModelRequest, preserve sibling behavior, and bring any conflicting wire evidence to the PM. Derive status and nested types from the pinned artifact.

### Plan and finish checks

1. **Pin and inventory.** Verify the exact schema bytes, tag, upstream path, SHA-256 and generated event definitions. Compare required and optional keys for each of the four admitted events against the guard. Record existing local subagent and workspace restrictions separately from upstream schema rules.
2. **Write attempt-1 regressions.** Build valid PostModelRequest cases from the pinned artifact across status, request kind and string/null response ID variants admitted by the schema and the approved guard contract. Each case goes through the real adapter with a synthetic payload. For missing and new fields, wrong types, identity mismatch and invalid receipt paths, test the fail-closed outcome. Use Hypothesis for the shape and identity invariants. Record focused red runs against scoped copies of the old files.
3. **Repair the guard and receipt reader.** Keep hook event names distinct from payload request kinds. Validate shape, identity and values before writing any observation. Record kind in the receipt. Only sampling observations affect current context. Preserve the existing last-sampling-observation and unknown-usage semantics. Keep image custody and sibling event validation covered.
4. **Make the probe test receipt evidence.** Invoke the real adapter under one synthetic policy with admitted events and the existing denial control. Scan the associated receipt stream for any `hook_failure` and require a valid sampling PostModelRequest context receipt. Exercise ordinary denial, a failure receipt despite successful adapter exit, and missing model receipts despite other evidence. Keep the probe model-free, preserve its host canary controls and clean its owned files. Record actual Codex dispatch as PM host evidence only.
5. **Verify and document.** Run the two named suites and every importer of changed modules through one test slot. Inventory starts with `test_cli_worker_codex`, the two named suites and the Agy importers identified by scoped `git grep`. Check digest-pin coverage if a tracked pin changes. Run three to five isolated mutants against changed lines, focused Ruff/format/mypy and `git diff --check`. Update the tooling README and complete the audit and handoff. The PM compares the model-free host probe against old and new guards using the same verified binary/profile.

**Fail-closed invariant:** A model observation reaches the per-launch receipt stream only after exact wire shape, allowed values and applicable policy binding validate. An admitted hook failure is visible in the probe verdict. A compaction observation cannot set or clear current sampling context.

### Pre-mortem dispositions

| Item | Attempt-1 test or rejection |
|---|---|
| 1.1 Identity binding | For a known policy thread, mutate each identifier independently and together. Reject distinct-ID acceptance as proposed by the reviewer because the brief binds both, pending primary-source reconciliation. |
| 1.2 Event and category collision | Real adapter test proves PostModelRequest dispatch and category-specific receipt output. |
| 1.3 Request identity | Test independent nonempty request IDs. Reject stateful uniqueness tracking because append-only, per-launch receipts do not use request IDs as storage keys. |
| 1.4 Attempt order | Test out-of-order positive attempts as independent observations. Reject monotonic tracking because the reader consumes ordered receipts and their categories and needs no retry-state reconstruction. |
| 1.5 Active turn ID | Reject an equality test against a policy turn ID because the policy contains no Codex turn ID. Test the existing per-launch isolation and known thread checks. |
| 2.1 Booleans | Reject bool attempts and bool usage counts where the protocol requires integers. |
| 2.2 Bounds | Reject attempts below one and negative usage. Accept a large protocol-valid attempt. Reject source ceilings on attempts or tokens under S23. |
| 2.3 and 3.3 Nullability | Test required-key presence separately from nullable values across the schema-derived matrix. Reject reviewer-invented status-dependent null rules absent from the pinned contract. |
| 2.4 Text | Reject empty, blank and control-bearing IDs. Retain existing workspace identity checks. |
| 2.5 Enum | Cover each schema category and reject values outside the enum. |
| 3.1 and 3.2 Shape drift | Reject the old shape, each omitted required key and each unknown added key. |
| 4.1 and 4.2 Probe coverage | Derive the matrix from the pinned local artifact and verify it offline. Add probe checks for failure and missing receipts. Reject network fetches in tests and claims about later unpinned releases. |
| 5.1 and 5.2 Accounting and failure | Verify that either compaction kind leaves sampling context intact and that required nullable usage parses safely. Reject omitted usage because the key is required. |
| 5.3 Failure receipt | Malformed observation produces exactly one hook failure and no context row. |
| 5.4 Retry accounting | Verify last sampling semantics on failed and completed attempts. Reject stateful deduplication because the reader selects an observation and does not sum usage. |
| 6.1 and 6.2 Platform/encoding | Check Windows path spelling on Windows and reject escaped cwd. Send schema-valid Unicode metadata as UTF-8 and reject malformed bytes. |

## Task brief

- **Responsible role:** Assigned implementer. The supplied Gemini pre-mortem is the other-family input.
- **Preloaded skills:** Applied `config-audit` and `handoff-report` for Step 0.
- **Ignored evidence paths:** `.tmp/hook0171-premortem.md` and the two PM-supplied schemas under `.tmp/hook0171/`.

## Steps

1. Verified both offline schema hashes and applied the PM's Step 0 answers.
   Result: approved 0.171 contract pinned as exact decoded bytes. Upstream permits a nullable transcript and describes the attempt as one-based despite the generated minimum of 0.
2. Added the schema matrix and probe receipt regression cases and ran the focused red selection on `6e74b8bf` runtime bytes.
   Result: 22 failed as intended, 1 digest check passed and 236 were deselected. All 18 valid model shapes failed. The old shape and both bad probe cases were accepted.
3. Compared the four admitted event paths and traced all context readers to `read_receipts`.
   Result: the sibling key sets stay aligned with the PM's 0.171 comparison. The guard binds both model-request identities and records request kind. Readback selects the last sampling receipt.
4. Exercised the adapter receipts in the probe and updated the owned README.
   Result: the probe dispatches all four event classes, scans the complete receipt stream and requires a sampling receipt. The new probe rejected the baseline guard in the model-free adapter check.
5. Ran the importer suites, changed-line mutants and static checks, then removed test scratch.
   Result: verification counts, audit and remaining PM checks below.

### Research required before code

Confirm upstream shape, enums, nullable fields and identifier semantics from the supplied primary artifact and any needed pinned serialization source. Check the PM's sibling schema key-set comparison. Trace the launch policy, receipts and guard fingerprint through the probe and Codex launcher. Use the existing parity note for historical dispatch evidence.

### Configuration impact

No new operational setting is planned. `codex_backend.validate_runtime` already validates `runtime.tested_codex_version`, `runtime.check_timeout_seconds` and `runtime.hooks` in `codex_profiles.json` and the host's local profile. The PM owns version qualification. Receipt paths continue to use the validated hook policy directory and per-launch identifier. Request categories, required keys, nullability and the attempt minimum are protocol-bound. The schema tag and digest are artifact-bound. No source attempt maximum or new timeout is planned.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Baseline and impact | `6e74b8bf`, `codex_guard.py`, `codex_hooks.py`, `codex_hook_probe.py` and owned callers | Targeted source | Exact-key refusal, shared identity, last context readback, and no direct model receipt check in the probe. | Source-verified |
| Model request wire | PM-supplied upstream schema at `rust-v0.171.0` (`295eca93394bb83a6ec8e0841033f3997f97fcbd`) and `rust-v0.169.0` | Raw + SHA-256 | 0.171 adds four common required keys and the required PostModelRequest response ID. The older schema supplies the rejected shape. Status, kind and usage fields come from the pinned definitions. | Source-verified |
| Sibling key sets and observed binding | PM approval and `.tmp/hook0171-premortem.md` | Summary | The PM compared generated PreToolUse, PostToolUse and Stop key sets across both tags and reported no drift. Their live session binding passed. 143/143 PostModelRequest calls failed the old guard. Each local allowlist stays distinct. | PM-reported |
| Fixture preservation | `tests/fixtures/README.md` | Raw | Edit added one LF to the original without a final newline. Byte-write tool was denied by the role allowlist. Base64 records the exact upstream bytes for the hash check. | Experiment |
| Host dispatch | `docs/note/R3-codex-worker-parity.md:51` | Local note | Historical measured dispatch includes PostModelRequest. It does not qualify 0.171. | Documented |
| Recall | Canonical venv `recall.py build` and `search PostModelRequest` | Local output | 247 indexed files. The matching parity note is cited above. Removed the 0.012337 GB scratch database and its directory. | Experiment |

## Completion report

All pytest runs used the canonical venv through `test_slot.py`, with an asserted worktree import origin, absolute worktree `src` and basetemp, and one run at a time. Parallel runs used `-n 2 --dist loadfile`.

| Check | Result |
|---|---|
| Baseline red, new tests on `6e74b8bf` runtime | 22 failed, 1 passed, 236 deselected. Red proofs were all 18 schema-valid combinations (old guard rejected keys), old 0.169 shape (old guard admitted it), and three probe checks (the success report omitted the model receipt flag, missing receipt and injected failure were accepted). |
| Green, `test_codex_hooks.py`, `test_codex_hook_probe.py`, `test_cli_worker_codex.py`, `test_agy_round2.py`, `test_agy_round3.py` | 678 passed, 2 skipped in 131.32 s. The host lacks file-symlink privilege and the sandbox cannot read installation ACLs. |
| `test_owned_process_tree_host.py`, `test_worktree_acl.py` and scratch proof suite | 65 passed. The new probe refused the old guard with `direct host adapter failed PostModelRequest`. The owned probe test exercised the real fixed adapter behind a process double. |
| Final test-only delta | Focused `model_request or probe_fresh or context_reaches_registry` selection exited 0 after response-type derivation and annotation edits. |
| Ruff | `All checks passed!` and exact format output `6 files already formatted`. |
| Mypy | `Success: no issues found in 3 source files` for all changed runtime Python. Expanded strict check on the three test/double Python files reported 62 diagnostics in two test modules. Diff-to-line comparison found zero on added or edited lines. The repo's default mypy file list is `src/image_correction`. |

Mutants killed using scratch copies of their single changed file and focused guards: accept bool attempts, skip model thread binding, let compaction overwrite context, ignore a late `hook_failure` receipt, and accept an observation stream without a sampling receipt. No live host or provider call was made.

`not_run`: real host probe and Codex exec/resume (PM has the host); `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and digest-pin suites (no existing pin changed, new fixture SHA verified directly); configs sweep (no profile edit); full suite (task scope). The baseline static shadow run was denied because the shell target was computed; the strict diff-to-line comparison supplied the scoped static evidence. No task-owned process remains. Removed 0.259553 GB of verification scratch plus the earlier 0.012337 GB recall database. These are apparent file sizes; cumulative writes were not instrumented. Retained the two PM-supplied source schemas and pre-mortem.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Host version and subprocess deadline | `runtime.tested_codex_version`, `runtime.check_timeout_seconds` | Existing runtime validation and version/deadline check | Existing `codex_profiles.json` | `test_version_nondefault_match_mismatch_failure_and_timeout`, `test_tested_version_profile_refusal` | configurable |
| Policy and receipt location; guard input and options | `runtime.hooks.policy_dir`, `runtime.hooks.guard_config`, existing `runtime.hooks` options | Existing contained-path and option validators | Existing `codex_profiles.json` | `test_policy_and_guard_path_overrides_are_used`, `test_linked_host_policy_refused`, `test_hook_option_missing_refused`, `test_positive_options_override_and_refusal` | configurable |
| Event and usage keys, enums, nullable fields, UTF-8, attempt minimum and count types | — | Exact event keys, typed wire values; one-based protocol requires 1 | 0.171 schema and local restrictions in owned README | Matrix, exact-key property, strict values and large out-of-order attempts | protocol-bound |
| Upstream artifact tag and SHA-256 | — | Exact decoded bytes checked against approved SHA-256 | Fixture and provenance README | `test_model_request_schema_is_pinned` | artifact-bound |
| Bind event and receipt to the launch identity; refuse any failed hook; exclude compaction from sampling context | — | Equal known session/thread and matching receipt identity, with both request kinds validated | Launch and receipt contract in owned README | Known and fresh binding, late failure/missing receipt, and compaction tests | safety-bound |
| Synthetic adapter event IDs, statuses, paths and counts | — | Probe checks exact synthetic sampling receipt | Host probe only | Healthy, missing, compaction-only and failure cases | test-only |

## Handoff

- **Current status:** Ready for PM review and 0.171 host qualification. Expanded strict mypy still reports pre-existing test diagnostics outside the edited lines.
- **What was already done:** Fixed guard validation, sampling readback and host probe receipts. Updated the direct consumers, tests and owned README. The prior C7 task file was untouched.
- **What the next agent must do:** Run the documented local host probe against the root checkout as PM, then qualify the configured version under the existing gate and record the reviewed revision.
- **What must not be repeated:** Count a double as real dispatch, add an attempt ceiling or retry tracking, or rerun unchanged checks without new evidence.

## Worker completion

- [x] Changes: Implemented the 0.171 guard and receipt contract, probe, schema fixture, tests and README.
- [x] Checks: Baseline red, green importer tests, five killed mutants, old-guard probe refusal, Ruff and scoped mypy recorded above.
- [x] Cleanup: Removed owned scratch and left no owned child process. The two PM source schemas and pre-mortem remain as evidence.
- [x] Remaining: PM host qualification and revision recording. Expanded strict mypy still reports existing test diagnostics.
