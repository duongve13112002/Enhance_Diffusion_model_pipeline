> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC fix round 1: Sol delta re-review

**VERDICT: FAIL — two P2 findings.** Sol F4 is repaired for explicit legacy
highest/high/medium baselines, but its full-state restoration class remains open.
The replacement setter also introduces an unrecorded CPU precision change.

Reviewed only `4e49fe2..8b053a6`, on branch `r3-prec-20261008`, HEAD
`c3a20e1cd6421d90034046c4d1bf5e99cba37518`. The later commit changes only the Claude
review. Assignment: Codex, GPT-6.1 Sol/high requested, high-risk independent review;
no delegation. Runtime, profiles, tracked tests and PM-owned files were not edited.
Evidence root: [reports](../.tmp/review-prec2-sol/reports/).

## Original-finding dispositions

| Original item | Class and sibling sweep | Disposition |
|---|---|---|
| Sol F1 | Both configured SAM builders use `configured_tf32`; required `SamProvenance.tf32`; equality consumers retain exact matching; external expected provenance stays supplied by the operator | Fixed. Claude delta results cover correct/mismatching managed replay and advertised identity. |
| Sol F2 | SDXL, SAM, both safetensors families/layouts, WeeLLM and both embedding factories call the shared native gate before model loaders; worker configuration selects each slot's device | Fixed. Additional two-device probe and two mutants below establish distinct per-device proof and context restoration with labelled doubles. |
| Sol F3 | Both environment variables checked before loader initialization, at scope entry and exit; allowed observations retained in managed candidate/SAM/embedding metadata | Fixed under the documented conservative refusal rule; no environment rewriting. |
| Sol F4 | Snapshot now includes the legacy matmul mode, fixing MEDIUM; new/inherited per-backend selectors are still omitted | **Partially fixed; R2-S1 below.** |
| Sol F5 | Six duplicate triplets removed; physical duplicates and precision merge overlap refuse; non-precision merge overrides retained | Fixed. Claude's malformed-merge and missing non-precision duplicate test remain P3 residuals. |
| Sol F6 | All five SDXL verification callers supply variant/path/digest; verifier arguments required; canonical acquisition refuses alternative identities | Fixed. AST inventory found no missing direct arguments; expanded worker payloads retain configured fields. |
| Claude F1 | Knowledge index/auto-freeze and both identity factories require and propagate configured TF32 | Fixed. True-policy integration regression is in the reused delta evidence. |
| Claude F2 | Verified safetensors headers supply storage dtypes; casts use any mismatch; unknown storage has null cast; no suffix inference | Fixed. Both layouts/families inspected; Claude's cast mutant was killed. |
| Claude F3 | Tracked load-time wrong variant/digest/changed-disk regressions assert refusal before pipeline creation | Fixed. Author M7 removes verification and is killed; not replayed. |
| Claude N1 | NVIDIA override is observed, validated and bound alongside the Torch override | Fixed. The remaining CPU evidence omission is a different effect introduced by the new setter, R2-S2. |

## Proven findings

### R2-S1 — P2, reproduced: restoration loses inherited precision state

- **Location:** `src/image_correction/resources.py:444-451,454-465` (especially
  `:460`); application at `:495`. This is the original Sol F4 class, not a newly
  discovered defect in unchanged code.
- **Root cause:** `_precision_snapshot` retains two legacy booleans and one legacy
  mode. `_restore_precision` restores that mode with the broad setter and verifies
  only the same incomplete snapshot. It cannot distinguish inherited `none` from
  explicit `ieee` CUDA/MKLDNN matmul selectors.
- **Steps:** canonical CPU Python, fresh process, overrides unset: capture
  `torch.backends.cuda.matmul.fp32_precision` and
  `torch.backends.mkldnn.matmul.fp32_precision`; enter/exit
  `torch_tf32_scope(torch, False)` or `True`; capture again. Then set the public
  global `torch.backends.fp32_precision = "tf32"` and compare with an unscoped
  fresh control receiving the same global setting. Exact runnable harness and
  child argv: `reports/precision_probe.py`, `precision-probe-execution.json`.
- **Observed:** default selectors are `none/none`; both become `ieee/ieee` after
  either policy. The later global TF32 setting produces `tf32/tf32` in the control
  but leaves scoped CUDA/MKLDNN matmul at `ieee/ieee`. The scope reports successful
  restoration. Cancellation exits have the same persistent change.
- **Expected:** preserve the prior selectors and their inheritance, so later
  caller configuration has the same effect as before the operation. Explicit
  legacy mode equality alone is insufficient.
- **Why P2:** this changes shared process numerical configuration outside the
  service scope and makes a supported subsequent precision setting ineffective.
  The actual wrong result is a different backend policy, reproduced without GPU
  kernels. No numerical-quality or GPU-performance effect is claimed. Rewording
  N065 would not restore the lost behavior.
