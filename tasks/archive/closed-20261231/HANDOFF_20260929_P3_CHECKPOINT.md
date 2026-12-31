> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 P3 continuity checkpoint — 2026-09-29

Read this first after a context/model change. This checkpoint supersedes older active-state statements, not their historical evidence or approved product requirements. The user requested a durable handoff before quota exhaustion. This turn is documentation-only; do not infer new execution, paid-call or download authorization.

## Current status

R2 is `IMPLEMENTING`; P3 is `REVIEWING`. No new image E2E acceptance or release completion is claimed. All three current implementation/review agents have completed their assignments; no background agent is continuing this work. Do not confuse agent completion with process/GPU cleanup verification: this checkpoint did not audit the whole machine.

At checkpoint inspection, main and locally recorded origin/main were `444aa4a6599269bf1731bcea3aa0370f44a32dae`. Qwen and B3 runtime changes are still uncommitted in separate worktrees, NOT integrated into main. The handoff documentation may be committed after this baseline; that does not mean the runtime candidates were merged.

## What was already done

| Work | Evidence and actual acceptance |
|---|---|
| FLUX prompt-budget/reference-association fixes | Integrated and pushed as `ec1e31c08841fbed0fccd9d377f4ced824669415`. Independent QA accepted. Canonical Windows full suite: 5,055 passed, 28 skipped, one Starlette/AnyIO warning; coverage 87.64%. Ruff, formatting, Flake8 and strict mypy passed. Exact commands: `R2_PM_FLUX_INTEGRATION_REPORT.md`. These results apply to that baseline, not the unmerged candidates. |
| Qwen early exact prompt/position preflight | Author froze 40 files. Fresh Sol/high independent QA: READY for CPU/source integration review only. QA ran 47 passed/1 Windows symlink skip, 255 cross-boundary/closure passes, 127 registry/FLUX passes, a real-tokenizer CPU probe, and static checks. No GPU, image, external-live or combined full-suite acceptance. |
| B3 loopback temporary credentials | Author finished the candidate; independent security QA has NOT started. Author reports 750 passed, 6 skipped, 1 deselected, 1 warning; four killed mutants and changed-file static checks. Dummy TLS tests are not model-backed B3 smoke. |
| B3/WP8 prerequisite inventory | Completed in `R2_B3_WP8_PREREQUISITES.md`. WP8 still needs the editor-comparison harness; the existing evaluator is planner-only. |
| Environment/secret rules | AGENTS.md and CLAUDE.md synchronized and pushed through `444aa4a`. Compatible worktrees share the canonical read-only environment. Project Python may load real credentials opaquely; agents must not inspect/expose them. Permission to use a key does not add call budget. |

Independent Qwen and B3 author handoffs were corrected to use exactly one permitted literal classification per configuration-audit row. These last corrections were documentation-only, with no test rerun or source change.

## Recovery map: preserve these worktrees

All paths below are relative to the canonical project root. Git branch tips alone do NOT contain the uncommitted candidates. Do not clean, archive, reset or recreate these checkouts before integration.

| Worktree | Branch/base | Files to read |
|---|---|---|
| `.tmp/worktrees/qwen21-preflight-20260928` | `codex/qwen21-preflight`, base `490978c` | `tasks/R2_QWEN21_PREFLIGHT_TASK.md` contains author completion/audit. |
| `.tmp/worktrees/qwen21-preflight-qa-20260928` | `codex/qwen21-preflight-qa`, base `490978c` | `.tmp/review/QA_REPORT.md`, `.tmp/review/candidate-manifest.json`, `.tmp/review/qa_independent_probe.py`, completed QA task. |
| `.tmp/worktrees/b3-loopback-security-20260928` | `codex/b3-loopback-security`, base `c552c5a` | `tasks/R2_B3_LOOPBACK_SECURITY_TASK.md` contains final author evidence/audit. |
| `.tmp/worktrees/b3-loopback-security-qa-20260928` | `codex/b3-loopback-security-qa`, base `c552c5a` | Prepared checkout only. Candidate has NOT been copied or reviewed there. |

Verified at this checkpoint:

- Qwen independent report SHA-256: `ec5beced3a46652642335e91ace3d95064d912e6efbab525807da89a6ece38ea`.
- B3 author task SHA-256: `69a85c13d578ca77d8a1449aa0c2db5446fd1b8dcdb3627ad7ac38e7b30ea475`.
- Qwen 40-file manifest: canonical `.tmp/pm-continuation/qwen-p3-candidate.json`; reviewer reports all 40 matched after the final documentation correction. Revalidate before application.
- B3 author reports source/test aggregate SHA-256 unchanged at `e175dcb492014476eea622bf74fb72bd8e9952247c7fbeeb07df0955e18f410a`. PM has not yet made an independent final candidate manifest; create one before QA. Do not treat this aggregate as an independently verified file inventory.

The worktree reports/manifests are local ignored artifacts and are not recovered by cloning GitHub. If transferring hosts, stop and arrange a reviewed artifact handoff; do not assume these candidates are on the remote.

## What the next agent must do

Follow `R2_PM_WORKTREE_DELIVERY_PLAN.md`; PM owns design, integration and Git delivery.

