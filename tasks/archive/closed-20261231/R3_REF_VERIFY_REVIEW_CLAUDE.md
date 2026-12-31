> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-REF-VERIFY attempt 1 review (opus-refverify-rev)

Reviewer: Claude Opus 5.5, effort high (`opus-qa-high`), single pass (decision 112). Diff `3a929196..e38fa7dd`, worktree `r3-ref-verify-rev`. **Verdict: RETURN** (F1 P1 wrong binding, F2 P2 red tracked test).

## Findings

### F1 P1 (wrong binding, blocks): VLM-dropped and unverified references reach the correction stage

- **Where:** `src/image_correction/generation_pipeline.py:2610` returns `outcome.images` (every retrieved blob). It flows to `_Pending.images` (`:2438`) and then to `CorrectionHandoff.reference_blobs` (`:3186`). `:2584` stores the unverified `outcome.service_bundle_bytes` unchanged. `generation_correction.py:232-273` (`_frozen`) filters blobs only by service-bundle membership. `auto_reference_stage.py:455` (`_use_frozen`) reuses every entry, and its audit is per keyword: it never sees the request's negation.
- **Probe:** `.tmp/rev/probes/test_probe_correction.py` (deleted). Verification `on`, correction `correct_when="always"`, `StubCorrector`, two scripted verifier answers:
  - `verdicts(R1="drop_conflict")`: job completed with no cap; 2 kept and 1 dropped. Yet `handoff.reference_blobs` holds 3 blobs, and the parsed service-bundle members are 3, including the dropped R1.
  - `ReferenceVerifierError("timeout")`: cap `reference_verification_unavailable`, 0 kept and 3 dropped. Yet all 3 unverified blobs are in the handoff and in the service bundle.
- **Expected** (brief, N084 note line 19, task row 6.4): "correction reuses the frozen, already-verified bundle". A dropped or unverified reference never conditions any editor.
- **Impact:**
  - The R-250 negation drop ("a man without a hat" → hat reference) is undone at correction.
  - On `unavailable`, the correction pass can still return COMPLETED through `_correction_pass_is_bound`, so a job reaches a pass with references that were never verified. This is a false-pass path.
  - Fresh and resumed jobs differ: `_restore_bundle` loads only `bundle.references`.
- **Minimal fix:**
  - `_retrieve` returns only `{r.blob_id: images[r.blob_id] for r in bundle.references}`.
  - When verification ran, the correction handoff carries a service bundle restricted to the kept members, or no frozen bundle (`retrieved=None`) when the status is `unavailable` or every reference was dropped.
  - Add regression tests for drop and unavailable together with correction.
- **Bug class:** verified view versus raw view of the same retrieval (the filtered bundle is used for one consumer, the raw outcome for another). Siblings probed:
  - generator images: OK (2 sent);
  - acceptance `references`: OK;
  - stored `reference` artifacts: OK (kept only);
  - resume `_restore_bundle`: OK;
  - correction handoff blobs: **leak**;
  - stored `service_bundle` artifact plus `bundle_id`/`bundle_sha256` in the correction record (`:3021-3022`): **unverified**.

### F2 P2 (blocks: tracked suite red): priority pin not updated

- **Where:** `tests/unit/test_r3_gen_enhance_deadline.py:954` asserts `_HEAVY_PRIORITY == {"enhancement": 0}`. The diff adds `"reference_verification": _ENHANCEMENT_PRIORITY` at `generation_pipeline.py:195-198`.
- **Command:** the limiter run of the 40 importer files listed below gives `1 failed, 2204 passed`, with `FAILED ...::test_the_priority_table_ranks_only_the_enhancement_ahead` and the diff "Left contains 1 more item: {'reference_verification': 0}".
- **Impact:** Ubuntu CI will be red. The task file's "checks green" claim does not cover this importer of `generation_pipeline`.
- **Minimal fix:** decide the priority. The task log at 17:05 chose the default priority; the code and note use the enhancement priority. Then update the pin, with the reason, or revert to the default priority.
- **Class:** an invariant pinned by a sibling suite. Swept the other `_HEAVY_PRIORITY` and `_ENHANCEMENT_PRIORITY` uses in `tests/unit`: only `:803` (usage, unaffected).

### Nonblocking (P3)

- **P3-a, docs:** open question 6 in `tasks/R3_REF_VERIFY_TASK.md:199` is wrong.
  - A mode flip changes the runtime config digest (`runtime_settings_identity_payload`, `config.py:8210`; `correction_runtime.py:1999`; `generation_entry.py:105`), so the resume is refused with `config_changed` (`generation_pipeline.py:1250`; test `test_rf_another_configuration_ends_the_job_failed_config_changed`).
  - No unverified pass via resume. **Not a defect**; correct the text.
