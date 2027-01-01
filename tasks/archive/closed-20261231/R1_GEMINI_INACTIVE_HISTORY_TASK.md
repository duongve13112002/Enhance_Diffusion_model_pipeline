> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini inactive-planner shared-ledger startup repair

## Task brief

- **Task name:** R1-GEMINI-INACTIVE-HISTORY.
- **Responsible role:** PM implementation with independent GPT-6 Luna QA finding.
- **Task difficulty and assigned model:** Medium bounded ledger/runtime repair; PM handles directly to avoid a duplicate handoff.
- **Reasoning effort and reason:** High safety review because a correction to startup availability must not permit unauthorized paid planner calls.
- **Objective:** Let profiles with Gemini planner fallback explicitly disabled start against the shared durable ledger after Sprint 5's seventh planner call, while their configured six-call admission limit still denies every new planner reservation.
- **Current status:** `IMPLEMENTING`; independent QA reproduced a P1 with a test-owned seven-row ledger and `configs/dev.yaml` (fallback false, limit six). The runtime constructs the ledger unconditionally and currently rejects startup on historical usage above the local limit.
- **What was already done:** The one Sprint 5 evaluation profile explicitly allows nine, real ledger is seven failed/nine approved, and all other profiles remain at six. Image-edit role stays at four/five. QA finding is in `R1_GEMINI_THREE_CALL_INDEPENDENT_QA.md`.
- **Scope and affected files:** `gemini_call_ledger.py`, `requirement_runtime.py`, focused ledger/runtime tests, this task/plan/status/notes. No profile, user-controlled limit, paid-call policy, provider transport or persistent schema change.
- **Expected output:** An explicit constructor-only inactive-history mode derived from validated `gemini_fallback.enabled == false`; it permits opening a planner history above the local six-call limit but no more than the approved global nine-call safety maximum. Active fallback profiles still reject incompatible over-limit history at startup. Every reservation remains governed by the selected local limit; image role remains independently strict.
- **Acceptance criteria:** Test-owned six→seven ledger plus inactive dev profile constructs and cannot reserve planner slot eight; active fallback profile at six still fails closed; evaluation profile at nine admits only slots eight/nine; image role five/six behavior unchanged; tampered ten-row history rejected. Concurrent readers/reservations do not bypass atomic ceiling. Focused/full Windows/static gates and independent re-review pass before another provider call.
- **Constraints and security cautions:** No real ledger reset/read/write during implementation tests; no key/provider/GPU/model access. Preserve SQLite identity/generation/WAL checks and all original files. Keep Python/cache/temp project-local.
- **What must not be repeated:** Do not raise all profiles to nine, silently enable fallback, disable the paid-call ceiling, delete historical reservations or treat startup success as a provider pass.

### Configuration impact

No new user-controlled setting. Existing `requirement_planner.gemini_fallback.enabled` in `config.py` and each explicit YAML profile selects inactive versus active history behavior; existing `requirement_planner.gemini_planner_logical_call_limit` remains the admission limit. The ledger's nine-call approved safety maximum and image five-call cap are unchanged. Model/provider/endpoint/credential/path/device/resources/concurrency/inference/timeout/retry/cache/temp/output/lifecycle settings do not change. The new constructor mode is a safety invariant derived from a validated profile boolean, not a hidden user choice. Tests must cover both true/false non-default profile behavior and direct-constructor failure defaults.

## Completion report

- **Work completed:** Added a constructor-only inactive-history flag derived from validated `gemini_fallback.enabled == false`, bounded it to the approved nine-call maximum, and added a SQL guard that forbids a transport claim for a historical reservation above the selected local limit. Added direct ledger and runtime-composition regressions; independent GPT-6 Luna re-review found no remaining scoped P0–P2.
- **Result and evidence:** Focused ledger/runtime tests passed 53/one Windows symlink skip, and independent QA's adjacent run passed 163/one skip. Final stable full Windows suite passed 2,468/17 skips at 85.15% branch-aware coverage; static/type/compile/dependency/rule/diff checks passed. The actual seven-call ledger was opened through the dev profile's local six-call ledger seam without a new planner reservation. The full dev correction service still fails before that seam on separately stale SDXL capability evidence, so overall service availability is not claimed.
- **Important changes and reasons:** A valid shared history above an inactive profile's local cap must not disable Qwen/local workflows; paid-call admission remains the local cap. Active under-limit profiles, >nine history and image-role overuse still fail closed.
- **Problems, risks and remaining work:** Fresh SDXL evidence is needed for the dev service's independent setup gate. Ubuntu CI is not run for this uncommitted diff; the two remaining planner calls are held because of HTTP 400.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Inactive fallback opens over-local-limit planner history | `requirement_planner.gemini_fallback.enabled` | Strict bool; only false derives inactive-history mode, checked against global maximum nine | Dev false / R1 evaluation true | Test-owned seven-row dev runtime construction, active-six failure, ten-row tamper failure, invalid direct-mode type rejection | Safety-bound derived behavior |
| Planner admission and transport ceiling | `requirement_planner.gemini_planner_logical_call_limit` | Validated local six/nine; atomic reserve and SQL claim guards | Dev six / R1 evaluation nine | Over-local-limit new reservation raises exhausted; old seventh pending reservation cannot claim via inactive six; active nine can claim | Configurable; no value changed in this task |
| Image-edit ceiling | Separate `GeminiCallRole.IMAGE_EDIT` ledger role | Strict five-call cap unchanged | Existing profiles five | Inactive runtime can use fifth image independently; sixth still denied in adjacent ledger tests | Approved safety maximum; unchanged |

## Handoff

- **Current status:** Scoped P1 repair reviewed/tested; wider dev service still has stale SDXL evidence and Sprint 5/6 remain `TESTING`.
- **What was already done:** QA reproduction, inactive-history and SQL-claim guard, focused/full Windows checks and independent re-review.
- **What the next agent must do:** Refresh dev SDXL evidence separately when needed; run Ubuntu CI for integrated diff; keep paid planner slots held pending diagnostics.
- **What must not be repeated:** No real ledger reset, paid call, all-profile nine ceiling or weakening image accounting.
