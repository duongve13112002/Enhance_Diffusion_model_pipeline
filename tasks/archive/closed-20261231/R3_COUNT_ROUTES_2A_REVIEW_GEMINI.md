> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-COUNT-ROUTES Slice 2a (Claude Count Verification Route)

- **Reviewer:** Independent Reviewer (Gemini family)
- **Target:** R3-COUNT-ROUTES slice 2a (paid-call Claude count qualification path)
- **Scope:** `notes/delta.diff`, `tasks/R3_COUNT_ROUTES_TASK.md`, `tasks/DECISIONS_INDEX.md` (decisions 313, 316, 318, 321, 322, 323)
- **Gate:** Real-money 190-trial Claude Haiku count qualification run (`scripts/count_verifier_qualification.py run --route claude`)

---

## 1. Executive Verdict & Operational Clearance

**VERDICT: ACCEPT (with explicit runbook conditions)**

**Safe to run the 190-trial paid run: YES, under the following validated operational conditions:**
1. **Retries:** Profile `claude.sdk_max_retries` MUST be `0` (the committed profile default; see Finding F-01).
2. **Day Caps:** The run-only profile MUST configure both `claude.escalation.budget.max_calls_per_day: 270` and `claude.escalation.budget.max_calls_per_key_per_day: 270` per Decision 321 (see Finding F-02).
3. **Rolling Window:** The rolling 24-hour ledger window must have $\le 80$ calls spent prior to dispatch (currently 75 spent, leaving $195 \ge 190$ available calls).
4. **Concurrency:** Concurrency must remain at the default of `1` (one call in flight; do not pass `--concurrency > 1`).
5. **Confirmation:** The CLI invocation must include `--confirm-live`.

---

## 2. Review Coverage Table (Decision 112)

| Dimension | Scope / Component Checked | Status | Notes / Findings |
|---|---|---|---|
| **Spend Preflight & Guard** | `ClaudeCallLedger.escalation_batch_capacity`, `ClaudeCountReader.batch_capacity`, `usd_calls` | **CLEAN / CONDITIONAL** | Exact worst-case token & USD evaluation; exact boundary comparison ($195 \ge 190$). F-01 (SDK retries), F-02 (per-key day cap). |
| **Crash & Ledger Consistency** | SQLite transaction boundary, reservation lifecycle (`claude_call_reservations`), recovery | **CLEAN** | Reservations made in `reserved`/`dispatched` state count against `day_spent`; crash mid-run cannot double-spend or exceed caps. |
| **Off-by-One Arithmetic** | Ledger day spent count, rolling window timestamp calculation (`now - window`), 190/195/270 boundary | **CLEAN** | Mathematical boundary verified: $270 - 75 = 195$; `day_calls_left < calls` cleanly rejects $\ge 196$, accepts $\le 195$. |
| **Fail-Closed Abort** | `CountRouteStopError`, `ClaudeCountBudgetRefusedError`, `command_run`, `ExceptionGroup` unwrapping | **CLEAN** | Refused call mid-run aborts immediately with no report written, JSON error on stderr, exit code 2. |
| **Attestation Gate (CR1/CR2)** | `COUNT_ATTEST_READER_ROUTES` in `config.py`, `_verify_count_qualification` | **CLEAN** | Attestation restricted strictly to `frozenset({"vlm"})`; `claude` route cannot attest (`ConfigurationError` on `use: attest`). |
| **Role & Trigger Pairing (CR6)** | `escalation_label_admitted`, triple-layer checks (client, controller, ledger) | **CLEAN** | `(role == "count") == (trigger == "primary_count_route")` enforced across all three layers before call and at settlement. |
| **Model Approval & Pricing** | `claude.approved_model_ids`, model ID regex validation, USD price table verification | **CLEAN** | Model must be in approved list, client/escalation/count model IDs must match and have an active USD price row. |
| **Report Identity & Binding** | `claude_route_identity`, `CLAUDE_ROUTE_FIELDS`, prompt fingerprints | **CLEAN** | Binds model ID, prompt revision, SDK revision, structured response schema, client sampling/tokens, and case set digest. |
| **Report Correctness & Metrics** | `TrialRow`, `_failed_call_row`, `CountQualificationReport`, per-language breakdown | **CLEAN** | Refused/failed calls never count as valid readings; report includes false attestations, exact counts, latency, and language subsets. |
| **Config Audit & Decisions 315/322** | Absence of source clamps, removal of single-value `Literal["claude-haiku-5-5"]` | **CLEAN** | Model IDs and budgets are validated profile fields; no unclassified source literals. |
| **Secrets & Transport Isolation** | SecretLoader isolation, credential loading time | **CLEAN** | Preflight is inert (no secrets read, no network calls); API key loaded strictly at execution time in project Python. |
| **Workspace File Availability** | Local disk verification of workspace paths | **NOTE** | `notes/brief.md`, `notes/delta.diff`, `tasks/R3_COUNT_ROUTES_TASK.md`, `tasks/DECISIONS_INDEX.md` verified. Unbundled workspace files noted as not checked on disk; diff analyzed in full. |

