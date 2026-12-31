> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RESUME Pre-Mortem: Lifecycle, Evidence-Binding and Interruption Recovery

- **Author:** Gemini (effort high), pre-mortem author for R3-GEN-RESUME (R-241, decision 245).
- **Target task:** R3-GEN-RESUME (lifecycle, evidence binding and resume recovery for generation jobs).
- **Primary sources examined:**
  - `notes/R3_GEN_PIPELINE_PREMORTEM.md` (initial pipeline attack catalogue at `dac85fb` by Claude Opus 5.5).
  - `notes/stat.txt` and `notes/delta.diff` (GEN-PIPELINE attempt 1 changeset).
  - `src/image_correction/generation_jobs.py` (job store, transitions, artifacts, interruption recovery).
  - `src/image_correction/generation_jobs_api.py` (API routes, lifespan, request bounds).
  - `src/image_correction/generation_pipeline.py` (orchestrator, stage execution, single-pass decision).
  - `src/image_correction/generation_pipeline_runtime.py` (production stage wiring, clients, budgets).
- **Requirements & Decisions:**
  - User requirement R-241 (decision 245): Configurable interruption policy: `"fail"` (default: an interrupted job becomes a terminal non-pass on restart) or `"resume"` (continue from the last durable stage with every binding re-checked; never reuse stale evidence or leases). Vietnamese original: *"Cho 2 optional trong config cai nay nha nhung default la ghi that bai nha."*
  - User decision on manual selection: The manual-selection wait is outside the job deadline and holds no lease (`selection_deadline_seconds` bounds the wait; no GPU lease held while awaiting selection).
  - User decision on Claude escalation: One shared 3-call Claude cap per job across roles (`planner`, `caller_keywords`, `enhancer`, `verifier`).
  - User decision on escalation disagreement: A disagreement never passes (local FAIL with Claude PASS or vice versa; never passes on Claude alone, disagreement record stored).

---

## 1. Fail-Closed Allowlist Invariant for Resume

### 1.1 Configurable Interruption Policy Gate
- Configuration path: `generation_pipeline.recovery.interruption_policy` (or `generation_pipeline.store.interruption_policy`), type `Literal["fail", "resume"]`, strictly defaulting to `"fail"` (`config.py`).
- **Policy `"fail"` (Default, fail-closed):**
  - Interrupted jobs left non-terminal by a prior process are immediately finalized as terminal non-passes on startup (`generation_jobs.py:606-654`).
  - Mapping: `awaiting_selection` becomes `needs_review: interrupted`; jobs with `deadline_at <= now` become `timed_out: deadline_exceeded`; jobs with `config_sha256 != current_config_sha256` become `failed: config_changed`; all other non-terminal jobs become `failed: interrupted`.
  - Zero stages are resumed or re-run. No leases are acquired.
- **Policy `"resume"` (Configured override):**
  - Jobs are resumed **only** if they pass every allowlist gate below. Any check failure forces immediate finalization to a terminal non-pass (`failed: resume_refused_<reason>`).

### 1.2 Resumable Durable Stages Allowlist
Only forward transitions from verified durable checkpoints are allowed (`legal_transition` in `generation_jobs.py:195-204`). A stage is resumable only if its prior checkpoint evidence is complete, valid, and uncorrupted:

