> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC A2 independent first review — Sol

**VERDICT: FAIL.** Agree with Claude F1 **P1**, F2 **P2**, and F3/F4 **P3**. Two additional P2 findings are reproduced below: evidence can change policy without refusal (S1), and an unchanged selector snapshot can conceal changed legacy matmul state (S2). Claude N2 is also now deterministically reproduced and expanded (S3); it is an inherited lifecycle defect, not a third independently missed class.

Scope: `git diff ab4fedd d937a46`; Windows CPU only, canonical Python 3.12.10 / Torch 2.14.0+cu130. Review checkout HEAD was `81ca09a1bbc5235053eb2b0715e0dc317a7c5396`; `git diff --name-only d937a46 HEAD -- src tests docs/note` was empty. Source/tests were not edited. No delegation, Git writes, installation, network, GPU, real model loading or provider calls.

## Claude triage and proposed design

Read [Claude review](R3_PREC_A2_REVIEW_CLAUDE.md) and [author handoff](R3_PREC_A2_TASK.md), including research evidence, configuration audit, stale scopes and residuals. Claude's F1-F4 probes and mutants were **not_run**, as requested.

| Existing finding | Agreement | Basis without repeating its probes |
|---|---|---|
| F1: pristine false routes refuse | P1 | `resources.py:565-568` requires a matching ambient cuDNN baseline; installed `Context.h:504,554-555` establishes the default mismatch. Production callers all enter this gate. A prerequisite that default profiles cannot establish is operationally blocking. |
| F2: per-op IEEE baseline refused | P2 | `resources.py:487` still invokes the aggregate legacy getter; Torch exposes op-qualified selectors separately. Claude's reproduced valid-state refusal supports P2. |
| F3: three unprotected scope guards | P3 | Read tests and mutant evidence. Current guards are present; missing regression protection alone is not a P0-P2 wrong result. |
| F4: contradictory documentation | P3 | Scope no longer writes/restores cuDNN; the old operator description contradicts it. Fix at integration without another implementation attempt. |

**Agree with a process-owned, configuration-derived cuDNN baseline as a redesign direction.** Establish it exactly once before project model-loading/compute code, verify qualified selector readbacks, retain it for the process lifetime, and bind its ownership/policy to runtime evidence. Reject a second policy or late initialization; use a stable, visible refusal code for unowned processes. Scopes then restore only their owned CUDA matmul selector.

Acceptance conditions for that design:

- Fix F2 first if initialization uses new op selectors. Do not make the aggregate getter the authority for an otherwise valid per-op baseline.
- Enumerate each actual project-owned entrypoint and preflight every policy it may execute. A CLI hosting SAM and editors with different policies must explicitly refuse that topology or use separate owned processes; do not discover the second-policy conflict after loading a model.
- An ownership marker must originate from verified initialization, remain bound to the Torch object/process/policy, and be included in the closed evidence schema and hash scopes. Logging an unverified boolean is insufficient.
- Define one policy per process as validated configuration behavior; existing service configurations do not automatically prove that mixed-policy in-process routes remain supported.
- Keep baseline initialization out of library scopes. No restoration of the cuDNN DEFAULT sentinel and no broad matmul setter workaround. This design resolves F1/F2 but does not itself resolve S1/S2/S3.

This is agreement with the proposed approach, not implementation or GPU qualification.

## Additional findings

### S1 — P2, reproduced: evidence validates against its own rewritten request

**Location:** `src/image_correction/resources.py:433-439,588-591,603`.

**Bug class / root cause:** self-consistency used in place of execution binding. The scope yields a mutable dictionary and passes the same dictionary to logging. At exit, `validate_tf32_evidence` selects the expected mapping using `observed['requested_allow_tf32']`, not the scope's immutable `allow_tf32` argument or observed selector snapshot. Replacing every policy boolean with the opposite policy produces another internally valid mapping and bypasses the exit guard.

**Reproduction, copied d937a46 source, fresh canonical CPU process:**