---

## 3. Findings & Technical Probes

### [F-01] Decision 321(2) SDK Retries Worst-Case Multiplier Unhandled in Batch Preflight
- **Severity:** P2 (Non-blocking for today's run under condition `sdk_max_retries == 0`)
- **File & Line:** `src/image_correction/claude_count_route.py:545-562`, `src/image_correction/claude_call_ledger.py:263-288`
- **Probe / Reasoned Evidence:**
  Inspection of `ClaudeCountReader.usd_calls` and `batch_capacity`:
  ```python
  # claude_count_route.py:545
  calls.append(ClaudeUsdCall(client.settings.model_id, upper, client.settings.max_output_tokens, ...))
  ...
  # claude_call_ledger.py:287
  return EscalationBatchCapacity(
      calls=len(calls),
      day_calls_left=max(0, budget.max_calls_per_day - int(day_spent)),
      ...
  )
  ```
  `calls` is constructed with exactly one `ClaudeUsdCall` per trial request ($N=190$). If a profile configures `claude.sdk_max_retries: R` ($R > 0$), Anthropic's SDK can execute up to $1 + R$ HTTP attempts per request upon 429/500 errors.
- **Observed:** Preflight tests only $N$ calls against `day_calls_left` and prices USD for $N$ calls.
- **Expected:** Per Decision 321(2), when $R > 0$, preflight and ledger reservation should reserve the worst case $(1 + R) \times N$ calls and USD cost.
- **Impact:** If $R > 0$, invisible SDK retries could exceed the daily call cap or monthly credit.
- **Mitigation / Condition:** For today's qualification run, the profile sets `sdk_max_retries: 0` (no SDK retries). Condition 1 guarantees safety.
- **Minimal Fix (for post-2a follow-up):** In `usd_calls`, if `client.settings.sdk_max_retries > 0`, multiply the call count and USD cost by `(1 + client.settings.sdk_max_retries)` or assert `sdk_max_retries == 0` during batch preflight.

---

### [F-02] Batch Capacity Omits Per-Key Day Cap in `day_calls_left`
- **Severity:** P3 (Non-blocking; informational / edge-case)
- **File & Line:** `src/image_correction/claude_call_ledger.py:288`
- **Probe / Reasoned Evidence:**
  ```python
  day_calls_left=max(0, budget.max_calls_per_day - int(day_spent))
  ```
  `ClaudeEscalationBudget` specifies both `max_calls_per_day` (fleet total) and `max_calls_per_key_per_day` (per API key). Preflight is intentionally inert and does not load `.secrets/` (cannot compute the active key hash). It evaluates headroom against `budget.max_calls_per_day`.
- **Observed:** If a profile specifies asymmetrical caps where `max_calls_per_key_per_day < max_calls_per_day` (e.g., key cap 25, day cap 270), preflight could pass 190 calls against the total cap 270, but dispatch would fail at call 25 when the key cap is reached.
- **Expected:** Headroom calculation for a single-key batch runner should be bounded by `min(budget.max_calls_per_day, budget.max_calls_per_key_per_day)`.
- **Impact:** Nil for today's run, because Decision 321 explicitly requires both caps to be set to 270 (`max_calls_per_day: 270` and `max_calls_per_key_per_day: 270`).
- **Minimal Fix:** Update line 288 to:
  ```python
  effective_day_cap = min(budget.max_calls_per_day, budget.max_calls_per_key_per_day)
  day_calls_left=max(0, effective_day_cap - int(day_spent))
  ```

---

### [F-03] Verification of Safe Preflight Refusal and Mid-Run Abort
- **Severity:** Clean / Verified Property
- **File & Line:** `scripts/count_verifier_qualification.py:83-92, 148-156`, `src/image_correction/count_qualification.py:1548-1555`
- **Probe / Reasoned Evidence:**
  When `reader.batch_capacity` indicates `refusal is not None`:
  1. `_claude_reader.preflight` raises `CountQualificationError`.
  2. `command_run` catches `CountQualificationError` and routes to `_refused(error)`.
  3. `_refused` outputs JSON error to `sys.stderr` and returns exit code `2`.
  4. No report file is written (`write_report` is bypassed).
  If a budget refusal occurs mid-run during worker execution:
  1. `ClaudeCountReader.verify_live` detects `budget_refusal(error)` and raises `ClaudeCountBudgetRefusedError`.
  2. `run_qualification` catches `ExceptionGroup`, identifies `isinstance(first, CountRouteStopError)`, and re-raises `CountQualificationError("the run stopped at a refused route call...")`.
  3. `command_run` exits with code `2` with no report written.
- **Impact:** Satisfies requirement: "a refused call stops the run (exit 2, no report)".

---

### [F-04] Verification of Strict Attestation Prohibition in Slice 2a
- **Severity:** Clean / Verified Invariant
- **File & Line:** `src/image_correction/config.py:1067, 1216-1221`
- **Probe / Reasoned Evidence:**
  ```python
  COUNT_ATTEST_READER_ROUTES: Final[frozenset[str]] = frozenset({"vlm"})
  ...
  if block.route not in COUNT_ATTEST_READER_ROUTES:
      raise ConfigurationError(
          f"{label}: count route {block.route} has no production reader in this build "
          "(R3-COUNT-ROUTES slice 2); use qualify_only"
      )
  ```
- **Impact:** Decision 309 compliance verified. Even after a successful qualification run, profiles cannot use `route: claude` with `use: attest`.

---

## 4. Configuration Audit for Changed Lines

| Config Path / Literal | Target Scope | Validation / Rule | Allowed Class | Status & Test Evidence |
|---|---|---|---|---|
| `claude.approved_model_ids` | Claude models | `tuple[str, ...]`, min 1, regex `^claude-[a-z0-9.-]{3,64}$`, no duplicates | `configurable` | PASS (`test_approved_model_ids_override_and_refusals`) |
| `claude.escalation.model_id` | Escalation model | Must be in `approved_model_ids`, matches `claude.model_id` | `configurable` | PASS (`test_an_approved_escalation_model_override`) |
| `claude.escalation.roles.count.enabled` | Ledger count role | `StrictBool`, enabled iff Claude count route/counter is configured | `configurable` | PASS (`test_a_claude_counter_needs_the_labelled_count_budget`) |
| `count_verification.claude.model_id` | Count verifier model | Must match `claude.model_id`, approved and priced | `configurable` | PASS (`test_the_count_model_must_be_the_approved_client_model`) |
| `count_verification.claude.max_calls_per_job` | Per-job call budget | $1 \le \text{cap} \le \text{escalation.budget.max_calls_per_job}$ | `configurable` | PASS (`test_a_claude_counter_needs_the_labelled_count_budget`) |
| `run --concurrency` | CLI runner concurrency | Integer $1..64$. Default `None` $\rightarrow 1$ for `claude` | `configurable` (`default 1: safety-bound`) | PASS (`test_the_script_runs_claude_one_call_at_a_time_after_its_preflight`) |
| `CLAUDE_COUNT_ROLE` (`"count"`) | Ledger wire vocabulary | Fixed protocol token | `protocol-bound` | PASS (`test_the_label_pairing_admits_exactly_count_with_its_primary_route`) |
| `CLAUDE_COUNT_TRIGGER` (`"primary_count_route"`) | Ledger trigger vocabulary | Fixed protocol token | `protocol-bound` | PASS (`test_the_label_pairing_admits_exactly_count_with_its_primary_route`) |
| `CLAUDE_COUNT_PROTOCOL` (`"observation_first_v1"`) | Verifier protocol | Typed count observation protocol | `protocol-bound` | PASS (`test_the_claude_route_identity_binds_model_protocol_label_and_client_fields`) |
| `COUNT_ATTEST_READER_ROUTES` (`frozenset({"vlm"})`) | Build capability map | Gate for attestation capability | `protocol-bound` | PASS (`test_every_route_loads_for_qualification_and_never_attests`) |

---

## 5. Review Conclusion

Slice 2a is thoroughly engineered with defense-in-depth:
- Inert preflight protects funds by pricing all 190 images and prompts before making any network calls.
- Triple-layer validation binds the role and label at the client, controller, and ledger level.
- Mid-run crash or refusal fail-closed leaves the ledger consistent and stops the run with exit code 2 and no report written.
- Attestation in production is cleanly gated off until slice 2 lands.

With profile settings confirming `sdk_max_retries: 0` and both day caps at `270`, the code is **CLEAN, SOUND, and APPROVED for the live 190-trial qualification run**.
