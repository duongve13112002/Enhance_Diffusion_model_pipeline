> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-GEMINI attempt 1: first review (Claude Opus 5.5, effort high)

Scope: `git diff 101b3d1 HEAD` (commit `4237240`), worktree `.tmp/worktrees/r3-gen-gemini`. Reviewer did not write the code. No live call, no credential read, no `.secrets/` access.

## Verdict

**Returned (3 blocking P2 findings).** The no-reference default, the refusal without `allow_cloud`, the up-front budget checks, credential handling and the config audit hold. Rights in `rights_checked` mode (F1, F2) and the accounting of `n` paid calls when one fails (F3) produce concrete wrong results. All three are reproduced with the task's own test doubles.

## Blocking findings

### F1 (P2, authorization): `rights_checked` sends a reference that has no model-input right

- **Where:** `src/image_correction/gemini_generator.py:247-267` (`_withhold_reason`); carrier `:102-124` has no role.
- **Steps:** use `build(cloud_references="rights_checked")` from the test module and offer `reference("ref-verify-only", granted=frozenset({RightsAction.SEND_TO_CLOUD}))`, then call `generate("a mug", job_id="job-r", references=(ref,))`.
- **Observed:** the request input is `['image', 'text']` and lineage `sent` lists the reference. **Expected:** the reference is withheld, and only the text is sent.
- **Why it matters:** `SEND_TO_CLOUD` allows the transfer, not use as a model input. The project already requires that right for references that condition a model: local generation retrieval admits only the editor projection (`generation_references.py:9-10`: "rights and role allow it as a model input"), and `reference_bundles.py:410-415` checks `USE_AS_EDITOR_INPUT` plus an editor role. A reference with cloud-transfer rights but verification-only rights would condition a paid cloud generation and be recorded as legitimately `sent`. The test constant `CLOUD_OK` (`tests/unit/test_gemini_generator.py:78`) always grants both rights, which hides the gap.
- **Minimal fix:** in `_withhold_reason`, also require `RightsAction.USE_AS_EDITOR_INPUT in rights.granted_actions` (new reason, e.g. `model_input_rights_not_granted`). Either let `GeminiReference` carry the reference role and allowlist `_EDITOR_ROLES`, or document that only editor-projection entries may be built into a `GeminiReference`. Add the transfer-only case to the Hypothesis property and to `test_rights_checked_sends_only_references_with_cloud_rights`.
- **Evidence:** reproduced (probe `test_probe_cloud_rights_without_model_input_right`).
- **Class:** authorization (allowlist gap: the transfer right is checked, the use right is not). **Sibling sweep:** the retention and expiry gates are checked (see F2 for expiry). `CREATE_DERIVATIVE` is not required anywhere for editor inputs today, so it is not a finding; it is a product question (see Notes). `PUBLISH_OUTPUT` is outside this module's scope.

### F2 (P2, authorization / rights expiry): the rights horizon covers one call, but queued calls and retries run later

- **Where:** `gemini_generator.py:232` (the horizon `now + request_timeout_seconds` is computed once in `partition_references`), `:322-328` (`n` calls gated by the semaphore at `:383`) and `:389` (up to `max_transport_attempts` attempts). No rights check runs again before a later dispatch.
- **Steps:** use `max_concurrent_requests=1`, `max_calls_per_job=4`, `cloud_references=rights_checked` and a reference that expires at `NOW + request_timeout_seconds + 20 s`. Use a clock that is frozen until the first dispatch and then advances 1000 simulated seconds per real second, plus a transport delay of 0.1 s. Call `generate(..., n=4, references=(ref,))`.
- **Observed:** the dispatches run at 12:00:00, 12:02:05, 12:04:10 and 12:06:30, and the rights expire at 12:03:20. The 3rd and 4th requests still carry the image block. **Expected:** no reference bytes are sent after the frozen expiry.
- **Why it matters:** the reference is sent to the cloud after its rights have expired. The worst-case end of the request is about `ceil(n / max_concurrent_requests) × max_transport_attempts × request_timeout_seconds`, not one timeout.
- **Minimal fix:** compute the horizon from that worst case (or from a configured job deadline), and/or check `expires_at > clock() + request_timeout_seconds` again inside `_one_call`, after the semaphore and before each attempt. A re-check that fails must fail the request (not withhold), because the roster is already fixed. Add a test with a moving clock.
- **Evidence:** reproduced (probe `test_probe_rights_expire_before_a_queued_call`).
- **Class:** time-of-check versus time-of-use on rights. **Sibling sweep:** retries (same path, worse), GEN-RETRIEVAL's bundle horizon (out of scope; it checks against the job horizon) and the 429 retry delay (none; immediate).