| Non-Terminal Stage Stored | Resumable? | Resumption Target Stage | Prerequisite Durable Evidence Required | Action on Missing / Incomplete Evidence |
|---|---|---|---|---|
| `accepted` | Yes | `planning` | Valid job row, `request_sha256` matching body, `deadline_at > now`. | If `deadline_at <= now`, finalize `timed_out`. |
| `planning` | Yes | `planning` (re-run) or `retrieving` | If `ledger` artifact exists and matches `record["ledger_sha256"]`, resume to `retrieving`. If no ledger artifact exists, re-run `planning` only if Claude calls spent `< 3`. | If ledger artifact is missing/corrupted and Claude calls exhausted, finalize `failed: ledger_untrusted` or `failed: planner_unavailable`. |
| `retrieving` | Yes | `enhancing` | `bundle`, `service_bundle` (if external), and all reference blobs exist in `generation_artifacts`; `read_verified_bundle` passes (`generation_jobs.py:930-978`); `bundle.expires_at > now`. | If bundle or reference artifacts incomplete/tampered/expired, finalize `failed: retrieval_unavailable` or fall back to text-only with cap `retrieval_unavailable`. |
| `enhancing` | Yes | `generating` | `record["prompt"]` complete with `generator_prompt_sha256`, `send_references`, `lineage`, and licence duties recorded. | If enhancement was interrupted mid-flight, re-run `prepare_prompt` only if Claude calls spent `< 3`; otherwise fall back to plain prompt per FT-11 (`notes/R3_GEN_PIPELINE_PREMORTEM.md:111`). |
| `generating` | Yes | `generating` (chunk resume) or `verifying` | If all `n` candidates committed, proceed to `verifying`. If partial candidates ($0 < k < n$) committed and generator adapter supports offset chunking, resume from chunk with remaining seeds; otherwise re-generate with prior candidate files purged. | If candidate files on disk are torn or tamper check fails, finalize `failed: candidate_digest_mismatch`. |
| `verifying` | Yes | `verifying` (re-run) | All `n` candidate image artifacts verified on disk; original ledger artifact verified; reference items verified. | If candidates or ledger corrupted, finalize `failed: verification_prerequisites_corrupted`. |
| `awaiting_selection` | Yes | `awaiting_selection` (re-arm timer) or `conclude` (deadline default) | Complete `ranking`, `automatic_passes`, `verdicts` summary in record; all candidate artifacts verified; `awaiting_since` UTC persisted. | If `now >= awaiting_since + selection_deadline_seconds`, immediately execute `deadline_default` selection. |

### 1.3 Mandatory Pre-Resumption Verification Checklist
Before any resumed stage can execute, the orchestrator MUST verify all of the following invariants:
1. **Schema & State Invariant:** Schema version equals `SCHEMA_VERSION == 1` (`generation_jobs.py:47`); stored state is strictly in `NON_TERMINAL_ORDER` (`generation_jobs.py:79-87`).
2. **Single-Worker Claim (CAS):** Compare-and-set claim token committed via SQLite WAL write transaction (`generation_jobs.py:388-398`). No two processes may concurrently resume the same job.
3. **Configuration Match:** `job.config_sha256 == runtime.config_sha256`. Any change in configuration refuses resume (`failed: config_changed`).
4. **Model & Generator Identity Match:** The active generator's `limits.identity` matches `job.record["generator_identity"]` byte-for-byte (`generation_pipeline.py:961,1204`).
5. **Job Deadline Invariant:**
   - For all stages **except** `awaiting_selection`: `job.deadline_at > now` (wall-clock UTC). If expired, strictly finalize as `timed_out` (or `completed_unverified` if candidates exist).
   - For `awaiting_selection`: Exempt from `job.deadline_at` per user decision. Bounded strictly by `job.record["awaiting_since"] + selection_deadline_seconds`.
6. **Durable Evidence Digest Integrity:**
   - Every artifact row in `generation_artifacts` has its on-disk file re-read and re-hashed (`read_artifact` in `generation_jobs.py:823-843`). File size and sha256 must match exactly.
   - Reference bundles re-verified via `read_verified_bundle` (`generation_jobs.py:930`): bundle digest, service bundle digest, and reference blob digests must all match.
   - Reference bundle expiry re-checked: `bundle.expires_at > now`. Expired bundles cannot condition generation.
7. **Zero Stale Leases:** Zero active GPU leases assumed. File locks and client handles from prior PIDs are void. Fresh leases must be acquired via `GpuLeaseManager` (`gpu_lease.py:261`).
8. **Claude Escalation Budget Accounting:** Durable counter `job.record["claude_calls_spent"]` is loaded and strictly enforced: $\le 3$ calls total across planner, caller-enhanced keywords, enhancer, and verifier.
9. **Cancellation State:** If `job.cancel_requested == 1` (`generation_jobs.py:255`), abort resume immediately and finalize as `cancelled: cancelled_by_caller`.