- **Minimal fix:** use a version-verified coherent API strategy that preserves all
  affected backend/operation selectors, including inheritance, and verifies that
  state after restoration. Refuse an unsupported baseline before mutation rather
  than normalizing it silently. Add fresh-process default/inherited baseline
  regressions with a later global-policy change, normal and cancellation exits.
- **Sibling sweep:** both policies; normal and `CancelledError` exits; CUDA and
  MKLDNN matmul; global and conv/rnn selectors; new-API baselines. Explicit legacy
  MEDIUM restoration passes in reused evidence. New-API baselines that reject
  legacy getters refuse before mutation, which is acceptable fail-closed behavior.
  Last-user restoration is shared by nested/concurrent users, so it has this same
  incomplete snapshot. No new concurrency experiment was needed.

### R2-S2 — P2, reproduced/reasoned: new CPU precision policy is absent from evidence and drift checks

- **Location:** `src/image_correction/resources.py:495,509-511,520`;
  `qwen_embedding_backend.py:338-346`, `embedding_gemma2_backend.py:438-446`;
  the candidate/SAM evidence contracts likewise contain only CUDA/cuDNN flags.
- **Root cause:** replacing the CUDA-specific setter with
  `set_float32_matmul_precision` changes MKLDNN matmul too in installed Torch
  2.14. The recorded/read-back precision still covers only CUDA and cuDNN.
- **Steps:** fresh CPU processes, overrides unset, compare the old scope loaded
  from `git show 4e49fe2:src/image_correction/resources.py` with the copied candidate
  scope. Capture MKLDNN matmul before/inside/after and the emitted evidence. In a
  second candidate case, change only `mkldnn.matmul.fp32_precision` inside the
  scope to the opposite policy and exit. Harnesses: `old_scope_control.py` and
  `precision_probe.py` cases `inherit` and `cpu_drift`.
- **Observed:** old scope leaves CPU matmul `none` for both policies; candidate
  sets CPU `ieee` for false and `tf32` for true. Evidence has exactly
  `requested_allow_tf32`, `cuda_matmul_allow_tf32`, `cudnn_allow_tf32`; CPU mode is
  missing. Changing CPU to TF32 under false, or IEEE under true, still exits
  successfully with unchanged evidence. The records cannot distinguish those
  different CPU execution policies.
- **Expected:** every precision state the scope changes is declared, observed,
  recorded and checked through completion. Alternatively preserve the previous
  CPU policy if this setting is intended to control GPU backends only.
- **Why P2:** the delta introduces a material CPU compute policy into supported
  CPU embedding execution without evidence or a completed configuration audit
  row. The common-scope effect and missing/drift-accepted evidence are reproduced;
  reachability through both CPU embedding `_infer` scopes is reasoned from their
  source. These are policy observations, not live model or kernel-quality claims.
- **Minimal fix:** make CPU precision semantics explicit, bind observed MKLDNN
  state in backend/candidate/SAM precision evidence as applicable, and check it
  at exit; or implement a narrower application that leaves CPU state unchanged.
  Cover CPU policy drift and contradictory/missing evidence with tracked tests.
  Update N065 and the audit to match the chosen semantics.
- **Sibling sweep:** all common-scope load/compute callers; Qwen/Gemma CPU
  embedding routes; editor/SAM CPU F32 routes; evidence dictionaries and typed
  validators. The three-key validators have no CPU selector. Existing client-side
  retention limitations from the first Sol review are unchanged residuals, not
  grounds for this failure.

## Coverage and configuration audit

Configuration impact of this review: **None**; report and owned probes only.
The candidate's original impact/research/audit tables were inspected first.

| Dimension | Evidence / conclusion |
|---|---|
| Correctness / class closure | Dispositions above; two remaining P2 precision classes. |
| Old/new APIs and restoration | Real CPU selector probes plus installed source; R2-S1. Unsupported mixed/split baselines refuse before mutation. |
| Environment / failure paths | Reused 24-case Claude matrix, author exit-change regression, source caller sweep: conservative unset/0/1 rule holds. |
| Multi-GPU BF16 | Slot-specific editor/embedding configuration, selected-device context, strict native True; four new double cases pass. No real GPU discovery or allocation. |
| Evidence binding | Header-derived cast fix holds; override observations present; CPU precision coverage fails R2-S2. |
| Parsing / committed compatibility | Reused 40/40 YAML parse sweep; one unrelated unchanged SGLang schema refusal. Additional inventory: 19 committed JSON/JSONL files in configs/tests/runs, zero persisted SAM/precision-shaped objects, zero JSON parse errors; no affected committed replay record found. |
| Callers / defaults | 27 AST-inventoried direct/expanded precision constructors; no missing direct arguments. All 13 changed profiles preserve complete embedding subtrees. |
| Lifecycle / concurrency | Admission before model creation; lock/refcount/conflicting-policy logic retained; precision restoration defect above. No live resource-release claim. |
| Security / scope / platform | No credential/network/path policy changes; no runtime or Git metadata writes. Windows CPU only; Linux/live qualification not_run. |
| Tests / docs | Reused delta/properties/mutant reports; two additional mutants killed. N065 restoration claim is contradicted by R2-S1, CPU evidence claim incomplete under R2-S2. |