```python
import torch
from image_correction.resources import configured_tf32, torch_tf32_scope
torch.backends.cudnn.allow_tf32 = False  # Explicit probe-owned baseline.
with torch_tf32_scope(torch, False) as evidence:
    assert torch.backends.cuda.matmul.fp32_precision == 'ieee'
    evidence.update(configured_tf32(True))
# Actual: succeeds, evidence now reports true for requested/CUDA/cuDNN.
```

Exact observations: active CUDA selector `ieee`, cuDNN false, emitted mapping `configured_tf32(True)`, `error: null`, final CUDA selector `none`, users zero. The reverse true-to-false substitution also succeeds. This does not alter any actual selector.

**Expected:** an emitted mapping contradicting the admitted policy must refuse; any success-shaped observation must remain bound to the actual scope. **Observed:** the scope returns success with the opposite policy recorded.

**Sibling sweep:**

- Direct false-to-true and true-to-false replacements both pass.
- A handler whose `emit(record)` calls `record.tf32.update(configured_tf32(True))` changes the false scope's yielded evidence before its body starts. No scope caller needs to mutate the mapping. Python 3.12 logging assigns `extra` values by reference (`logging/__init__.py:1653-1657`).
- Nested false scopes: inner evidence remains false, rewritten outer evidence remains true, both exits succeed.
- Two threads with overlapping false leases: rewritten main-thread evidence exits successfully while it is the non-last user; worker also exits successfully. Observed `remaining_users: 1`, `final_users: 0`, no thread errors, final selector `none`.
- The rewritten mapping is accepted by both `TorchExecutionPrecision` and `SamProvenance`. Those models correctly validate a context-free schema; they cannot repair the missing scope-to-evidence binding. Candidate/SAM consumers expecting an independently pinned opposite mapping are a separate check, not proof of correct producer evidence.

**Impact:** numerical provenance and structured logs can assert a precision policy that did not execute. This contradicts the new evidence guard and permits wrong evidence on successful exits; it is not merely a mutation-test gap.

**Minimal fix:** keep a private immutable expected mapping bound to `allow_tf32` and the admitted snapshot; compare emitted evidence with that mapping at every exit, and validate it before handing control to the body after logging. Pass independent copies to logging. An immutable public mapping is also suitable if callers retain explicit copies. Add complete-policy-substitution tests; single-field contradiction tests do not cover this class.

### S2 — P2, reproduced: exact readback omits independent legacy matmul state

**Location:** `src/image_correction/resources.py:464-469,472-498,501-505,600-602`.

**Bug class / root cause:** an incomplete state projection is treated as exact restoration. A2 removed the baseline's legacy `get_float32_matmul_precision()` observation. Torch stores `float32_matmul_precision` separately from the new selector map (`Context.h:499-502,547-559`). A legacy setter can change that state while leaving every captured new selector unchanged.

**Reproduction, copied d937a46 source, fresh canonical CPU process:**

```python
import torch
from image_correction.resources import torch_tf32_scope
torch.backends.cudnn.allow_tf32 = True  # Explicit probe-owned baseline.
assert torch.get_float32_matmul_precision() == 'highest'
with torch_tf32_scope(torch, True):
    torch.backends.cuda.matmul.allow_tf32 = True
# Actual: no exception; getter now returns 'high', not 'highest'.
```

**Observed:** `_PrecisionSnapshot` before and after is exactly equal: CUDA matmul `none`, neutral parents and CPU selectors, cuDNN `tf32/tf32/True`. Scope exit succeeds and users return to zero. The legacy getter changes from `highest` to `high`. Thus the allegedly exact baseline readcheck passes with different real Torch state.

**Expected:** refuse foreign precision drift without successful publication; exact-restoration verification must detect that the full baseline changed. If the selected public API cannot establish this state, the stated invariant requires an explicit unsupported/refusal boundary, not a successful exact-restoration claim.

**Sibling sweep and control:**