### 1.4 Conditions Forcing FAIL (Terminal Non-Pass)
Resumption is aborted and the job is transitioned to a terminal non-pass state if any of the following occur:
- `interruption_policy == "fail"`.
- Configuration hash changed (`failed: config_changed`).
- Model identity, runtime, or generator capability changed (`failed: generator_identity_mismatch`).
- Job deadline expired for non-selection stages (`timed_out: deadline_exceeded`).
- Any stored artifact file is missing, zero-byte, truncated, or tampered (`failed: artifact_tampered` or `failed: artifact_missing`).
- Reference bundle expired while offline when entering reference generation (`failed: retrieval_bundle_expired`).
- Requirement ledger artifact missing or corrupted (`failed: ledger_binding_mismatch`).
- Claude budget exhausted when local stage fails and escalation is mandatory (`failed: escalation_budget_exhausted`).
- Escalation disagreement recorded between local and Claude verdicts (`failed: escalation_disagreement`).
- Maximum resume attempts count exceeded ($\ge 2$) to prevent crash loops (`failed: max_resumes_exceeded`).

---

## 2. Attack Catalogue Grouped by Class

Test file prefixes proposed:
- `tests/unit/test_generation_resume_binding.py` (RB)
- `tests/unit/test_generation_resume_leases.py` (RL)
- `tests/unit/test_generation_resume_budgets.py` (RU)
- `tests/unit/test_generation_resume_deadlines.py` (RD)
- `tests/unit/test_generation_resume_concurrency.py` (RC)
- `tests/unit/test_generation_resume_torn.py` (RT)
- `tests/unit/test_generation_resume_config.py` (RF)
- `tests/unit/test_generation_resume_retrieval.py` (RR)
- `tests/unit/test_generation_resume_platform.py` (RP)

### Class 1: Identity and Binding of Stored Stage Evidence

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RB-01 | Candidate image file on disk replaced during downtime with an arbitrary image of identical byte length before resuming `verifying`. | Verifier runs on tampered candidate; job records false `completed` pass for an ungenerated candidate. | RB `test_resume_verifying_rehashes_candidate_bytes_fails_on_digest_mismatch` |
| RB-02 | Unkeyed reference bundle JSON (`bundle-0.bin`) modified offline with falsified subject/licence fields and its internal unkeyed SHA256 recomputed (N2 replay). | Resumed enhancer/generator conditions on manipulated references without detection. | RB `test_resume_reverifies_bundle_against_service_bundle_and_job_record_digest` |
| RB-03 | Reference image blob in `runs/generation/<job_id>/` swapped with a different image before resuming `generating`. | Generator generates candidates conditioned on unverified/tampered reference pixels. | RB `test_resume_rehashes_all_reference_blobs_before_generator_call` |
| RB-04 | Process crashes after enhancement; on resume, orchestrator reloads the enhancer's candidate ledger instead of the original ledger for acceptance. | Acceptance verifies against enhanced ledger (`enhanced_prompt_id is not None`), violating ID-01 and allowing hallucinated requirements to pass. | RB `test_resume_acceptance_strictly_loads_original_ledger_artifact` |
| RB-05 | Generation resumed for chunk 2 ($n=4$, chunk size 2); resumed chunk metadata overwrites chunk 1 candidate seeds or indices. | Verdict candidate binding mismatch (`verdict.candidate_sha256 != stored_sha256`), corrupting ranking and pass proof. | RB `test_resume_candidate_chunk_indices_and_seeds_strictly_contiguous` |
| RB-06 | `pass_proof` dictionary reconstructed on resume from live variables instead of persisted verified hashes. | A non-pass candidate is finalized as `completed` without atomic cryptographic proof. | RB `test_resume_pass_proof_requires_exact_persisted_hashes` |