Every fix-round audit row is mapped below; unchanged deployment/resource/inference
rows remain under the task's prior audit. Literal classes apply to candidate code,
not to the synthetic hardware/test values in these review probes.

| Audit row / configuration path | Validation and profile | Override/refusal evidence | Literal class / result |
|---|---|---|---|
| SAM requested policy, `segmentation.allow_tf32` | Required strict bool; SAM/external examples explicit false | Omission, false/true replay | configurable; pass |
| SAM expected/returned dtype/flags | Required policy; exact comparison; SAM profiles | Managed match/mismatch, missing flags | configurable/protocol-bound; pass |
| Embedding expected dtype/policy, `knowledge.embedding.managed` | Required factories and settings; service profiles unchanged | True index/auto-freeze, omission | configurable; pass |
| SDXL dtype/policy, `editor.local/local_services` | Required config; CPU F32; dev/editor profiles | Loader override/refusal | configurable; pass |
| FLUX/Qwen dtype/policy, same paths | Required dtype/policy; F16 unsupported; family profiles | Layout loaders, F32 budget/native BF16 refusal | configurable; pass |
| Native CUDA BF16, selected device/dtype | Strict native proof before load; configured slot | Two-device doubles, native/emulation mutants | safety-bound/configurable; pass |
| Torch/NVIDIA host overrides | Exact observations/known values; N065 rule | Reused matrix/properties/exit refusal | safety-bound/protocol-bound; pass |
| Prior matmul/cuDNN state | Legacy mode snapshot only; N065 exact-state claim | MEDIUM passes; inheritance/control/cancellation fails | **defect: R2-S1** |
| TF32 environment metadata | Candidate/SAM validators; embedding dictionaries | Recorded values and contradiction tests | protocol-bound/safety-bound; pass for environment |
| YAML uniqueness | Physical and merged precision checks; all profiles | Reused duplicate/alias/property evidence | safety-bound/protocol-bound; pass, P3 residuals |
| SDXL selected variant | Required fp16/none and manifest equality; dev/custom fixtures | Non-default CLI/qualifier/load | configurable/artifact-bound; pass |
| SDXL manifest path | Required callers, root containment; unchanged examples | Custom CLI/qualifier | configurable; pass |
| SDXL digest | Required lowercase 64-hex and equality; pins retained | Missing/malformed/wrong digest | configurable/artifact-bound/protocol-bound; pass |
| Stored floating dtypes/cast | Header observation and any-mismatch validator; N065 | 24 storage/variant/compute pairs, unknown, mixed cast mutant | artifact-bound/protocol-bound; pass |
| Historical GGUF baseline | Explicit historical descriptor, separate active compute | Existing artifact/precision tests | artifact-bound; pass |
| Worker fixture budget | Test-only 768-byte bound | Reused worker evidence/environment classification | test-only; pass |
| Newly changed MKLDNN matmul policy | Broad setter controls CPU too; no CPU evidence field/audit declaration | Old/new scope comparison, accepted CPU drift | **defect: R2-S2** |

## Research evidence

| Source / version | Read | Finding | Evidence class |
|---|---|---|---|
| Installed Torch 2.14.0+cu130 `torch/backends/__init__.py:59-80,130-136`, `torch/include/ATen/Context.h:382-395,547-560` | Raw | Global/per-operation precision APIs and distinct NONE selectors exist; legacy tuple is not the full state | source-verified |
| Installed `torch/__init__.py:1980-2060` and fresh CPU experiments | Raw | Paired legacy getter/setter exists. Its docstring says CUDA-only, but actual 2.14 setter changes MKLDNN matmul; source documentation alone does not establish that boundary | source-verified / experiment |
| Installed `torch/cuda/__init__.py:232-266,704-721` | Raw | Native check inspects current device, emulation defaults true; selected-device context and explicit false required | source-verified |
| Installed `torch/backends/mkldnn/__init__.py:118-130` | Raw | Operation selectors exist; group fp32 setter targets generic/global in this build. The probe's group-BF16 case is therefore only a fail-closed baseline check | source-verified |
| N065 / candidate `8b053a6`; fix task research table | Raw | Override rule, family/storage APIs and selected-vs-installed WeeLLM limits reused; no selected-runtime qualification inferred | source-verified; reused research |
| Canonical PyYAML 6.0.3 and candidate loader; Claude reports | Raw/summary | Safe-loader duplicate/merge behavior and committed profile sweep; malformed merged key fails closed with raw TypeError | source inspection / reused experiment |