| Scenario | A2 result |
|---|---|
| Highest baseline; true scope; same-policy legacy CUDA setter | Success; final legacy mode `high` instead of `highest` |
| Medium baseline; true scope; same-policy legacy CUDA setter | Success; final legacy getter raises a mixed-API `RuntimeError` instead of returning `medium`; captured snapshot remains identical |
| False scope; legacy CUDA setter false | Success; legacy mode remains `highest` (negative control) |
| Broad setter to medium; broad medium-to-high change | CPU selector changes are detected; scope refuses (negative controls) |
| Broad high setter followed by restoring only CPU matmul to `none` | Snapshot matches; success leaves legacy mode `high` instead of `highest` |

For the first two cases, a copied control replacing **only** `resources.py` with `git show ab4fedd:src/image_correction/resources.py` restores `highest` and `medium` respectively, without error. All other files remained the verified candidate copy; this is a resource-module delta control, not a claim that the entire old implementation satisfies the new invariant.

**Impact:** a successful true-policy operation can permanently change the caller's numerical API state, or leave a previously readable legacy getter failing. This is concrete process-state contamination and a regression relative to the base resource module. No GPU numerical/performance conclusion is inferred.

**Minimal fix:** include independently stored legacy precision state in capture and final verification, while preserving the declared CUDA-only write set. At minimum, retain a capturable baseline legacy observation and compare it after owned-selector restoration; also design an active-user observation/refusal rule for overlapping users. If a raw/complete observation cannot be obtained for an otherwise admitted state, refuse before mutation as required by the invariant. Do not reinstate the broad setter, which would reintroduce the already-fixed CPU/inheritance mutation class. Track both highest-to-high and medium-to-throwing-getter cases, including nested/concurrent success-publication boundaries.

### S3 — P2 lifecycle defect, reproduced extension of Claude N2; inherited

**Location:** `src/image_correction/resources.py:582-587,593-596,605-609`.

**Bug class / root cause:** owned mutation, registration and restoration do not share one exception-protected lifetime. The admission rollback ends before metadata/count publication; the lifetime `try` starts afterwards. Release also decrements before its cleanup `try`, then discards the baseline before invoking restoration.

**Proof:** on the copied candidate, install a one-shot trace that raises `KeyboardInterrupt` when the scope generator reaches the specified source line. This is deterministic, labelled interrupt injection into real Python execution, not an OS signal-frequency or asyncio-cancellation experiment:

```python
def fault(frame, event, arg):
    if (frame.f_code is resources.torch_tf32_scope.__wrapped__.__code__
            and event == 'line' and frame.f_lineno == target):
        sys.settrace(None)
        raise KeyboardInterrupt('test-owned single interrupt')
    return fault
# Fresh process; explicit false cuDNN baseline; CUDA matmul starts at none.
# Install trace, run scope, catch interruption, remove trace, inspect state.
```

| Interrupt before line | Observed after the single interruption |
|---|---|
| 582: first baseline publication | CUDA `ieee`, users 0, global baseline `None`; body never entered |
| 584: Torch-object publication | CUDA `ieee`, users 0, baseline published only partially; body never entered |
| 587: lifetime try | CUDA `ieee`, users 1; body never entered; no owner remains to release it |
| 594: release decrement | CUDA `ieee`, users 1 after the body has exited |
| 609: restoration call | CUDA `ieee`, users 0, baseline already discarded |

**Expected:** a single supported interruption after owned mutation unwinds the registered/unregistered owner, restores `none`, and leaves no orphan lease. **Observed:** inherited precision leaks or counted orphan ownership. At line 587, subsequent same-policy scopes cannot become the last user and opposite-policy work keeps refusing.

**Sibling sweep:** both unpublished and published admission states, release accounting and the discarded-baseline restoration boundary; one interruption per fresh process, no repeated interrupt. All processes exited, so the probe's corrupted module state did not persist in the reviewer process.

