> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

### QA round 1 configuration impact

No deployment settings or profiles change. Field presence, equal root identity and receipt type rules are protocol and authority invariants. The 0.171 artifact and digest are unchanged. Probe teardown uses the exact paths allocated for that probe.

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

## QA round 1 (R-261)

1. Replayed the review against `a9a8720c` with tracked regression tests.
   Result: 47 failures and 36 passing controls. The old guard refused nonempty subagent values and every Stop variant, but admitted falsy tool-event markers and empty model-event markers.
2. Bound all PostModelRequest events to the root session, narrowed receipt types and hardened teardown.
   Result: all four hooks reject either subagent field by presence. Only sampling may produce context. Teardown registers each owned path before use and publishes success after cleanup.
3. Ran the hook and importer suites, fixed-line mutants and static checks.
   Result: the QA regressions passed. Removed the QA scratch directory.

| Finding | Disposition |
|---|---|
| Gemini P1 / F3 | Baseline admitted empty strings in PreToolUse, PostToolUse and PostModelRequest, and other falsy values in both tool events. Removed the event-level optional-key allowance. Every kind now rejects both metadata fields for all tested JSON value types. |
| F1 | Both fresh mismatches reached receipt writes on the baseline. Root thread and session equality is now unconditional. The known-policy equality check and receipt readback binding remain. |
| F2 | All 12 compaction matrix cases wrote a context receipt on the baseline. Neither compaction writes a receipt now. The reader also refuses compaction-labelled context and unknown receipt types. |
| F4 | Receipt and canary unlink doubles each reproduced an interrupted cleanup. Two cleanup stacks run every file unlink and attempt folder removal. The probe publishes a report after teardown succeeds. |
| F5 | The baseline lacked the live checklist item and already refused null metadata. The refusal remains, with explicit live qualification below. |
| Fixed refusal text | Baseline echoed a tool-validation exception and exposed the observer exception class. Replies and hook-failure receipts use fixed messages. Readback identifies an admitted event using fixed messages and disregards receipt reason text. |

### Schema and receipt sweep

| Path | Pinned evidence and checked variants |
|---|---|
| PreToolUse / PostToolUse | `hook_runtime.rust-v0.171.0.rs:207–211,327–331` supplies the shared subagent context. `common.rust-v0.171.0.rs:17–22` defines its two fields, and `hook_runtime.rust-v0.171.0.rs:1100–1107` sets the agent ID from the subagent thread. Both tool shapes exclude these optional fields. Session, turn and tool-use IDs remain required. |
| Stop | `hook_runtime.rust-v0.171.0.rs:383–416` chooses Stop for root turns and SubagentStop for thread-spawned turns. The Stop shape has no optional root identity fields. Assistant message and transcript nullability on this sibling remain unchanged. |
| PostModelRequest | The supplied model-request schema defines optional `agent_id` and `agent_type` at lines 127–132 and excludes them from required lines 166–175. Session and thread are required at lines 152–174. `response_id` is required nullable at lines 94–102 and 116–122. `cache_write_input_tokens` at lines 32–37 is optional usage, independent of identity. |
| Guard policy and tool validators | `load_policy` anchors launch ID and policy root. Exact event shape applies before tool, Stop or observer dispatch. Tool options such as image detail and reference input carry no optional thread identity. |
| Receipt types | `context` requires sampling and root session/thread. `image_expected` comes from PreToolUse and `image` comes from image PostToolUse. Valid compaction writes neither. Invalid observations can write `hook_failure`, which the probe and readback refuse. Stop continuation uses a separate once-per-launch marker. |

The three sibling generated JSON files were not supplied in this worktree. The sibling sweep uses the pinned Rust and the PM's previous key-set comparison. The 0.171 fixture bytes and digest remain unchanged.

### QA configuration audit