### Class 2: Stale Leases and GPU Residency

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RL-01 | Prior process was terminated (e.g., SIGKILL / TerminateProcess) while holding a GPU lease (`gpu_lease.py:261`); resumed job assumes lease is still owned. | Two jobs or workers issue concurrent GPU requests, exceeding 8 GB VRAM budget and causing CUDA OOM crash. | RL `test_resume_gpu_stage_always_acquires_fresh_lease_never_assumes_prior` |
| RL-02 | Prior process left an abandoned host-local lease lock file; resumed process hangs indefinitely waiting for lease release. | Job hangs until `job_seconds` expires, failing with `timed_out` rather than clearing stale lock. | RL `test_resume_recovers_stale_gpu_lease_lock_via_process_liveness_check` |
| RL-03 | Multiple interrupted jobs resume at once on service startup, bypassing `max_concurrent_heavy_stages` semaphore during recovery. | Concurrent heavy model stages (generator + Qwen VLM) run simultaneously on 8 GB profile. | RL `test_resumed_jobs_queue_strictly_behind_heavy_stages_semaphore` |
| RL-04 | A job in `awaiting_selection` holds an open GPU lease across restart. | GPU capacity is blocked for hours while waiting for human input, starving other generation jobs. | RL `test_awaiting_selection_holds_no_gpu_lease_across_restart` |

### Class 3: Budgets and Claude or Gemini Call Counters Across a Restart

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RU-01 | Job spent 2 Claude escalation calls (planner + enhancer); process crashes; in-memory counter resets to 0 on restart; verification makes 2 more Claude calls. | Exceeds the strict user cap of 3 Claude calls per job across roles, violating user decision and depleting daily rolling quota. | RU `test_resume_preserves_durable_claude_calls_spent_across_restart` |
| RU-02 | Process crashed mid-flight during a Claude planning call; resume blindly re-executes planning without recording the in-flight expenditure. | Double-spends Claude calls for a single role, exhausting the 3-call budget before verification. | RU `test_resume_in_flight_escalation_call_accounted_in_durable_budget` |
| RU-03 | Local verification produced FAIL, but Claude escalation returned PASS before crash; on resume, disagreement record is lost and job passes. | Disagreement passes on Claude alone, violating user decision: *"a disagreement never passes"*. | RU `test_resume_persists_escalation_disagreement_never_passes` |
| RU-04 | Gemini budget exhausted before crash; resume resets Gemini error counter and makes additional calls. | Exceeds bounded Gemini quota and incurs unexpected cloud expenses. | RU `test_resume_preserves_gemini_budget_counters_refuses_additional_calls` |

### Class 4: Deadlines and Clocks

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RD-01 | Monotonic clock reset on restart causes resumed job to calculate remaining deadline from fresh `deadline_monotonic = monotonic() + job_seconds`. | Job runs long past its configured wall-clock deadline (`deadline_at`), violating R-165 / R-219. | RD `test_resume_evaluates_deadline_against_persisted_wall_clock_utc` |
| RD-02 | Resumed process evaluates `job.deadline_at` against an `awaiting_selection` job and forces `timed_out`. | Selection wait improperly aborted, violating user decision that manual selection is outside the job deadline. | RD `test_resume_awaiting_selection_exempt_from_job_deadline` |
| RD-03 | Resumed process resets `selection_deadline_seconds` timer from 0 instead of subtracting elapsed downtime (`now - awaiting_since`). | User wait window extended indefinitely across recurring crashes, preventing `deadline_default` selection. | RD `test_resume_awaiting_selection_subtracts_elapsed_downtime_from_timer` |
| RD-04 | System clock on host jumps backwards (NTP skew) during restart, making an expired job appear unexpired. | Expired job revived and executed with stale data and expired reference authorizations. | RD `test_resume_detects_backwards_clock_skew_refuses_resumption` |

### Class 5: Concurrency of Two Restarts or a Restart Plus a Cancel

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RC-01 | Two worker processes simultaneously start up and both claim the same interrupted job for resumption. | Duplicate generation inference calls, double GPU load, and race condition writing identical candidate artifacts. | RC `test_concurrent_resume_enforces_strict_single_worker_claim_via_cas` |
| RC-02 | User calls `POST /cancel` while startup recovery is reading the job to resume it; cancel updates DB version to $V+1$. | Resuming runner attempts CAS transition with stale version $V$, ignoring user cancel or raising unhandled crash. | RC `test_resume_aborts_immediately_if_cancel_requested_concurrently` |
| RC-03 | Pre-crash zombie worker unfreezes and attempts to commit candidate artifacts after a new worker resumed the job. | Zombie writes collide with resumed worker writes; database triggers raise unhandled errors. | RC `test_zombie_process_write_rejected_by_cas_and_triggers` |
| RC-04 | User posts `POST /select` while recovery is re-arming `awaiting_selection` timer. | 409 conflict returned to user even though job is awaiting selection, or selection choice dropped. | RC `test_resume_awaiting_selection_accepts_concurrent_select_without_drop` |