### F3 (P2, paid-call accounting): when one of `n` calls fails, more calls are still paid, the status is wrong and the egress record is lost

One root cause: the `n` calls are reserved and dispatched one by one under `asyncio.gather(return_exceptions=True)` (`:322-335`), and the result is all-or-nothing.

- **(a) A failed request keeps dispatching paid calls.**
  - Steps: `n=4`, `max_concurrent_requests=1`, and the transport script is `[APIError(400), ok, ok, ok]`.
  - Observed: 4 provider calls and `used == 4`, then `GeminiGeneratorError` with no image. Expected: once the request has failed, no new call starts. Three paid calls are made whose output is certain to be discarded.
  - Reproduced (`test_probe_doomed_request_keeps_dispatching`).
- **(b) A concurrency race reports `refused` after a paid call.**
  - Steps: `max_calls_total=3`, `max_calls_per_job=2`, and two concurrent `generate(n=2)` on one instance. Both pass the non-atomic pre-check at `:313-316`.
  - Observed: `[('cloud_budget_exhausted', 'refused')]` with `calls == 3` and `used == 3`, so one of job B's calls was dispatched and paid, and its image was discarded. Expected: `refused` means "before any provider call" (`:93-95`). Either nothing was dispatched, or the status is `failed`.
  - Reproduced (`test_probe_race_reports_refused_after_paid_call`). The existing `test_concurrent_jobs_cannot_overspend_the_total` checks only the reason, not the status or the dispatch count.
- **(c) A failed request leaves no record of what left the machine.**
  - Path: `:329-335` raise a payload-free `GeminiGeneratorError`. The lineage (`sent` and `withheld` hashes) and the response ids of calls that succeeded exist only in the success dict (`:355-374`), and the ledger stores only the logical-call hash and state.
  - Wrong result: in `rights_checked` mode, a request that fails after dispatching has sent reference bytes to Gemini with no record of which reference hashes left. This contradicts module invariant 3 ("Every offered reference gets exactly one recorded outcome").
  - Reasoned from the code path above.
- **Minimal fix (one change for a-c):**
  1. Reserve all `n` logical calls before any dispatch, so that exhaustion is found while nothing has been sent. Slots that were reserved but never dispatched stay counted, which fails closed.
  2. Use a shared failure flag (or `asyncio.TaskGroup`) so that no new attempt starts after the first failure.
  3. Set `status="failed"` whenever any call was claimed.
  4. Attach the lineage and the dispatched count to the failure (hashes and counts only, no payload).
- **Tests:** add tests for (a) and (b), and assert the lineage on failure.
- **Class:** partial failure of `n` paid calls. **Sibling sweep:** a cancellation in the middle of `n` (also leaves no lineage; same fix), 429 retries (one logical call, correct), and resubmitting a `job_id` (correctly refused; any further indexes up to `n` are still dispatched and discarded, which is covered by fix 2).

## Non-blocking (P3)

| ID | Where | Finding | Evidence | Fix |
|---|---|---|---|---|
| P3-1 | `gemini_generator.py:287-296`, `:341` | A prompt with a lone surrogate (`"a cat \ud800"`) passes validation. With the doubles, the call is dispatched and paid, and then a raw `UnicodeEncodeError` escapes `generate` (not a fixed code). With the real SDK, encoding fails after the reservation is claimed, which uses up one slot. | reproduced (double) / reasoned (SDK) | Add `prompt.encode("utf-8")` to the request validation (`gemini_request_invalid`). |
| P3-2 | `gemini_generator.py:167-210` | `GeminiGenerator.from_resolved` (the production construction path) has no test. Mutant MR1 (drop `generation_limit=`) **survived** 177 tests. A probe shows the path works today (it builds, generates and refuses with `cloud_not_allowed`). | reproduced | Add a `from_resolved` test: success, `allow_cloud` false, wrong kind, no planner. |
| P3-3 | `gemini_generator.py:303` | A reference of exactly `max_reference_image_bytes` is never tested as accepted. Mutant MR3 (`>` to `>=`) **survived**. The error would be over-strict (fail-closed). | reproduced | Add a test that accepts a reference of exactly the limit. |
| P3-4 | `gemini_generator.py:197-203`, `gemini_call_ledger.py:688-691` | If an operator lowers `max_calls_total` below the durable usage, `from_resolved` raises a raw `GeminiCallLedgerError`, not a fixed `cloud_budget_exhausted` (fails closed). | reasoned | Map `GeminiCallLedgerError` at construction to a fixed reason. |

## Notes (not findings)