| Behavior | Validated config path | Validation | Example/profile | Override/refusal evidence | Class |
|---|---|---|---|---|---|
| Event/receipt vocabulary and fixed denial messages | None | Exact root event shape, sampling context, fixed messages for admitted failure categories | Owned README and pinned schema | Schema matrix, invalid context records and fixed-denial regressions | protocol-bound |
| Root identity and subagent exclusion | None | Both IDs match and bind to known launch identity. Both optional subagent keys refuse by presence. | Root launch policy | Fresh/known binding and four-event marker matrix | safety-bound |
| Probe teardown | Existing policy/scratch paths | Exact owned paths and independent cleanup callbacks | Existing host probe profiles | Receipt and canary unlink doubles and missing/compaction-only receipt probes | safety-bound |
| Artifact identity | None | Original tag and SHA-256 checked in fixture test | Existing 0.171 fixture | Artifact digest and 0.169 rejection | artifact-bound |
| Synthetic events and injected unlink failures | None | Owned test fixture values | Probe tests | Positive, missing, compaction-only, failure and unlink cases | test-only |

### PM live-host checklist

- [ ] Verify non-null PostModelRequest transcript metadata on fresh and resumed Codex 0.171 turns without opening the transcript. Record that root session and thread IDs match.

### QA verification

- Confirmed worktree import origin and ran one pytest command at a time through canonical `test_slot.py`. Red used the new assertions against `a9a8720c` before runtime edits. It gave 47 failures and 36 controls. F5 uses the absent baseline checklist as its red evidence and verifies that the earlier code already refused null.
- Green with `-n 2 --dist loadfile` on `test_codex_hooks.py`, `test_codex_hook_probe.py`, `test_cli_worker_codex.py`, `test_agy_round2.py`, `test_agy_round3.py`, `test_owned_process_tree_host.py` and `test_worktree_acl.py`: **809 passed, 2 skipped** in 119.75 s. The skips were host symlink privilege and installation ACL access.
- Five scratch mutants killed: re-admit optional subagent fields, allow fresh mismatched IDs, emit compaction context, accept compaction in the reader and echo a denial exception. The reader's initial scratch import refused the displaced native authority. Its focused replay executed only the mutated reader with normal dependencies and passed. The F5 checklist and baseline-null proof passed.
- Ruff printed `All checks passed!` with exact format output `5 files already formatted`. Strict runtime mypy printed `Success: no issues found in 3 source files`. Applying the same strict settings to both test files reported 61 existing diagnostics, with zero on edited or added lines.
- `not_run`: real installed probe and live exec/resume await the PM. The optional configuration, hash-scope, JSON-depth, digest-pin and application configs sweeps were outside scope because neither the pin nor an application profile changed. The named hook suite verified the existing fixture digest.
- Removed **0.234508 GB** of apparent QA scratch file bytes. Cumulative writes were unmeasured. The PM evidence in the parent directory remains. No owned process remains. This round changed only HOOK-0171 files and its own section of the shared README.

## Handoff

- **Current status:** QA fixes ready for PM installation and 0.171 qualification. Expanded strict mypy reports existing test diagnostics outside the edited lines.
- **What was already done:** Resolved Gemini P1 and F1–F5. Verified red/green cases, five mutants, the audit and the F5 checklist.
- **What the next agent must do:** Run the root host probe, qualify fresh exec and resume with the F5 checklist and record the reviewed revision.
- **What must not be repeated:** Accept optional subagent identity fields, count compaction as sampling or use test doubles as live dispatch evidence.

## Worker completion

- [x] Changes: Completed HOOK-0171 QA guard identity, compaction receipts, fixed denials and probe cleanup changes.
- [x] Checks: 47 red cases, 809 green tests, five killed mutants and runtime static checks. Existing test typing diagnostics are recorded above.
- [x] Cleanup: Removed 0.234508 GB of QA scratch. Retained the supplied PM evidence and left no owned process running.
- [x] Remaining: PM installation, host proof of root identity and non-null transcript metadata, and revision recording.