**Minimal fix:** establish an outer rollback/finalization envelope before the first mutation and keep it through registration, yield and release; explicitly distinguish applied-but-unpublished and counted ownership. Put release accounting inside that envelope, retain restoration authority until restoration finishes, and add one-shot boundary injection tests. Handle restoration failure explicitly; do not claim arbitrary repeated interrupts are now supported.

**Triage:** this substantiates and widens Claude N2 rather than counting another missed finding. The analogous registration/cleanup gap exists at `ab4fedd`; record it as an inherited defect and do not charge the implementer a new attempt solely for it. It nevertheless contradicts an unconditional exact-restoration claim. S1/S2 and Claude F1/F2 already independently require FAIL.

## Research evidence

All sources were read locally; no primary web document was fetched.

| Question | Source/version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Exact selector universe, hidden legacy state, DEFAULT | Canonical Torch 2.14.0+cu130 `include/ATen/Context.h:382-394,499-514,547-559` | Raw | Legacy matmul enum and FP32 selector map are independent state; CUDA matmul NONE and cuDNN DEFAULT differ | source-verified |
| Getter/setter behavior and inheritance | Same Torch `backends/__init__.py:36-78,101-119`; `backends/cuda/__init__.py:158-160,185-191,212-213` | Raw | New and legacy CUDA accessors dispatch to separate C entrypoints; effective new getters are not a full state inventory | source-verified; CPU experiment for exact effects |
| CPU selector/legacy surface | Same Torch `backends/mkldnn/__init__.py:121-129` | Raw | CPU has independent op selectors and legacy flag; the backend-wide setter targets generic/all in this installed source | source-verified |
| Legacy getter API | Same Torch `__init__.py:1980-1984`; `_C/__init__.pyi:1322-1325` | Raw | Public getter returns a string through C; candidate scopes can make it raise, so it cannot simply be assumed readable during active leases | source-verified; CPU experiment |
| Logging aliasing | Canonical Python 3.12.10 `Lib/logging/__init__.py:1645-1658` | Raw | `LogRecord` receives the original `extra` values by reference | source-verified; handler experiment |
| Before-yield failure lifecycle | Same Python `Lib/contextlib.py:132-139` | Raw | `__enter__` advances the generator; failure before yield does not cause a later caller-owned `__exit__` | source-verified; one-shot fault injection |
| Claimed support and operator semantics | A2 research/audit, N065, Claude review, production callers and profile sweep | Raw | Claimed exactness and evidence checks are stronger than S1/S2 behavior; baseline redesign is still a proposal | project-source inspection |

## Configuration audit of the delta

Review adds no operational setting or source change. Rows below reconcile every A2 audit row; existing values outside the delta remain inherited, not requalified.

