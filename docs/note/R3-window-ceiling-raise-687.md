# R3-CEIL687: checked role-ceiling raise inside window store-transfer-649

- **Question:** how can a named Claude window raise role ceilings (decision 687: `merged_vlm` 6 → 48 inside the unchanged 5,000-call total of 649) without changing the window identity, rewriting history or hiding the ceilings in force?
- **R-IDs / decisions:** R-261; decisions 649, 664, 669, 687, 648, S23.
- **Modules:** `src/image_correction/claude_settings.py` (`ClaudeRoleCeilingRaise`, `claude_window_identity_sha256`, `claude_ceiling_raise_digest`), `src/image_correction/claude_call_ledger.py` (`_ceiling_chain`, `_check_budget_binding`, `raise_role_ceilings`), `scripts/raise_window_ceilings.py`, the four 649 overlays.
- **Verification:** code and CPU tests only (`tests/unit/test_claude_window_ceiling_raise.py`, synthetic `tmp_path` ledgers, targeted mutants). The real ledger was never opened; the real apply is `not_run` (a separate PM run with a go).

## Design

| Part | Rule |
|---|---|
| Profile | `claude.ledger.role_ceiling_raise` holds `authorizing_decision`, `window_budget_sha256` (the stored window hash), `previous_raise_sha256` (required key, `null` for the first raise) and `base` (the identity ceilings). `role_limits` and `named_escalation_role_limits` hold the raised absolute values. |
| Load checks | A named window with a migration source only; every ceiling finite, at least its base value and at most the total; at least one rises; `base` must reproduce `window_budget_sha256`. |
| Identity | The window hash is computed with `base`, so `budget_sha256`, the named pin and the SAM manifest's `ledger_budget_sha256` stay the stored 649 values. |
| Ledger | Append-only table `claude_ledger_ceiling_raises`; each row is the sha256 of canonical `{schema: "claude-role-ceiling-raise/1", window_budget_sha256, previous_raise_sha256, authorizing_decision, ceilings}`, hash-bound and chained, not signed. |
| Read | Every open re-validates the whole chain: linear from `NULL`, the window identity, a decision number, spend as an integer within the total, ceilings never below the previous row, each within the total, never below the recorded spend, exact keys and non-negative integers, the digest recomputed. The head must equal the profile's declared record. |
| Refusals | A declared raise whose `previous` is the head but not yet applied: `store_transfer_window_raise_pending`. A chain under a profile without a raise, any other head or any failed check: `store_transfer_window_unreadable`. An apply whose `previous` is not the head: `stale`. |
| Apply | One `BEGIN IMMEDIATE` transaction appends one row; meta, reservations and call-limit rows are untouched; no ledger is ever created or migrated. The dry run opens the file `mode=ro`. |

## Operator commands

`--config` is the composed runtime profile the service loads (base plus overlays, for example the `configs/*.local.yaml` the service starts with), not a raw overlay. Run from the project root with the project `.venv`:

```text
# dry run (default; read-only; no approval manifest needed)
.venv/Scripts/python.exe -B scripts/raise_window_ceilings.py --config <composed profile> --project-root .
# after the user's go: record the approved profile, then apply
.venv/Scripts/python.exe -B tools/agent-workflow/run_approval_gate.py record --run <run> --profile <composed profile> --approved-by "<date, decision 687>"
.venv/Scripts/python.exe -B scripts/raise_window_ceilings.py --config <composed profile> --project-root . --apply --run <run>
```

`--apply` runs `run_approval_gate.py check --run <run> --profile <composed profile>` (the existing checker, report on stderr) and refuses with reason `approval` unless it exits 0. Output is one JSON line: `would_apply`, `applied` or `unchanged` (exit 0), or `refused` with `profile`, `no_raise_declared`, `approval`, `stale` or `ledger` (exit 1).

## Sequencing (Q5)

Once the four overlays with the raise are committed, every open of the window under them refuses with `store_transfer_window_raise_pending` until the real apply. After the apply, a profile without the raise (for example the demo `.local` copies) is refused as unreadable until it carries the same block.

## SAM manifest window size (review F4)

`load_named_sam_manifest` passes `named_escalation_role_limits.sam_concept // attempts_per_call` as `window_calls`; `parse_job_manifest` uses it only as the upper bound on the number of listed jobs (`job_manifest.py:145`). Under this build `sam_concept` stays 4 (base and raised) and `sdk_max_retries` is 0, so the value is 4 before and after. No committed profile declares `claude.escalation.named_sam_concept`. A later `sam_concept` raise changes that bound without a pin on the raised value; review it then.

## Uncertainties

- The chain is hash-bound, not signed: a writer with file access could forge a self-consistent chain; the profile's declared head and the PM's approval gate are the guard.
- The concurrency test uses two threads with separate connections, not two processes (`BEGIN IMMEDIATE` locks per connection).