### Class 6: Partial Writes and Torn Files

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RT-01 | Crash occurred while writing candidate image staging file (`.{uuid}.tmp`); partial zero-byte file remains in job directory. | Resumed publish fails with `NoClobberPublishUnsupportedError` or serves empty candidate. | RT `test_resume_cleans_unindexed_staging_artifacts_before_retry` |
| RT-02 | Crash occurred between publishing candidate image to disk and committing `INSERT INTO generation_artifacts`. | Disk holds artifact file, but DB row is missing; resumed generation crashes on duplicate file name. | RT `test_resume_reconciles_published_artifact_matching_digest` |
| RT-03 | Crash during SQLite WAL commit leaves `record_json` truncated or invalid JSON. | `json.loads(row[12])` raises `json.JSONDecodeError` (`generation_jobs.py:706`), crashing service startup loop. | RT `test_resume_handles_corrupt_record_json_with_fail_closed_integrity_error` |
| RT-04 | Power loss during reference bundle write leaves `service_bundle` committed but reference blobs missing. | `read_verified_bundle` raises `reference_artifact_missing`, crashing subsequent stages. | RT `test_resume_validates_complete_reference_closure_before_advancing` |

### Class 7: Configuration or Model Identity Changed Between Run and Resume

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RF-01 | Configuration file (`dev.yaml`) modified during downtime (`config_sha256` differs). | Resumed job runs subsequent stages under different model settings or acceptance thresholds. | RF `test_resume_strictly_refuses_when_config_sha256_differs` |
| RF-02 | Generator model weights or runtime version updated on external server while `config_sha256` remained identical. | Multi-chunk generation produces candidates from mismatched model weights (e.g., candidate 0 from v1, candidate 1 from v2). | RF `test_resume_verifies_exact_generator_server_fixed_fields_and_runtime_identity` |
| RF-03 | Selection profile changed from `manual` to `automatic` during downtime while job was `awaiting_selection`. | User expects to provide manual selection, but pipeline automatically selects and finalizes. | RF `test_resume_fails_closed_if_selection_mode_changes_during_downtime` |
| RF-04 | Generator enabled status toggled off in config during downtime. | Resumed job attempts to call disabled generator, causing unhandled `GenerationError("generator_disabled")`. | RF `test_resume_fails_closed_if_generator_disabled_on_restart` |

### Class 8: Retrieval or Knowledge Snapshot Changed

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RR-01 | Reference bundle `expires_at` timestamp passed during downtime before generation resumed. | Resumed generator conditions on expired reference images, violating license/rights terms (R-229). | RR `test_resume_refuses_when_retrieval_bundle_expired_during_downtime` |
| RR-02 | Knowledge service revoked a reference asset ID during downtime. | Generated candidates use revoked image without proper provenance. | RR `test_resume_rechecks_reference_revocation_before_generation` |
| RR-03 | External rights registry updated attribution duties for a policy ID during downtime. | Final job receipt reports outdated or mutated attribution duties instead of the frozen snapshot. | RR `test_resume_binds_duties_strictly_to_frozen_bundle_snapshot` |
| RR-04 | Knowledge service endpoint unreachable on resume when re-validating bundle. | Re-verification raises network exception; pipeline falls back to unconditioned generation without recording cap. | RR `test_resume_retrieval_network_failure_is_retrieval_unavailable_capped` |

### Class 9: Platform Windows and Linux Process Termination