| A2 row / operational value | Validation/profile and test evidence | Literal class | Review |
|---|---|---|---|
| Requested `allow_tf32` | Existing editor/local-services, SAM and embedding booleans; both policies inspected/probed; selected profile sweep passed | configurable | F1 blocks default usability |
| Active CUDA selector | Explicit IEEE/TF32 setter and snapshot readback; both policies probed | configurable policy; protocol-bound names | Owned write works; S2 makes full-state verification incomplete |
| Raw inheritance capture | Neutral global/CUDA-all parent guard; author/Claude inheritance evidence inspected | safety-bound guard; protocol-bound hierarchy | Guard present; Claude F3 parent regression gap remains |
| CUDA restoration | Baseline setter/readcheck; copied base/candidate comparison and interrupt probes | safety-bound | S2/S3 |
| cuDNN policy | Read-only legacy/op observations; existing requested policy/profile | configurable request; safety-bound admission | F1/F2; process-owned setup is proposed, absent |
| CPU MKLDNN state | All four new selector observations; broad-drift negative controls and Gemma labelled CPU contracts | safety-bound exclusion; protocol-bound names | Effective CPU drift refusals work; no GPU/CPU quality claim |
| Evidence CUDA selector | Five-key strict mapping; validators inspected; whole-policy flip and overlap probes | protocol-bound | S1; missing cross-binding is a defect |
| Evidence CPU assertion | Required strict true; selector-drift checks inspected | safety-bound assertion; protocol-bound field | Cannot substitute for a complete precision-state inventory (S2) |
| Existing three flags | Candidate/SAM closed schema; both policy substitutions accepted context-free | protocol-bound | Schema is closed; producer binding fails S1 |
| Environment stability | Existing two-name allowlist, refusal matrix, selected explore property and exit-change test passed | safety-bound | No new defect found; compatible drift still refuses |
| Users / lock lifetime | Same Torch/policy guard, nested and two-thread overlap inspected/probed | safety-bound | S3 orphan ownership; Claude F3 gaps remain |
| YAML merged-key classification | String tag guard before membership; changed boundary inspected and profile sweep passed | protocol-bound tag; safety-bound uniqueness | No new defect found; Claude already covered malformed-key probes |
| Physical duplicates / unrelated overrides | Existing uniqueness guard and added tests inspected; author M6 corrected-cause evidence sampled | safety-bound; test-only sample values | No new defect found; not re-probed |
| Test baselines/doubles | Explicit test-owned cuDNN baselines; embedding fixture deltas inspected and contracts sampled | test-only | They do not establish a production-owned baseline (F1) |

Retained runtime spellings/fields/tag are protocol-bound; user policy is configurable; parent/write-set/strictness/count/drift invariants are safety-bound; selector fixtures, time guards and synthetic artifacts are test-only. No deployment/model/resource/geometry/retry/path/idle default or artifact identity is introduced by A2. The defects are incomplete binding/capture/lifetime behavior, not new hardcoded settings. S1/S2 contradict the handoff's evidence/restoration claims and need audit updates with their fixes.

## Single-pass coverage

| Dimension | Coverage / result |
|---|---|
| Research gate and external API | Table present; installed Torch/Python source checked; CPU experiment distinguished from source claims. No newly researched model-card or GPU claim. |
| Correctness and exact restoration | All changed runtime lines and affected callers inspected; S2 plus Claude F1/F2. |
| Edge/failure paths | Admission metadata rollback and ignored-setter regressions inspected; drift negative controls; S3 interrupt windows. |
| Concurrency and nested scopes | RLock/count/first-last paths inspected; fresh nested evidence probe and bounded two-thread overlap with joined worker; S1/S3. |
| Evidence binding and closed allowlists | StrictBool/extra-forbid and exact five keys inspected; both policy flips, logging alias, candidate/SAM acceptance; S1. No unknown-field/coercion bypass found. |
| Security | Exact diff and intended paths inspected; no changed credential/path/network handling, no sensitive material inspected, no new authority expansion claimed. |
| Stale hash scopes | Read author `stale-scopes.json`, hash freeze, scope declarations and hash-scope tests. Four runtime deltas intersect gemini-reference, flux-http, qwen-http, served/capacity-one; service scopes intersect editor_contracts. No pins edited. See caveat below. |
| Configuration | Every A2 row above; profile uniqueness/override sweep passed. F1 is blocking configuration usability, not a deployable refusal-only solution. |
| Lifecycle and cleanup | No await crosses the scope; model-load/compute consumers inspected; S3 inherited lease/restore hole. All reviewer children completed and worker joined. |
| YAML boundary | Physical/merged passes inspected, tag fix correct; no repeat of Claude malformed-key probes. |
| Tests and mutants | Author mutant metadata sampled; targeted contracts/property/profile checks passed. New direct probes find S1/S2; no new mutants needed. Claude F3 remains P3. |
| Docs | N065 and note index match the narrower owned write set, but exact-state/evidence claims need S1/S2 qualification; Claude F4 remains P3. |
| Platform / quality / performance | Windows CPU selectors and labelled tiny CPU tensor contracts only. Linux, GPU/kernel numerics, real model quality and performance are not_run. |