- **Binding of rights to a reference:** `GeminiReference` pairs any `AutoBundleRights` with any bytes. `payload_sha256` is recorded but not verified against a bundle entry. GEN-PIPELINE must build references only from frozen bundle entries with `entry.blob.blob_id == sha256` (the check at `knowledge_auto_bundles.py:1155-1166`). Residual for GEN-PIPELINE.
- **`max_calls_total` instead of `max_calls_per_day` (N078 lines 161, 204):** truthful and fail-closed. The overlay comment says "Durable ceiling over the life of the ledger file", the ledger never deletes reservations (`_used_sync` counts every row), and the ceiling must equal the configuration (`:152`). The semantics differ from per-day, which the author recorded as a pending user decision. The ledger sits under `.tmp/`, like the planner ledger; CLAUDE.md section 6 protects ledgers from cleanup.
- **Concurrency limit:** the semaphore belongs to one instance. GEN-PIPELINE should hold one `GeminiGenerator` per registry entry, or `max_concurrent_requests` is not global.
- **Product question for the user:** should a cloud generation reference also need `CREATE_DERIVATIVE`? It is not required anywhere today.

## Coverage

| Dimension | Result |
|---|---|
| Research evidence (google-genai 2.23.0) | Spot-checked in `.venv` source: `version.py:16` = 2.23.0, `_gaos/google_genai.py:396` `create(*, request=None, ...)`, `_CREATE_BODY_KEYS` plus `TypeError` (`:1089-1108`), the input union (str / content list) and the `image_size` / `mime_type` response format. Consistent with the table. No finding. |
| Refusal without `allow_cloud` | Constructor `:144`, `from_resolved` `:195`, config validator (`config.py` `validate_gemini_generator_boundary`); a probe confirmed `cloud_not_allowed`. No finding. |
| Budget before credential or call, no fallback | The per-job and total checks run before `SecretLoader.load` (`:297-320`), `select_generator` has no fallback, and the per-job cap is truthful (logical ids use indexes `< n ≤ max_calls_per_job`). Race and partial failure: F3. |
| `cloud_references: forbidden` | Every reference is withheld with its hash and only a text block is sent. A prompt index together with withheld references is refused. No other path sends bytes (`_input_blocks` receives only `sent`). No finding. |
| `rights_checked` | F1 (missing use right) and F2 (expiry horizon); binding residual in Notes. |
| Credential handling | Project `SecretLoader` only, `LoadedSecret` repr redacted, fixed error codes with `from None`, `__repr__` redacted, and `GOOGLE_GENAI_DEBUG` refused when bytes are sent. No finding. |
| Ledger GENERATION role and caps | Role off unless a limit is set, bounded at 1000, ceiling equal to the configured total, idempotent per logical id, never paid twice. Accounting on failure: F3; construction error: P3-4. |
| Partial failure of `n` calls | F3 (a, b, c). |
| Config audit | Every field required, validated, present in the overlay and the factory, with override and refusal rows. Literal classes are acceptable. The separate-ledger and key-ownership checks were inspected. No finding. |
| Committed profiles | `test_committed_profiles_register_no_gemini_generator` and `test_auto_reference_off_golden.py` pass. No regression. |
| Security and secrets | No secret is read or logged. Tests use a dummy key. No finding. |
| Lifecycle and cleanup | The client is closed in `finally`, settlement cannot be abandoned, and cancellation is tested. No finding. |
| Tests and docs | P3-2 and P3-3. Docs are deferred to acceptance (lean delivery). |

## Checks run (slot limiter, `-n 2`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin = worktree `src`)

- `test_gemini_generator.py` and `test_generation_registry.py` with `--hypothesis-profile=explore`: **239 passed** (190 s); the explore profile found no property failure.
- `test_gemini_call_ledger.py`, `test_image_generation.py`, `test_image_generation_fix_round.py`, `test_image_generation_followup.py` and `test_auto_reference_off_golden.py`: **450 passed, 1 skipped** (no directory symlinks on this host).
- Probes (copied tree, test doubles only): F1, F2, F3a, F3b and P3-1 reproduced. The `from_resolved` probe passed.
- Mutants (copied tree, `test_gemini_generator.py -x -n 2`):
  - MR1 (drop `generation_limit=` in `from_resolved`): **survived**.
  - MR2 (rights horizon without the timeout): killed.
  - MR3 (per-reference bytes `>` to `>=`): **survived**.
- `not_run`:
  - ruff and mypy: no suspicion (decision 111).
  - Full suite: CI is canonical.
  - Live Gemini: forbidden without user permission.
  - The author's 16 mutants were not replayed (their targets are unchanged).
- Cleanup: the scratch tree `.tmp/gen-gemini-review` (45 MB) and the Hypothesis cache and empty `.tmp/tests` directory that my runs created were removed. Nothing is left running. The only remaining change is this file (untracked, not staged).