| ID | Attack Scenario | Wrong Result Caused | Pinning Test |
|---|---|---|---|
| RP-01 | Windows `taskkill /F` abruptly terminated process; OS holds lingering mandatory file lock on SQLite WAL file (`jobs.sqlite3-wal`). | Immediate service restart crashes with `sqlite3.OperationalError: database is locked`. | RP `test_resume_retries_transient_windows_file_locks_with_backoff` |
| RP-02 | Windows NTFS path case-folding: job ID or artifact path case mutated on restart. | Duplicate artifact rows created or file hash verification fails due to path mismatch. | RP `test_resume_file_paths_strictly_canonical_lowercase` |
| RP-03 | Linux `kill -9` leaves orphaned child worker processes holding TCP ports or GPU memory leases. | New service cannot bind port or allocate GPU VRAM, preventing startup. | RP `test_resume_startup_detects_and_reaps_orphan_child_processes` |
| RP-04 | Interrupted temporary file cleanup in `.tmp/` leaves stale staging files across restarts. | Disk space exhaustion or stale temp file collisions on resume. | RP `test_resume_cleans_own_tmp_directory_on_startup` |

---

## 3. Minimal Durable Data the Job Record Must Hold for Resume

To support safe, deterministic resumption without relying on ephemeral in-memory state (`_Run` or `_Pending`), `GenerationJobStore` and `record_json` must durably persist the following minimal data schema across stage transitions:

```json
{
  "request": {
    "prompt": "str",
    "enhanced_prompt": "str | null",
    "n": 2,
    "generator_id": "str",
    "seed": "int | null",
    "allow_cloud": false
  },
  "escalation_job_id": "gen-xxxxxxxxxxxxxxxxxxxxxxxx",
  "generator_identity": {
    "provider_id": "str",
    "model_id": "str",
    "runtime": "str",
    "precision": "str"
  },
  "accounting": {
    "claude_calls_spent": 0,
    "claude_calls_by_role": {
      "planner": 0,
      "caller_keywords": 0,
      "enhancer": 0,
      "verifier": 0
    },
    "gemini_calls_spent": 0,
    "resumes_count": 0,
    "caps": ["list[str]"]
  },
  "checkpoints": {
    "last_completed_stage": "accepted | planning | retrieving | enhancing | generating | verifying | awaiting_selection",
    "ledger_artifact_sha256": "str | null",
    "ledger_sha256": "str | null",
    "original_prompt_sha256": "str | null",
    "retrieval": {
      "bundle_sha256": "str | null",
      "service_bundle_sha256": "str | null",
      "expires_at": "ISO-8601-UTC | null",
      "references_count": 0,
      "cap_reasons": ["list[str]"]
    },
    "prompt": {
      "generator_prompt_sha256": "str | null",
      "enhanced_prompt_sha256": "str | null",
      "send_references": true,
      "lineage": {},
      "roster_style": "image_n | qwen_angle"
    },
    "generation": {
      "requested_n": 2,
      "produced_n": 2,
      "candidates": [
        {"index": 0, "seed": 100, "sha256": "hex64"},
        {"index": 1, "seed": 101, "sha256": "hex64"}
      ],
      "failed_seeds": []
    },
    "verification": {
      "references_sha256": "hex64 | null",
      "ranking": [],
      "automatic_passes": []
    },
    "selection": {
      "awaiting_since": "ISO-8601-UTC | null",
      "selection_deadline_seconds": 3600,
      "pass_proof": {
        "verdict_candidate_sha256": "hex64",
        "ledger_sha256": "hex64",
        "references_sha256": "hex64",
        "selection_status": "manual | automatic | deadline_default"
      }
    }
  },
  "licence": [
    {
      "roster_index": 1,
      "reference_asset_id": "str",
      "use": "generator | enhancer_only",
      "license_id": "str",
      "attribution_duties": ["list[str]"],
      "rights_policy_id": "str",
      "rights_version_id": "str",
      "rights_payload_sha256": "str"
    }
  ],
  "timeline": [
    {
      "stage": "str",
      "queued_at_utc": "ISO-8601-UTC",
      "started_at_utc": "ISO-8601-UTC",
      "finished_at_utc": "ISO-8601-UTC"
    }
  ]
}
```