Hash-scope caveat: `embedding_live_smoke.py:35-44,544-560` still uses its older narrow file tuple, omitting `resources.py` and `config.py`; the author explicitly acknowledges older embedding tuples in its stale-evidence paragraph. Its helper alone therefore cannot certify that those imports are unchanged. This inherited limitation is not new proof of a downstream stale-report admission: no production role/threshold/E3 report or live acceptance was exercised here. PM must regenerate the author-enumerated embedding evidence, and audit its actual consuming scopes before claiming qualification. The editor hash-scope tests already ran under Claude and were not redundantly rerun.

## Checks and reproducible commands

Path aliases below abbreviate literal paths in the executed commands:

```powershell
$P = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$W = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-prec'
$S = "$W/.tmp/rev-sol-a2"
$C = "$S/copy/src"
```

Every test/probe command used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, project-owned `TEMP`/`TMP=$S`, and appropriate forward-slash `PYTHONPATH` and pytest `pythonpath`. Worktree origin was asserted before tests; every standalone copied/base probe asserted its actual imported package origin. No slot-wrapper bypass beyond the user-authorized Codex sandbox exception: commands ran directly, serially, pytest at `-n 2`. Faulthandler was enabled for each Python test/probe process.

| Check | Actual selection/command (paths abbreviated only) | Result / class |
|---|---|---|
| Environment/origin | `$P -B -s -X faulthandler` with stdin origin/version assertion | Canonical executable, worktree source, Python 3.12.10, pip 25.0.1, Torch 2.14.0+cu130 |
| Delta sample 1 | `$P -B -s -X faulthandler -m pytest tests/unit/test_qwen_embedding_backend.py::test_document_embedding_omits_query_instruction tests/unit/test_embedding_gemma2_backend.py::test_text_only_profile_never_builds_the_vision_tower tests/unit/test_r3_precision_fix1.py::test_tf32_override_validator_property tests/unit/test_r3_precision_fix1.py::test_environment_change_cannot_publish_stale_precision_evidence -o pythonpath=$W/src -o cache_dir=$S/pytest-cache --basetemp=$S/basetemp -n 2 --hypothesis-profile=explore -q` | **4 passed in 8.54s**; unit/property/labelled CPU model doubles |
| Delta sample 2 | `$P -B -s -X faulthandler -m pytest tests/unit/test_embedding_gemma2_backend.py::test_factory_loads_offline_without_audio_and_embeds_by_role tests/unit/test_r3_precision_fix1.py::test_all_changed_profiles_have_one_precision_source tests/unit/test_r3_precision_fix1.py::test_candidate_and_sam_environment_observations_refuse_contradictions -o pythonpath=$W/src -o cache_dir=$S/pytest-cache-2 --basetemp=$S/basetemp-2 -n 2 --hypothesis-profile=explore -q` | **3 passed in 6.61s**; unit/configuration/labelled CPU model doubles; Gemma result TF32 retention asserted |
| Candidate selector/binding probes | `$P -B -s -X faulthandler .tmp/rev-sol-a2/probe.py <case>`, `PYTHONPATH=$C`; cases: `evidence_flip`, `logging_flip`, `legacy_high_medium`, `legacy_medium_high`, `mkldnn_legacy`, `legacy_masked`, `interrupt_582`, `interrupt_584`, `interrupt_587`, `interrupt_594`, `interrupt_609`, `cuda_legacy_same_policy`, `evidence_flip_true`, `evidence_nested`, `cuda_legacy_false`, `cuda_legacy_from_medium` | 16 fresh completed processes; S1/S2/S3 and controls as above; CPU selector state, labelled fault injection, no inference |
| Overlap and schemas | `$P -B -s -X faulthandler .tmp/rev-sol-a2/probe_overlap.py`, `PYTHONPATH=$C` | One fresh process, both thread exits `ok`, non-last false execution accepted true evidence, both schemas accepted it; no worker errors, final users 0 |
| Base resource controls | Same `probe.py` command for `cuda_legacy_same_policy`, `cuda_legacy_from_medium`, `PYTHONPATH=$S/base/src`; only resources.py replaced from ab4fedd | Two fresh completed processes; exact legacy modes restored |
| Source/static | `git diff --check ab4fedd d937a46`; raw Torch/Python source, all fixture-only deltas, author hash/mutant metadata | Diff check exit 0; no new static formatting claim |
| Author formatting sample | Read `.tmp/prec-a2/reports/ruff-format-check.txt` | Exact recorded output: **`497 files already formatted`**. This is author evidence, not a reviewer rerun. |