1. Read this checkpoint and inspect current Git/worktree drift. Read the project rules, lessons and applicable skills fully. Do not restart completed FLUX repair or infer that historical paused entries cancel the newer approved continuation.
2. Freeze B3's final diff/new-file inventory, including per-file hashes. Copy the exact candidate into its prepared QA worktree and verify hashes. Dispatch fresh independent GPT-6 Sol/high security QA using `R2_B3_LOOPBACK_SECURITY_QA_TASK.md`. No real keys, model loads, downloads or cloud calls; bounded dummy loopback TLS only. Carry the author Configuration impact and require the final audit and four-part handoff.
3. PM integrates accepted Qwen under `R2_PM_QWEN_INTEGRATION_REPORT.md` (currently a PREPARED brief, not a completed report). Preserve newer central documentation. Fix the two QA nits: capacity-one qualification header still says Qwen v4 instead of v6; external tokenizer loader documentation/missing-path diagnostic still says FLUX-only. Record changed source hashes and run relevant checks.
4. Integrate B3 only after independent READY. Reconcile overlapping `config.py`, correction composition, external-service loading and qualification/hash code semantically; do not use blanket ours/theirs or overwrite PM documents. Run canonical combined full suite, coverage/static/rule gates. The Windows test `test_windows_venv_launcher_and_real_child_share_the_owned_job` was deliberately deselected in B3's worktree because it expects a local `.venv`; run it in canonical main, without waiving it or duplicating the environment.
5. Resolve the TLS/key-aware B3 qualification driver BEFORE expensive GPU requalification if it changes hashed source. The old Images Edit qualifier admits anonymous plaintext loopback and intentionally refuses test mode; do not reuse it to claim authenticated TLS evidence or fabricate `credential_loaded: false`.
6. Build the complete current source/config stale-evidence inventory, then freeze source. The historical 13-report list is not a complete combined inventory; B3 also changes whole-RuntimeSettings hashes and dependent authorizations. Preserve old evidence bytes and stage new ignored profiles under `configs/evaluation/`, not `.tmp`.
7. Proceed through P4 current GPU qualification, P5 fresh reviewed WP10, P6 actual B3 cluster smoke, P7 WP8 fourteen-case comparison, and the approved final audit. Load `gpu-live-run` first, preflight services before spending one-shot authorization, verify ownership/deadlines and clean up owned processes. Report technical, visual, concurrency and full-workflow results separately.

## Open limits and risks

- Qwen preflight supports exact ordered-condition counting, but current correction routing still refuses nonzero Qwen references under the inherited `_load_route_capabilities`/WP8 restriction. This patch is NOT Qwen multi-reference correction qualification. Do not silently enable or claim it.
- The SGLang example remains explicit null/unqualified and noncomposable; WeeLLM CPU/source equivalence does not qualify a different runtime.
- B3's new optional `loopback_test_security` mode remaps only logical dummy credential paths into a unique project-local `.tmp/<run-id>/.secrets` root. Model/artifact roots stay canonical. Normal secret loading is unchanged. Independent QA must attack aliases/containment, nested private CA paths, two-root isolation, bypassed validation, TLS/key failures, remote/proxy/cloud/download rejection, and normal-mode regressions.
- Nullable `hf_token_file` and conditional security-context evidence hashing are approved B3 amendments. Whole-settings serialization changes must remain visible; do not hide the new null field to preserve old evidence.
- B3 author fixed a normal-mode identity regression caused by rebuilding nested settings during revalidation. Review that preservation and record the lesson upon acceptance.
- WP8 C01/C13 reference variants need the approved true setting; C08 remains false. Reference/missing-object reviewed-plan cases must not be labelled autonomous success.
- GitHub Actions quota is exhausted: CI is `not_run`. Linux/H200, physical multi-GPU and new live quality remain unverified in this continuation.

## What must not be repeated

- Do not call CPU/static/HTTP/agent READY evidence image E2E success. Do not reuse stale qualification or rebind old authorizations.
- Do not download models/packages, duplicate `.venv`, change pinned dependencies, run GPU/cloud or spend provider calls merely to restore context.
- Use the absolute canonical `.venv/Scripts/python.exe` read-only, selected worktree `PYTHONPATH`, project-local TMP/TEMP/TMPDIR and caches, disabled user site/dependency bytecode, and import-origin checks for tests/children/mutations.
- Never inspect, print, copy or hash real `.secrets` contents. Authorized project Python loading is allowed; tests use dummy credentials. No real key or paid service was used by these P3 tasks.
- Do not delete the unused older worktree environments: prior cleanup was rejected before execution; no bypass is authorized here.
- Do not overwrite `N048` or current PM status/task amendments when applying Qwen's older-base documentation. No force-push, attribution trailer, unrelated staging or mass worktree cleanup.

## Checkpoint task completion and configuration audit

PM updated this handoff plus the current snapshot, status, plan pointer and implementation log. Configuration impact/audit: none; only documentation changed, no operational value, default, contract or credential changed. Verification is limited to Git diff/whitespace, linked local checkpoint paths, rule synchronization and the two report hashes above. No Python suite, GPU, paid call or live process audit is performed for this documentation task. See Git history for the handoff delivery commit; do not confuse it with candidate integration.

At checkpoint start, main also had pending PM-owned task brief changes (`R2_QWEN21_PREFLIGHT_TASK.md`, `R2_QWEN21_PREFLIGHT_QA_TASK.md`, `R2_B3_LOOPBACK_SECURITY_TASK.md`) and untracked prepared briefs (`R2_B3_LOOPBACK_SECURITY_QA_TASK.md`, `R2_PM_QWEN_INTEGRATION_REPORT.md`). They remain necessary local context; preserve and review them rather than resetting the checkout. Completed author audits are in the worktrees, not necessarily in those main copies.
