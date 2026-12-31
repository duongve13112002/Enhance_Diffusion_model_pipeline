> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Independent Cross-Family Delta Re-Review: R3-PREC Attempt 2 Fix Round 1

- **Reviewer:** Gemini 3.8 Flash (High), independent cross-family delta re-reviewer (decision 112 step 5).
- **Candidate:** Codex Sol fix round 1 delta (`DELTA.diff` against HEAD of attempt 2).
- **Scope:** Delta only (`DELTA.diff` and `src/`). Verification of fix round against `FIX_BRIEF.md`, `PRIOR_REVIEW_CLAUDE.md`, and `PRIOR_REVIEW_SOL.md`.
- **Verdict:** **PASS**. All blocking P1 and P2 findings (F1, F2, S1, S2, S3) are fully FIXED. All Sol acceptance conditions for F1 are explicitly satisfied. F4 (P3) is FIXED. F3 (P3, test additions) is NOT FIXED, but is severity P3 in unchanged code and does not block. Zero new P0–P3 findings.

---

## 1. Finding Status Table

| ID | Sev | Summary | Status | Whole Bug Class Closed | Evidence (File:Line) |
|---|---|---|---|---|---|
| **F1** | P1 | Pristine Torch refuses `allow_tf32: false` on default routes | **FIXED** | **Yes** | `src/resources.py:396-411,450-471,487-541,1100-1104`; `cli.py:75-93`; `sam3_worker.py:89-93`; `editor_worker.py:259-262`; `embedding_server.py:614-623`; `knowledge_server.py:301-310`; `managed_service_server.py:222-224`; `editor_smoke.py:255-258,981-986`; `flux2_smoke.py:650-653,1070-1075`; `sam3_adapter.py:121-128`; `local_editor.py:69-72`; `flux2_editor.py:513-518`; `qwen21_editor.py:874-879`; `qwen_embedding_backend.py:437-440`; `embedding_gemma2_backend.py:394-397` |
| **F2** | P2 | Snapshot uses aggregate legacy cuDNN getter, refusing per-op IEEE | **FIXED** | **Yes** | `src/resources.py:658-660,701,716-717,808` (aggregate legacy getter `backends.cudnn.allow_tf32` removed from `_PrecisionSnapshot` and scope; op-qualified selectors `conv`/`rnn` and parent `backends.cudnn.fp32_precision` used exclusively) |
| **S1** | P2 | Evidence validates against rewritten request (policy substitution) | **FIXED** | **Yes** | `src/resources.py:839,843-850,861-862` (immutable `expected_evidence` constructed from admitted snapshot; isolated copies passed to logging; strict equality asserted before yield and on all exits) |
| **S2** | P2 | Exact readback omits independent legacy matmul state | **FIXED** | **Yes** | `src/resources.py:626-641,659,681,793-796,812-815,823-825,829,858` (`legacy_matmul` captured in `_PrecisionSnapshot`; uncapturable baseline refused before mutation; active drift checked; exact legacy restoration verified on final exit) |
| **S3** | P2 | Lifecycle defect on interruption (lease/restore hole) | **FIXED** | **Yes** | `src/resources.py:724-762,779-780,816,835-840,852-871` (single outer exception-protected envelope spanning pre-mutation to release; token lease tracking; applied-but-unpublished rollback; retained restoration authority until restoration finishes; retry on single interruption; module poisoning on failure) |
| **F3** | P3 | Add regression tests killing 3 surviving Claude mutants | **NOT FIXED** | **No** | No test files modified or added in `DELTA.diff`. (Note: runtime guards are implemented at `resources.py:514,790-796,806,854-864`, but regression tests were not included in the delta) |
| **F4** | P3 | Stale documentation in `configs/README.md` and N065 | **FIXED** | **Yes** | `configs/README.md:359-373`; `docs/note/N065-explicit-model-precision.md:46-51`; `docs/note/README.md:63` |

---

## 2. Explicit Verification of Sol Acceptance Conditions for F1

Every acceptance condition defined in the Sol review (`PRIOR_REVIEW_SOL.md:20-27`) and briefed in `FIX_BRIEF.md` was checked explicitly against the candidate delta:

1. **Fix F2 first if initialization uses new op selectors:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:521-524,658-660`. `initialize_owned_torch_precision` sets `torch.backends.cudnn.conv.fp32_precision` and `torch.backends.cudnn.rnn.fp32_precision` directly (`"tf32"` or `"ieee"`). `_precision_snapshot` reads only op-qualified selectors (`backends.cudnn.conv.fp32_precision`, `backends.cudnn.rnn.fp32_precision`) and the parent (`backends.cudnn.fp32_precision`). The aggregate legacy getter `backends.cudnn.allow_tf32` is nowhere consulted for snapshot or scope admission.
2. **Enumerate each actual project-owned entrypoint:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:396-411`. `PRECISION_ENTRYPOINTS` defines a frozen vocabulary: `sam3_worker`, `editor_worker`, `embedding_server`, `knowledge_server`, `cli`, `embedding_live_smoke`, `editor_smoke`, `flux2_smoke`, `editor_server`, `editor_qualification`, `flux2_qualification`, `qwen21_qualification`. Callers cannot invent categories.
   - All entrypoints invoke `initialize_owned_torch_precision` at startup before model/Torch load:
     - `sam3_worker`: `sam3_worker.py:92`
     - `editor_worker`: `editor_worker.py:261`
     - `embedding_server`: `embedding_server.py:616`
     - `knowledge_server`: `knowledge_server.py:308`
     - `cli`: `cli.py:82`
     - `editor_server`: `managed_service_server.py:223`
     - `embedding_live_smoke`: `embedding_live_smoke.py:185`
     - `editor_smoke` child: `editor_smoke.py:984`
     - `flux2_smoke` child: `flux2_smoke.py:1072`
     - `editor_qualification` parent: `editor_smoke.py:257`, `editor_concurrency_smoke.py:107`
     - `flux2_qualification` parent: `flux2_smoke.py:652`, `flux2_service_concurrency_smoke.py:534`
     - `qwen21_qualification` parent: `qwen21_qualification.py:911,921,934`
3. **Preflight of every policy a process may execute before model load:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:494-495`. `initialize_owned_torch_precision(policies, entrypoint)` strictly rejects multi-policy specifications up front: `if len(set(policies)) > 1: raise TorchPrecisionError("unsupported_precision_baseline: mixed policies in one process")`.
   - Furthermore, prior to any model or pipeline load, all backends call `require_owned_torch_precision(torch, config.allow_tf32)`:
     - `sam3_adapter.py:126`
     - `local_editor.py:71`
     - `flux2_editor.py:516`
     - `qwen21_editor.py:877`
     - `editor_safetensors.py:901`
     - `qwen_embedding_backend.py:439`
     - `embedding_gemma2_backend.py:396`
   - If a process encounters a second policy, `torch_precision_ownership` refuses with `unsupported_precision_baseline: process does not own this policy` before model load.
4. **Ownership marker from verified initialization bound to process and policy, included in closed schema and hash scopes:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:422-448,462-470`. `_PrecisionOwner` binds `torch`, `process_id` (`os.getpid()`), `policy`, `owner_id` (32-character hex UUID4 nonce), and `entrypoint`.
   - `validate_precision_owner` enforces the closed `torch-owned-cudnn-v1` schema.
   - Evidence binding:
     - `editor_contracts.py:737,743-745`: `TorchExecutionPrecision.precision_owner` validated. Managed evidence requires ownership marker.
     - `sam3_contracts.py:221,233-238`: `SamResponse.precision_owner` validated.
     - `embedding_server.py:357`: `/v1/service-info` includes `current_precision_ownership()`.
     - `embedding_gemma2_backend.py:453` and `qwen_embedding_backend.py:351`: recorded in `execution_precision`.
     - `editor_smoke.py:246-248,429-431` and `flux2_smoke.py:501-503,640-643`: subprocess runners verify child process PID matches `precision_owner["process_id"]`.
   - Hash scope integration:
     - `editor_concurrency_smoke.py:976`: `SERVICE_IMPLEMENTATION_FILES` includes `resources.py`.
     - `editor_smoke.py:1326-1328`: `_implementation_sha256` binds `resources.py` and `editor_contracts.py`.
     - `embedding_live_smoke.py:408-410`: `_IMPLEMENTATION_FILES` binds `resources.py` and `config.py`.
     - `flux2_service_concurrency_smoke.py:711`: `SERVICE_IMPLEMENTATION_FILES` binds `resources.py`.
     - `flux2_smoke.py:1250-1253`: `_implementation_sha256` binds `resources.py` and `editor_contracts.py`.
     - `qwen21_qualification.py:242,262`: `BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES` bind `resources.py` and `editor_contracts.py`.