Total reviewer execution: **7 pytest tests passed; 19 fresh standalone probe/control processes completed; zero mutants**. No crash, access violation, hang or detached worker was observed. Selector refusals and injected exceptions are recorded as observations, not counted as successful inference.

Reviewer command setup had two non-evidence PowerShell failures: an initial inline `python -c` lost quoting and raised `SyntaxError` before execution; a shell brace-list search failed parsing. Corrected with stdin Python and explicit paths. Several guessed discovery filenames were absent; none was used as implementation evidence. These are reviewer setup errors, not runtime findings.

### not_run

- Claude F1-F4 probes and R1-R3 mutants: explicitly excluded by the brief. The existing findings/severities were read and triaged.
- Full `test_r3_precision_a2.py`, `test_r3_precision.py`, `test_resources.py`, remaining nodes of `test_r3_precision_fix1.py`, Qwen/Gemma files, and every other fixture-only delta file: author/Claude evidence already covers the same bytes; only the seven exact nodes above were sampled. No full suite or broad importer replay.
- `test_evidence_hash_scopes.py`: Claude already recorded 64 passes on these bytes; source/declaration review substituted for a redundant execution.
- Author mutants M1-M6: metadata sampled, not replayed; targets unchanged. New reviewer mutants: none, direct counterexamples already establish new defects, and Claude already sampled three guard mutants.
- Reviewer Ruff check/format and mypy: no concrete static suspicion; author evidence sampled. Exact author format output quoted above.
- Author-listed 30 SAM child/runtime and 17 additional editor/launcher environment-blocked nodes, plus OS skips: not bypassed or relabelled as passed; PM must run the named handoff inventory on integrated main with correct child origins.
- Linux, CI/full suite, GPU/CUDA/cuBLAS/cuBLASLt/SDPA kernels, real SAM/editor/embedding loading or inference, provider/cloud/network, model artifacts, quality, performance, runtime-owned-baseline implementation, and live role/threshold/E3/service requalification: unavailable or outside authorization. No inference about them from CPU selectors/doubles.

## Handoff

- **Current status:** FAIL; two additional reproduced P2 classes, Claude F1/F2 agreed; inherited S3 explicitly separated for PM triage.
- **What was already done:** exhaustive delta/source/fixture/config/docs review, seven bounded test nodes, nineteen copied-source probe/control processes, author static/mutant/hash evidence sampling. Only this review file is a tracked change.
- **What the next agent must do:** PM deduplicates Claude/Sol findings, decides the owned-process baseline design, then assigns the complete binding/state/lifecycle fix set with tracked sibling regressions and renewed audit/evidence scopes. Re-review only the accepted fix delta.
- **What must not be repeated:** Claude probes/mutants, broad/full-suite worktree runs, baseline normalization or broad matmul setter, source/test edits by this reviewer, fabricated ownership/evidence pins, live/GPU/network work without authorization.
- **Cleanup:** `.tmp/rev-sol-a2` removed after checking resolved containment and every entry for links/junctions; 534 files, 12,735,314 logical file bytes removed (12.15 MiB); zero links traversed, no reviewer scratch retained. All child processes completed and the only created thread joined.
- **Git:** `git status --short` reports only `?? tasks/R3_PREC_A2_REVIEW_SOL.md`; source/tests unchanged. `git diff --check` is clean. No commit/stage/push.