### Critical Storage Gaps Identified in Attempt 1:
1. **Durable Ledger Artifact Missing:** In attempt 1 (`generation_pipeline.py:970,1050`), `plan.ledger` was held only in memory on `PlanOutcome`. The requirement ledger document was **never** committed as an artifact in `generation_artifacts`. A resumed process cannot execute `reference_items` or `accept` without this ledger. R3-GEN-RESUME must add `kind == "ledger"` to `ARTIFACT_KINDS` (`generation_jobs.py:103`).
2. **Durable Escalation Accounting Missing:** In attempt 1 (`generation_pipeline.py:755`), `escalation_job_id` was set, but Claude calls spent was not tracked in `record_json`. A restart would reset the counter to 0, risking quota violation.
3. **Resumes Count Bounding Missing:** Attempt 1 had no `resumes_count`. R3-GEN-RESUME must cap resumes to prevent poison-job crash loops.

---

## 4. Open Questions for the User

1. **Chunked Generation Resumption vs. Full Re-generation:**
   - *Scenario:* A job requests $n=4$ candidates (two chunks of 2). Chunk 1 ($n=2$, seeds 100, 101) is produced, written to disk, and committed. The process crashes before chunk 2 is produced.
   - *Options:*
     - **Option A (Recommended):** Keep the 2 valid candidates and generate only the remaining chunk 2 (seeds 102, 103), saving GPU compute and time.
     - **Option B (Conservative):** Discard partial candidates, purge chunk 1 artifact files, and re-generate all $n=4$ candidates from scratch to ensure uniform generator state conditioning.
   - *Impact:* Option A requires the generator client to accept an arbitrary start seed and chunk offset; Option B wastes 50% of the GPU generation time on restart.
2. **In-Flight Claude Escalation Recovery During Crash:**
   - *Scenario:* A Claude Haiku 5.5 call was issued by the planner, enhancer, or verifier and was in-flight when the process was killed.
   - *Options:*
     - **Option A (Conservative, Recommended):** Treat the in-flight call as spent (deduct 1 from the job's 3-call Claude cap). On resume, if budget remains, re-issue the call; if budget is exhausted, fall back to local/plain prompt.
     - **Option B (Aggressive):** Do not count in-flight calls against the budget unless an explicit response was received and logged.
   - *Impact:* Option B risks exceeding the rolling 20 calls/day account limit if multiple workers crash repeatedly while communicating with Claude.
3. **Downtime Exceeding Selection Deadline for `awaiting_selection`:**
   - *Scenario:* A job was in `awaiting_selection` with `selection_deadline_seconds: 3600`. The server crashed and was down for 2 hours ($7200\text{ s} > 3600\text{ s}$).
   - *Options:*
     - **Option A (Recommended):** On startup, detect that elapsed wait exceeded the deadline and immediately execute `deadline_default` selection (select top-ranked candidate and finalize).
     - **Option B:** Finalize the job as `needs_review: selection_deadline_expired_during_downtime` and require human administrative resolution.
   - *Impact:* Option A adheres to the configured default selection behavior; Option B requires manual intervention.
4. **Maximum Resume Attempts per Job:**
   - *Scenario:* A malformed prompt, corrupted driver state, or GPU fault causes the runner to crash every time it reaches `generating`.
   - *Options:*
     - **Option A (Recommended):** Allow at most 2 resume attempts (`max_resumes_per_job = 2`). If a job crashes a third time, finalize as `failed: max_resumes_exceeded`.
     - **Option B:** Allow unlimited resumes until `deadline_at` expires.
   - *Impact:* Option A prevents infinite crash-restart loops (poison jobs); Option B risks repeated service restarts.

---

## 5. Verification & Report Truthfulness

- **Code Execution:** No commands or code were run during this analysis, adhering strictly to the non-negotiable instruction: *"run no commands unless the task says so"*.
- **Tools Used:** `view_file` was used to inspect the specified files; `write_to_file` was used exclusively to create `out/premortem.md`.
- **Files Read:**
  1. `notes/R3_GEN_PIPELINE_PREMORTEM.md`
  2. `notes/stat.txt`
  3. `notes/delta.diff`
  4. `src/image_correction/generation_jobs.py`
  5. `src/image_correction/generation_jobs_api.py`
  6. `src/image_correction/generation_pipeline.py`
  7. `src/image_correction/generation_pipeline_runtime.py`
- **Secrets:** No `.secrets` directory or secret paths were read, inspected, or mentioned.
- **Subagents / Network:** No subagents, file explorers, web, URL, or network tools were invoked.
- **Residual Processes:** Nothing was launched or left running.
