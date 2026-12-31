> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-READY a2 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-10)

Saved by the PM from the reviewer's reply. Reviewed `422a5f5..3f5c440` (a2 `f7efce4` plus the PM D7 fix). Verdict: **FAIL** (one P2). Second reviewer (Gemini): FAIL D7, fixed by the PM in `3f5c440`.

## Findings
| ID | Sev | Where | Bug class and probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|
| F1 | P2 | `vast_host.py:1749-1754` (run_plan dependency gate); `tasks/R3_VAST_READY_TASK.md:321` | Sibling of D7: `--only` silently does nothing. `run-plan --dry-run --project-root <wt> --host-profile configs/vast/l40s-host.json --config x --only plan-qwen-verify` (also `--only layout`) | `NOT_RUN plan-qwen-verify: dependency_plan-doctor_not_passed`, exit 0 (`layout`: `dependency_prereqs_not_passed`). Every step with `depends_on` (about 22 of 38 L40S steps, incl. `plan-qwen-live`, `plan-flux-service`) cannot be rerun, exit 0. Expected: the named step runs, as the plan doc says | With `--only`, ignore dependencies outside the selected set (or an explicit `--ignore-deps`); test | reproduced |
| F2 | P3 | `test_vast_host.py:712-717`, `vast_host.py:2052`, `run_plan.sh:19,68` | D7 fix has three layers, only `select_steps` tested | M1 (phase default `"plan"` with `--only`) and M2 (`run_plan.sh PHASE="plan"`) survive; behaviour correct by probe | CLI-level `run-plan --dry-run --only serve-sglang` test and a `run_plan.sh --dry-run --only` test | reproduced |
| F3 | P3 | `common.sh:341-359` `stop_group`, `vast_host.py:2157-2186` `stop_group_by_pid`, `:1515` | Teardown escalation keyed on the leader pid only: leader exits on SIGTERM, a group member lingers, no SIGKILL; also run_plan's grace (30 s) equals the script's per-group grace and run_plan kills bash first, so a SIGTERM-ignoring server can be orphaned | Surviving worker keeps VRAM, `gpu-free` fails, later GPU steps `previous_runtime_not_released` | Always `kill -KILL -- -$pid` after the grace loop; runner grace longer than the sum of the script's graces | reasoned |
| F4 | P3 | `serve_common.sh` (`serve_lifecycle`, `lc_cleanup`, `lc_install_traps`) | Non-dry-run lifecycle untested (trap cleanup, key removal and log redaction order, bind/auth gating, exit-code mapping); handoff says traps cover HUP but code installs EXIT INT TERM only; `vram_cap=not_run` still returns 0 is vague in the handoff | | Linux-CI test with a stub runtime; correct handoff wording | reasoned |
| F5 | P3 | `docs/note/N079-vast-gpu-host.md:58,108,170,171` | Stale doc: "at least 580" (profile 580.65.06), `serve-sglang-run` (now `serve-sglang`), "uv fetch needs pip" (uv is a pinned binary), "fall back to a keyed /v1/models check" (`help_requires` refuses) | Docs contradict code | Fix text | reproduced (read) |
| F6 | P3 | `run_plan.sh:61-63`, `common.sh:58` | `run_plan.sh --list --phase serve` ignores `--phase`; literals `curl --retry 3`, `sleep 1`, `tail -n 12`, `read(33)`, `now + 60`, `<= 10080` missing from audit rows | Cosmetic, audit completeness | Pass `--phase` to `steps`; add rows | reproduced / read |

## Coverage
a1 findings fixed as a class (sampled: errexit and markers, token path, loopback and keys, VRAM cap, placeholder substitution, Python 3.10, deadline and cut): clean except F1, F3. Token path clean (stdin only, 600/700, not on argv/log). Loopback and keys clean (M3 killed). VRAM cap: fallback removed; missing watcher report -> `not_run`, returns 0 (F4). Python 3.10 syntax clean. D7 behaviour correct, tests incomplete (F2). Config audit: 21 invalid values probed, all refused except 3 operator choices (`cut_order` containing a blocking step, empty `apt_packages`, proxy port 8080 = VLM port) (note). Platform neutrality clean. SGLang/vLLM/Turbo truthfulness clean (SGLang evidence all-zero placeholder digest fails closed; upstream sources not fetched). Lint on PM-fix files: "2 files already formatted", "All checks passed!".

## Mutants
M1 survived, M2 survived (F2), M3 killed.

## Commands
pytest (6 vast/qualifier modules, `-n 2`, `ci` profile): 504 passed, 2 skipped. Mutants on copied allowlist tree. Dry-run probes of `run-plan` and `run_plan.sh` under Git Bash.

## not_run
Linux `setsid`/`flock`/process groups/`/proc`; GPU, network, live SGLang/vLLM; trap cleanup on Linux; SGLang v0.5.21 / vLLM-Omni / Hub sources; author's mutant replay; full suite.

## PM triage (2026-10-10)
F1 P2 confirmed (blocks). F2-F4, F6 P3 code/test items fixed in the same a3 attempt (cheap, lifecycle-relevant); F5 docs fixed in a3 too. Config notes (cut_order with a blocking step, proxy port equal to the VLM port) added as refusals in a3.
