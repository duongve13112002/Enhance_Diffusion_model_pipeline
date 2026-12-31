> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿Reviewed `4dda173..7225d4d` on `r3-store-publish-race-20261007`. **No new blocking P0–P2 defect found. Two P3 findings remain.** Focused verification passed: **144 passed, 3 skipped**; both reviewer mutants were killed.

The no-clobber fix preserves complete-file publication, verifies equal-content losers, rejects different-content collisions, and retains creator inode binding and SUPPORT_PREVIEW cleanup ownership.

**Required tables checked first**

Both the Research evidence and Configuration audit tables are present. The selected primitives match their documented contracts: Linux links do not overwrite existing names, and CPython 3.12.10 uses `MoveFileExW` without replacement flags for Windows `os.rename`. Native Linux execution remains `not_run`. [Linux `link(2)`](https://man7.org/linux/man-pages/man2/link.2.html), [CPython 3.12.10 source](https://raw.githubusercontent.com/python/cpython/v3.12.10/Modules/posixmodule.c).

**Finding 1 — P3: incomplete staging cleanup on failures and crashes**

Location: [correction_jobs.py:1210](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-store-race/src/image_correction/correction_jobs.py:1210), especially ownership assignment at 1223 and cleanup at 1261.

- **Bug class/root cause:** temporary-artifact lifecycle leakage. Ownership is recorded only after successful writing and `fsync`; interrupted processes also have no staging recovery.
- **Exact probes:** create a job; call `add_artifact(..., REQUEST, "text/plain", b"complete")`. Separately inject `OSError(ENOSPC)` from `fsync`, and write three bytes before raising `ENOSPC`. For crash probes, call `os._exit()` immediately before publication or immediately after successful publication, then reopen the store and retry.
- **Observed:** both write-failure probes left one staging file, zero blobs and zero records. A crash before publication left staging. A crash after hard-link publication left staging plus a complete blob; retry registered the complete blob but retained the old staging alias. Windows rename left no staging after publication.
- **Expected:** handled write failures remove owned staging; abandoned crash staging has a controlled recovery path.
- **Why it matters:** repeated failures accumulate files. No partial content was accepted, and no data loss or false success occurred.
- **Sibling sweep:** audit-service `fsync` failure removed its partial file; `knowledge_store` records temporary identity before writing; the new publish helper correctly assigns cleanup to callers.
- **Minimal fix:** record validated ownership before writing, retain post-write validation, and separately define guarded orphan recovery that cannot remove an active writer’s files.
- **Evidence:** **reproduced**. The graceful-failure leak predates this delta; the POSIX publication step adds the post-publish staging-alias crash state.

**Finding 2 — P3: five handoff hashes do not describe the reviewed bytes**

Location: [R3_STORE_1_PUBLISH_RACE_TASK.md:173](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-store-race/tasks/R3_STORE_1_PUBLISH_RACE_TASK.md:173).

- **Bug class/root cause:** evidence-summary drift. All five “After (final bytes)” values disagree with the current implementation hash functions and the cited `scope-digests.txt`.
- **Exact steps:** verify the three changed runtime files byte-for-byte against commit `7225d4d`; invoke the four hash functions named in the task’s scope section; compare all five results with its table.
- **Observed:** the hashes below match the cited report, but differ from the task table.
- **Expected:** the handoff table and report identify the reviewed source bytes consistently.
- **Why it matters:** copying these handoff values into integration records would produce incorrect evidence bindings. No evidence was rebound during this review.
- **Sibling sweep:** all five changed top-scope rows disagree. The six base/service scopes contain no changed member files.
- **Minimal fix:** correct the handoff table from the retained report/current formulas, then requalify the final integration bytes.
- **Evidence:** **reproduced**; documentation-only and non-blocking for this attempt.

| Changed scope | Actual hash on reviewed worktree |
|---|---|
| gemini-reference | `356e0df50aeb4f12b517e771d0f95e6b255b0252e88320b5fd96b2eda2ffbde6` |
| flux-http | `46574fcfbea54b128bbe397d22533b9a7d41e2259f5990642f31c122af24aada` |
| qwen-http | `b76a01bdf12944b5c66b79a5f57c92306baf0006b4c47a9f01e4c7e4eab60e7b` |
| served | `aa2adb52a2c5d3a6c7927f74847b92bc8b632ec80cdf42d95340adf3100f2d56` |
| capacity-one | `694d9b54fe6e7799713ecdcf68e8a230b42b4b3d73d94280d55cfc1a801960d8` |

**Known residuals**

- **R1 confirmed, with broader failure coverage.** `_adopt_exact_local_files` reaches `_write_manifest_marker` outside the acquisition lock. Holding the marker open reproduced `ArtifactBootstrapError` on Windows. Pausing another adopter after marker-partial `fsync` also caused a second `ensure()` to raise `ArtifactDownloadDisabledError`, because the strict inventory rejects the transient `.part`. Retry succeeded after publication; fixture bytes remained unchanged and no download occurred. The `.part` path is platform-neutral by inspection; Linux reproduction is `not_run`. Locking adoption remains an appropriate separate fix.
- **R4’s predicted textual conflicts were refuted at the available heads.** Six copied-file three-way merges—`correction_jobs.py` and `audit_service.py` against each branch—returned zero conflicts. Heads were A3 `2896e4b`, depth `58f4c01`, semantic `d48185e`. Shared-file overlap remains real; combined semantic integration was not tested.

**Configuration audit, row by row**

No setting, schema, deployment default or profile changed.

| Audit row | Classification | Verification |
|---|---|---|
| Unsupported hard-link errno set | protocol-bound | Errno classification and fail-closed tests passed |
| `"nt"` / `"posix"` adapter mapping | safety-bound | Mapping and both adapter tests passed |
| `ENOSYS` mapping | protocol-bound | Unknown-platform and unavailable-link tests passed |
| `follow_symlinks=False` | safety-bound | Link publication/inode tests passed; native Linux pending |
| Store diagnostic strings | protocol-bound | Publication refusal, destination and collision tests passed |
| `raw-response-path-conflict` | protocol-bound | Existing-name and concurrent different-content tests passed |
| Test bounds, limits and example counts | test-only | Reviewed; no production setting introduced |

**Verification**

Canonical CPython **3.12.10** ran read-only with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash worktree `PYTHONPATH`, and reviewer-owned TEMP/TMP. Import origin was asserted in the parent, child probes, pytest workers and mutant processes.

The focused command was:

```text
python -m pytest -p reviewer_guard -p no:cacheprovider -n 2 -q
  --hypothesis-profile=explore
  --basetemp=.tmp/review-sol-store1/pytest
  -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-store-race/src
  tests/unit/test_artifact_publish_race.py
  tests/unit/test_support_preview_operator.py
  tests/unit/test_correction_jobs.py
  tests/unit/test_evidence_hash_scopes.py
  tests/unit/test_safe_artifact_io.py
  tests/integration/test_qwen_audit_service.py
```

Result: **144 passed, 3 skipped, 321.70 seconds**. All skips required unavailable link privileges.

Two copied-source mutants were killed:

| Mutant | Killing test |
|---|---|
| Skip digest validation for an existing store blob | Existing-content Hypothesis property |
| Skip audit loser verification | Concurrent audit collision test |

No full suite, lint/mypy replay, GPU/provider execution or native Linux run was performed. The new properties retain their explicit 25/50-example limits despite selecting `explore`, as documented by R5.

**Coverage**

| Dimension | Result |
|---|---|
| Correctness | Creator and loser semantics pass; different bytes refused |
| Edge and failure paths | Unsupported primitives, collisions, write failures and abrupt exits covered |
| Security and secrets | Containment and ownership checks reviewed; no credential inspection |
| Evidence binding | Import closures pass; five scopes stale; handoff mismatch reported |
| Configuration audit | Every supplied audit row checked |
| Lifecycle and cleanup | Normal cleanup passes; P3 staging residual reproduced |
| Concurrency | Forced interleavings and concurrent writer properties pass |
| Platform neutrality | Windows native; link adapter exercised on NTFS; Linux `not_run` |
| Tests | Focused set passes; two reviewer mutants killed |
| Docs | Required tables present; hash-table correction needed |

Tracked files remained unchanged; HEAD remains `7225d4dd10800a73329b4603c1281edf2dd20a6e`. No commit or push occurred. The reviewer-owned temporary tree was deleted: **1,481 files, 30,227,804 logical bytes**. No reviewer temporary artifacts remain.

VERDICT: READY

Codex session ID: 01a1162a-6082-7ad1-87d1-af0155554ea7
Resume in Codex: codex resume 01a1162a-6082-7ad1-87d1-af0155554ea7