5. **One policy per process as validated configuration behavior:**
   - **Status: SATISFIED.**
   - Evidence: `configs/README.md:369-373`; `docs/note/N065-explicit-model-precision.md:47-48`; `resources.py:494-495,456-460`. Mixed-policy configuration is rejected at preflight and runtime.
6. **No baseline restoration and no cuDNN writes inside scopes:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:819,680-682`. Scopes write and restore only `torch.backends.cuda.matmul.fp32_precision`. cuDNN conv/rnn selectors are never written or restored inside `torch_tf32_scope`. cuDNN baseline established once at process start persists for process lifetime. No cuDNN DEFAULT sentinel restoration is attempted.
7. **Non-owned processes refuse with a precise reason code:**
   - **Status: SATISFIED.**
   - Evidence: `src/resources.py:418-419,459-461`. Raises `TorchPrecisionError(code="unsupported_precision_baseline")`.
   - Error code explicitly propagated without loss of detail:
     - `sam3_adapter.py:128,208-210`: mapped to `Sam3AdapterError("unsupported_precision_baseline")`.
     - `local_editor.py:61-63,82-84`: mapped to `LocalEditorError("unsupported_precision_baseline")`.
     - `flux2_editor.py:485-487,497-499`: mapped to `LocalEditorError("unsupported_precision_baseline")`.
     - `qwen21_editor.py:845-847,857-859`: mapped to `LocalEditorError("unsupported_precision_baseline")`.
     - `qwen_embedding_backend.py:193`: mapped to `QwenEmbeddingBackendError("unsupported_precision_baseline")`.
     - `embedding_gemma2_backend.py:267`: mapped to `EmbeddingGemma2BackendError("unsupported_precision_baseline")`.
     - Worker protocols allow `"unsupported_precision_baseline"`: `sam3_process.py:479`, `sam3_worker.py:121`, `editor_process.py:756`, `editor_worker.py:318`.

---

## 3. Analysis of Findings F2, S1, S2, S3, F3, F4

### F2 (P2): Snapshot uses aggregate legacy cuDNN getter
- **Status:** **FIXED.**
- **Bug Class Closed:** **Yes.**
- **Evidence:** `src/resources.py:658-660`. In `_precision_snapshot`, `cudnn=(backends.cudnn.conv.fp32_precision, backends.cudnn.rnn.fp32_precision)` captures the op-qualified selectors. `backends.cudnn.fp32_precision` is captured as part of `parents_and_cpu`. The aggregate legacy property `backends.cudnn.allow_tf32` (which raises when conv and rnn differ or in new-API configurations) is dropped from the snapshot and evidence derivation (`resources.py:701,716-717`). A valid per-op `ieee` baseline (`conv="ieee"`, `rnn="ieee"`, parent `"none"`) is captured cleanly without error.

### S1 (P2): Evidence validates against its own rewritten request
- **Status:** **FIXED.**
- **Bug Class Closed:** **Yes.**
- **Evidence:** `src/resources.py:839,843-850,861-862`.
  1. `expected_evidence = dict(evidence)` stores a private expected mapping derived from the admitted snapshot and `allow_tf32`.
  2. Isolated copies are passed to logging: `extra={"tf32": dict(evidence), ...}`.
  3. Pre-yield check: `if evidence != expected_evidence: raise RuntimeError("Torch precision evidence changed before execution")`.
  4. Exit validation: in `finally:`, `if evidence != expected_evidence: raise RuntimeError("Torch precision evidence differs from execution")`, in addition to `validate_tf32_evidence(evidence)` and `torch_precision_ownership(torch, allow_tf32) != marker`.
  5. Any attempt by scope callers or handlers to rewrite the dictionary to opposite-policy evidence is rejected.

### S2 (P2): Exact readback omits independent legacy matmul state
- **Status:** **FIXED.**
- **Bug Class Closed:** **Yes.**
- **Evidence:** `src/resources.py:626-641,659,681,793-796,812-815,823-825,829,858`.
  1. `_legacy_matmul_observation(torch)` captures `torch.get_float32_matmul_precision()`. If readable, returns `("value", mode)`. If raising the inspected mixed-API error, returns `("unreadable", None)`.
  2. Baseline refusal: `if baseline.legacy_matmul[0] != "value": raise TorchPrecisionError("unsupported_precision_baseline: uncapturable legacy mode")`.
  3. Active state tracking: `_active_precision` records `legacy_matmul=observed.legacy_matmul`.
  4. Overlap refusal: `if observed.legacy_matmul[0] != "value": raise TorchPrecisionError("unsupported_precision_baseline: overlapping legacy state is unobservable")`.
  5. Exit restoration check: `_restore_precision(torch, baseline)` restores `cuda.matmul.fp32_precision` and asserts `_precision_snapshot(torch) == baseline`. If legacy mode was mutated (e.g. from `highest` to `high`), `snapshot != baseline` is detected, raising `RuntimeError` and poisoning the module (`_TF32_POISONED = True`).

### S3 (P2): Lifecycle defect on interruption
- **Status:** **FIXED.**
- **Bug Class Closed:** **Yes.**
- **Evidence:** `src/resources.py:724-762,779-780,816,835-840,852-871`.
  1. Outer `try:` envelope begins at line 779 before any selector mutation.
  2. Pre-publication mutation sets `unpublished = baseline`. If an interruption occurs before lease publication, `_finish_precision_lease` catches it and restores `unpublished`.
  3. Counted lease addition sets `_TF32_LEASES.add(token)`, `release_baseline = _TF32_BASELINE`, and clears `unpublished = None`.
  4. Release helper `_finish_precision_lease` retains restoration authority until `_restore_precision` finishes.
  5. Interruption during `_restore_precision` is caught (`except (KeyboardInterrupt, asyncio.CancelledError):`) and retried idempotently once.
  6. Failure to restore poisons the module (`_TF32_POISONED = True`).

### F3 (P3): Add regression tests killing surviving Claude mutants
- **Status:** **NOT FIXED.**
- **Bug Class Closed:** **No.**
- **Evidence:** `DELTA.diff` contains zero test files. No unit tests or mutant killing tests were included in the fix round delta.
- **Severity & Impact:** Severity is **P3**. In `src/resources.py`, the corresponding production code guards are implemented:
  - Exit drift checks run for all admitted users (`resources.py:854-864`), addressing Claude Mutant R1.
  - Joining-user drift check compares against `_TF32_ACTIVE` and unobservable legacy state (`resources.py:791-796`), addressing Claude Mutant R2.
  - Parent checks examine `[:3]` (`resources.py:514,806`), including `backends.cudnn.fp32_precision`, addressing Claude Mutant R3.
  However, tracked regression tests proving that mutant kill remains missing. Per review rules, an issue in unchanged code blocks only if P0 or P1; P3 test-protection gaps do not block.

### F4 (P3): Stale documentation in `configs/README.md` and N065
- **Status:** **FIXED.**
- **Bug Class Closed:** **Yes.**
- **Evidence:** `configs/README.md:359-373`; `docs/note/N065-explicit-model-precision.md:46-51`; `docs/note/README.md:63`. Prose updated to reflect process-owned cuDNN baseline, one-policy-per-process lifetime, precise refusal code `unsupported_precision_baseline`, and true-policy GPU qualification gate (Claude N1).

---

## 4. Invariant and Torch 2.14 API Verification

### Precision Selector Invariant
1. **Capture and restore exact Torch precision selector state including inheritance:**
   - Raw selector `cuda_matmul` captured (`"none"`, `"ieee"`, `"tf32"`).
   - Parent selectors captured (`backends.fp32_precision`, `backends.cudnn.fp32_precision`, `mkldnn.fp32_precision`, and CPU op selectors).
   - Baseline inheritance is verified (`parents_and_cpu[:3] == ("none", "none", "none")`).
   - Restoration sets `cuda.matmul.fp32_precision = baseline.cuda_matmul` and confirms exact snapshot equality.
2. **Record every changed selector:**
   - The scope's owned write set is strictly limited to `torch.backends.cuda.matmul.fp32_precision`.
   - At admission, `observed != _active_precision(baseline, allow_tf32, observed.legacy_matmul)` detects any undeclared selector changes.
3. **Refuse an uncapturable baseline before mutation:**
   - Non-neutral parents refuse before mutation (`RuntimeError("Torch inherited CUDA precision cannot be captured exactly")`).
   - Mismatched cuDNN baseline refuses before mutation (`RuntimeError("Torch cuDNN baseline must already match the requested policy")`).
   - Unreadable/unknown legacy mode refuses before mutation (`TorchPrecisionError("unsupported_precision_baseline: uncapturable legacy mode")`).

### Torch 2.14.0 API Citations
- `torch.backends.cuda.matmul.fp32_precision`: `torch/backends/__init__.py:63-78`, `torch/backends/cuda/__init__.py:185-191`. Supports `"none"`, `"ieee"`, `"tf32"`.
- `torch.backends.cudnn.conv.fp32_precision` and `torch.backends.cudnn.rnn.fp32_precision`: `torch/backends/cudnn/__init__.py:225-250`, `torch/backends/cudnn/rnn.py:121-127`.
- `torch.backends.cudnn.fp32_precision`: CUDA/all cuDNN parent selector.
- `torch.backends.fp32_precision`: Generic/all parent selector.
- `torch.backends.mkldnn.fp32_precision`: CPU generic parent selector (`torch/backends/mkldnn/__init__.py:121-129`).
- `torch.get_float32_matmul_precision()`: `torch/__init__.py:1980-1984`. Returns `"highest"`, `"high"`, `"medium"`. When called during active `fp32_precision="tf32"`, raises `RuntimeError` matching `LEGACY_MATMUL_MIXED_ERROR_PREFIX`.
- `include/ATen/Context.h:504,547-560`: DEFAULT sentinel for cuDNN conv/rnn; distinct from NONE; initialized at startup.

---

## 5. Regression Check on Changed Lines

All 27 changed files in `DELTA.diff` were reviewed line-by-line:
1. No credential, path traversal, or leak defects introduced.
2. No framework or global side-effects introduced.
3. All literals classified:
   - Protocol-bound: `schema_version = "torch-owned-cudnn-v1"`, `PRECISION_ENTRYPOINTS`, `LEGACY_MATMUL_MIXED_ERROR_PREFIX`.
   - Safety-bound: `TorchPrecisionError.code = "unsupported_precision_baseline"`, PID and policy validation invariants.
4. Error handling: all exceptions in workers and servers preserve `unsupported_precision_baseline` and surface clear reason diagnostics without masking.
5. Concurrency: `_TF32_LOCK` protects all lease counting and state transitions; overlapping leases under false policy function correctly; overlapping leases under true policy cleanly refuse due to unobservable legacy mode.
6. Cleanup: `_finish_precision_lease` runs in nested `finally` blocks; lease tokens prevent leak; process poisoning prevents cascading contamination.

---

## 6. Verdict and Summary

- **Verdict:** **PASS**
- **Finding Count:** **1** (F3, P3, non-blocking test protection gap)
- **New Findings:** **0**

## PM note (2026-10-09)
- F3 "NOT FIXED" is a PM packaging error: the DELTA.diff given to Gemini covered src, configs and docs only and omitted tests/. F3 test coverage is verified by the Opus runtime delta review instead.