- **P3-b, tests (mutant MA survived):** removing `or ledger.sha256 != bundle.ledger_sha256` (`generation_reference_verification.py:377`) leaves all 54 tests passing.
  - The `ledger` case of `test_a_request_or_ledger_that_is_not_the_bundles_is_refused_before_any_call` changes the ledger's prompt digest too, so the second clause catches it.
  - Add a case where the prompt digest is the same but the requirements differ. The code itself is correct.
- **P3-c, docs:** the N084 note (`docs/note/N084-generation-reference-verification.md:19`) claims correction reuses the verified bundle; that is false until F1 is fixed.
- **For the PM:** this branch's N084 note number may collide with implementer A's; renumber at integration if needed.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Binding: blob sha, request and ledger digest, VLM identity, wire ids | Clean in the module; **F1** at correction | Unit suite; parser probe (16 adversarial replies refused: trailing text, fence, case/Unicode/space ids, extra key, NaN, duplicate key, depth 200, 513-char reason, blank reason, bool, 5000-digit int, BOM); schema enum is exactly the call's ids |
| Order, duplicate, missing, extra or unknown ids | Fail closed | Properties pass with `--hypothesis-profile=explore` (4 passed) |
| No verdict reused across jobs | Clean | `test_concurrent_jobs_on_the_same_blobs_are_verified_independently`; orchestrator `is_verification_of` (mutant MC killed) |
| Stored bundle = verified; resume reuses it | Clean | Pipeline tests; `_restore_bundle` |
| Correction reuses the verified bundle | **F1** | Probe |
| Cap never a pass; open question 6 | Cap recorded, `completed_unverified`; open question 6 not reachable (P3-a); but see F1 for correction | Code paths and tests |
| Semantics: verbatim request, no word lists, R-225, R-232 | Clean | Payload test; no keyword logic in the module; drops not caps; Gemini/cloud `not_applicable` unit test (no pipeline-level Gemini test, nonblocking) |
| Prompt injection | Template constant and "data, never instruction" in the system text; forged or extra ids refused | Unit test; parser probe. A VLM that is persuaded to answer `keep` is a live-quality limit, `not_run` |
| Lifecycle: heavy slot, cancel, overrun, deadline, R-249 timing | Clean apart from **F2** (priority pin) | Pipeline tests; per-call timeout = min(setting, remaining) |
| Protocol: chunking, bounded JSON, depth row, prompt contract, README row | Clean | Depth inventory row matches the call; prompt contract mirror test; README row present |
| Config audit: required fields, `on` in all 6 profiles, override/refusal tests | Clean | `test_generation_retrieval_config` (in the suite run); `vlm_stage` routing verified (verification is not in `STAGE_TO_ROLE`, so it uses primary vision) |
| Evidence hash scope | New module correctly out of every scope | Generation-only, imported by no scoped module; `config.py` only names it in a validator method; `test_evidence_hash_scopes` passed |
| Docs | P3-a, P3-c, N084 collision | Read note, contract and README row |
| Mutants (3) | MA survived (P3-b); MB (reply-digest check removed) killed by `[unbound_digest]`; MC (orchestrator `is_verification_of` removed) killed by `[foreign_bundle]` | Scratch copy, focused files, `-x` |

## Commands (limiter, canonical `.venv`, `-p no:cacheprovider`, basetemp under `.tmp/rev/`)

- Importer suite, `-n 2`, 40 files (33 `test_generation_*` importers including both new files, `test_r3_e2e_generation_driver`, `test_r3_e2e_generation_http`, `test_r3_gen_enhance_deadline`, `test_json_depth`, `test_evidence_hash_scopes`, `test_r3_gen_8gb_profile`, `test_config`): **1 failed (F2), 2204 passed**.
- `--hypothesis-profile=explore tests/unit/test_generation_reference_verification.py -k property`: 4 passed.
- Probes: correction handoff (F1, reproduced); parser probe: 17 passed.

## not_run

- The roughly 180 other importers of `config.py`: that is effectively the full suite, which Ubuntu CI owns.
- Ruff and mypy: the author ran them; no concrete suspicion.
- Live VLM verdict quality, prompt-injection resistance of the real model, and multi-image llama.cpp: no GPU or model calls allowed.
- Windows/Ubuntu CI: the PM owns it.

Scratch `.tmp/rev/` deleted; no process left running.