## Checks and not_run

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`;
pip 25.0.1, Torch 2.14.0+cu130, PyYAML 6.0.3, Pydantic 2.13.5, pytest 9.1.1.
All own Python processes used `-B -s -X faulthandler`, disabled user site/bytecode,
copied-source `PYTHONPATH` and import-origin assertions, project-local TEMP/TMP.
The worktree import origin was also asserted separately (`reports/worktree-origin.txt`).
Pytest used matching forward-slash `-o pythonpath`, owned caches/basetemps, `-n 0`.

| Check | Result / retained evidence |
|---|---|
| New two-device hardware-double tests | **4 passed**; `reports/two-device-baseline.txt`, `test_selected_devices.py` |
| Two new copied-source mutants | **2/2 killed by assertions, 4 failures each**, no collection/crash failure; fixed-device S1 and emulation S2; `reports/mutants.json`, `S1-fixed-default-device.txt`, `S2-admit-emulation.txt` |
| Fresh CPU precision-selector probes | 12 children exit 0; normal/cancellation inheritance and accepted CPU drift reproduce findings; new-API baseline refusals are recorded outcomes; `precision-probe.jsonl`, `precision-probe-execution.json` |
| Old-scope control | 2 fresh children exit 0; CPU selector untouched on `4e49fe2`; `old-scope-control.txt`, `old-scope-execution.json` |
| Static caller/profile/fixture inventory | No missing direct precision arguments; 13/13 embedding subtrees equal; 19 JSON/JSONL files parse, no affected persisted record; `static-inventory.json`, `static-inventory.txt` |
| Reused Claude checks, not rerun | 1946 passed / 11 skipped; 3 explore properties; environment-only worker/process probes 17+48 passed; 3 mutants: killed/killed/survived. Read reports under `.tmp/review-prec2-claude/reports/`; these are the other reviewer's evidence. |
| Reused author formatting output | Exact `.tmp/r3prec-fix1/reports/ruff-format-check.txt`: `59 files already formatted`. **not_run here**, not a fresh static-check claim. |

**not_run:** the 35-file delta selection, Claude probes/mutants, author's unchanged
mutant targets and Ruff/mypy/format (explicit no-repeat instruction; no new static
suspicion); full suite and CI (worktree scope); 30 SAM child/runtime nodes (known
worktree venv/import-origin setup blocker, no workaround); a third mutant (two
distinct native-admission regressions suffice); GPU/device discovery/native BF16,
model loading, provider/network calls, live driver overrides, selected WeeLLM
commit, Linux, live quality/performance and fresh release qualification (not
authorized/available). No passing live inference or hardware capacity claim.

## Notes and handoff

- Claude P3-1 (raw TypeError for an unhashable merged key at `config.py:331`) and
  P3-2 (untested non-precision physical duplicate guard at `:314`) remain
  non-blocking and were not re-probed. Claude P3-3 is subsumed by R2-S1: the new
  control proves changed later configuration behavior, not only stronger wording.
- The unchanged SGLang example schema refusal and old precision-record/client
  retention limitations are separate residuals. No new P0/P1 defect was found in
  unchanged code; none is used to fail this attempt.
- **Current status:** delta review complete, FAIL; PM triage pending.
- **What was already done:** original classes mapped, reused evidence inspected,
  focused copied-source probes and two mutants completed; report written.
- **What the next agent must do:** reconcile the two precision findings with the
  Claude PASS, fix/triage them as classes, and add durable regressions; preserve
  hardware/live qualification limits and the SAM integration setup requirement.
- **What must not be repeated:** broad delta/static checks, old findings already
  closed, unrelated profile repair, model/GPU calls, in-place mutation, Git writes
  or a venv/import-origin workaround.

Automatic approval review rejected the contained, owned-only deletion of
`.tmp/review-prec2-sol/source` and `temp` as **blocked by policy**. The command did
not execute; no alternative deletion route was attempted. Read-only inventory:
6,293,240 source bytes and 4,553 temp bytes remain (198 files, zero reparse points),
plus small cited reports/scripts; **0 bytes reclaimed**. PM cleanup is required;
inventory is `reports/cleanup-blocked.json`. All foreground runners and joined
children exited; no server, worker or detached process was started.

Final Git inspection: branch/head unchanged; `git diff 8b053a6 -- src configs tests`
and `git diff --check` produce no output. `git status --short` contains only
`?? tasks/R3_PREC_REVIEW2_SOL.md`. No commit/push or Git metadata write occurred.
