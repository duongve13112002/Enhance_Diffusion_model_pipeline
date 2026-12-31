> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SELECT-ACCEPT a2: delta re-review (Claude Opus 5.5, effort high)

- **Scope:** `git diff 4efadf9 0ade2d7`, read against the a2 section of `tasks/R3_GEN_SELECT_ACCEPT_TASK.md` and `tasks/R3_GEN_SELECT_ACCEPT_A1_REVIEW_CLAUDE.md` (decision 112 step 5: delta only).
- **Verdict: FAIL.** One P2: the F-01 (c) class is closed for reports and counters but not for identity. The new `CandidateVerdict` re-check accepts a pass that drops or swaps the reference-identity obligation. F-01 (a, b, d), F-02, F-03, F-04, F-05, Gemini F-01, N-1 and N-3 are fixed, and the changed lines show no other regression.
- **Environment:** project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted to be the worktree `src` for the delta tests and the scratch copy `src` for probes and mutants. Every test command ran through `test_slot.py` with `-n 2` or less (`-n 0` was used only to print probe output). The scratch copy held the allowlist only (`src tests prompts configs contracts scripts tasks` plus `pyproject.toml`) under `.tmp/gsa2-review-claude/`.

## Findings

| ID | Sev | File:line | Class and root cause | Exact steps | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| A2-F01 | P2 | `generation_acceptance.py:364-374` (verdict identity re-check), `:189-215` (`IdentityEvidence`), `:691-698` | **Identity and binding (the F-01 (c) class, identity sibling not swept).** The verdict binds its report to `references_sha256`, so it knows references exist. But the identity re-check compares only `candidate_sha256`, `owner_run_id`, `len(items) == identity_total` and the confirmed count. It never ties `identity_total` or the items' reference digests to `references_sha256`. `IdentityEvidence` carries no references digest that the verdict could compare. | Ledger `PROMPT_TAGS`, one reference `k1` assigned to `r0`, a clean report produced under that reference (`make_report(..., references=refs)`). (1) `v = judge_candidate(..., references=refs, identity_failure="judge_missing")`, then `dataclasses.replace(v, status=PASSED_AUTOMATED_CHECKS, reason_codes=(PASS_REASON,), identity_total=0)`. (2) The same on a verdict whose judge said `mismatch`, also with `identity=None`. (3) The `mismatch` verdict with `identity=identity_evidence(c0, other_refs)` (same candidate and owner, other reference bytes) and `identity_matches=1`. Then `rank_candidates([forged])` and `select_candidate`. | All three are **accepted**: `passed=True`, the report is the genuine one, and automatic selection returns the forged pass (`IDDROP: ACCEPTED forged pass True True`, `IDDROP: selected passed True`, `IDDROP2: ACCEPTED`, `IDREF: ACCEPTED`). Expected: `verdict_binding_invalid`, because the verdict's own `references_sha256` names a reference that was never confirmed. The a2 invariant states that identity evidence is re-checked against "each reference digest" at construction. That holds in `judge_candidate` (`:925-929`), not in the verdict. Case (1) uses only genuine evidence, so it is the same reach as the triaged a1 F-01 (c). | Add `references_sha256` to `IdentityEvidence`, set by `judge_reference_identity` from `references_sha256(references)`, and check it in `judge_candidate` (`identity_reference_mismatch`). In `_require_bound_evidence`: if `references_sha256 == references_sha256(())` (module constant), require `identity_total == 0` and `identity is None`. Otherwise require `identity_total >= 1`, and if `identity` is set, `identity.references_sha256 == self.references_sha256` and `len(identity.items) == identity_total`. A pass with references then also needs `identity is not None`. Add tracked tests for (1), (2) and (3), and extend a property with the replace-from-genuine-donors hunt below. | reproduced (probe tests `test_probe_identity_obligation_dropped_by_replace` and `test_probe_identity_items_for_other_reference_bytes_in_verdict_replace`; Hypothesis hunt `test_hunt_all_fields` and `test_hunt_without_identity_total`) |

### Sibling sweep for A2-F01 (decision 130)

The Hypothesis hunt (`--hypothesis-profile=explore`, 3000 examples per test) built a pass with `dataclasses.replace` from 54 genuine verdicts of one job. They covered 3 candidates × 3 report outcomes × 3 identity states (match, mismatch, not judged) × 2 cap states, and the hunt swapped in fields from same-index donors.
- **Report, counters, prompt, rows, references digest (fields other than identity and caps):** no forged pass in 3000 examples. F-01 (c) is closed for reports.
- **`identity_total` dropped:** accepted (A2-F01 (1) and (2)).
- **Identity items for other reference bytes on the same candidate:** accepted (A2-F01 (3)).
- **Identity evidence of another candidate or job:** refused (`judge_candidate`: `identity_binding_mismatch`; verdict: `verdict_binding_invalid`).
- **Two genuine judgements of the same candidate and references with different outcomes (a `match` run replacing a `mismatch` run):** accepted. No digest can tell two runs of the same judge on the same inputs apart; only a run nonce would. This is a note, not part of the finding.
- **`cap_reasons` dropped (a capped verdict flipped to a pass):** accepted. Caps are job state that the verdict cannot prove. A result-level check that every verdict of one job carries the same `cap_reasons` would catch a mixed tamper. This is non-blocking note N-A.
- **Fabricated `IdentityEvidence` or `GenerationVerificationProvenance` (hand-built with matching digests):** accepted. That is authenticity, which no constructor re-check can give (the same holds for a1 F-01 (c)). A sealed producer would be needed. Recorded as a residual, not a finding.

## Triaged a1 findings: re-check

| a1 ID | Result | How checked |
|---|---|---|
| F-01 (a) rows and prompt | **Fixed.** The rewritten negation and count rows plus the enhanced prompt, sent through the **real** `verify_generation_live` producer (not the report double), raise `verification_requirement_binding_mismatch`. A prompt-only rewrite (one trailing space) is refused. The honest request still passes. Producer and consumer use the same digest functions, and no model field normalizes text (`VerificationModel` has no strip or NFC; validators only test for blank), so honest digests agree byte for byte. | my a1 probe, rerun (`test_probe_f01a_real_verifier_rewritten_rows_refused`) |
| F-01 (b) identity reuse | **Fixed** for another candidate and job (`identity_binding_mismatch`) | my a1 probe, rerun |
| F-01 (c) forged verdict | **Fixed for the report** (`verdict_binding_invalid`); see A2-F01 for identity | my a1 probe, rerun, and the hunt |
| F-01 (d) hand-built result | **Fixed:** `verdicts_span_jobs` and `ranking_order_invalid`; `best` is re-derived | my a1 probe, rerun |
| F-02 DINO deadline | **Fixed.** My a1 trickle (0.5 s total, 0.4 s read, 10 × 0.2 s) gives `deadline_exceeded` at 0.53 s (was 2.06 s). Siblings: a trickling 503 under 5 attempts with 0.9 s total ends at 0.91 s; stalled headers end at 0.50 s; a job deadline 0.3 s ahead under a 60 s client deadline ends at 0.31 s. The job deadline flows from the driver (tracked test). | my a1 probe, rerun, plus 3 sibling probes |
| F-03 identity cause | **Fixed** (`identity_failed_judge_missing` and `_judgement_failed`; identity plus failure together is refused) | tracked tests (my a1 probe is superseded, `not_run`) |
| F-04 settings | **Fixed.** `resolve_selection` reads both fields; `deadline_default` exists; the factory reads the key through `project_service_secret_loader`. `SecretLoader.load` maps every error to `SecretLoadError` (`secrets.py:91-114`), so no exception carries the key. The CA bundle goes through `resolve_ca_bundle` (containment, forbidden secret root, preflight). The credential registration matches its siblings (`config.py:7904-7912`). The example wording is now accurate. | code read and probe `test_probe_selection_pm_decisions` |
| F-05 DINO position | **Fixed** (the author's M9 is my M-R3, killed and replayed on the final code) | author's evidence; my replay is `not_run` |
| Gemini F-01 | **Fixed** (an empty job id is refused) | tracked test |
| N-1 label | **Fixed.** Whole-word match, so a dependent requirement can only gain subjects, never lose them. Its digest is computed on both sides from the same `_ledger_rows`. Test gap: see N-B. | code read and mutant M-C |
| N-3 | **Fixed.** A release refusal behind `VisualVerifierError.__cause__` propagates. An unexpected DINO exception is recorded on that candidate only. | tracked tests |

## PM decisions pending (a2)

None of the three gives a wrong result (probe `test_probe_selection_pm_decisions`).
1. `automatic` refuses a manual choice: fail-closed, and no override exists anywhere. This is correct until a product decision adds one.
2. `manual`: the deadline instant counts as expired, a late choice is refused and `None` is returned while waiting. Probed at 119.999 s against a 120 s deadline (`None`), a choice at 10 s (`manual`, verdict unchanged, a failing verdict stays failing) and 120 s (`deadline_default`, top-ranked). A pool where every candidate fails gives `deadline_default` with the verdict unchanged. `waited_seconds` values `True`, `-1`, NaN, `None` and `"5"` are refused. This is consistent with decision 237 (b).
3. Reading the key eagerly is report-only: a rotated key gives a non-retryable error code, so the metric is `unavailable` and no verdict changes. It does differ from `RuntimeServiceSecretLoader`, which re-checks at each read. It is a design choice, not a defect. GEN-PIPELINE should build the client per job, so that a missing DINO key records `unavailable` rather than aborting the job. That is a residual for wiring.

## Non-blocking notes

- N-A: `cap_reasons` can be dropped by `dataclasses.replace` (see the sweep). The verdict cannot prove caps. A `GenerationAcceptanceResult` check that every verdict shares one `cap_reasons` would catch a mixed tamper, and GEN-PIPELINE should keep caps as job state.
- N-B: mutant M-C survived: dropping the `(?<!\w)` lookbehind in `_requirement_label` (`:494`). The table has no case where the subject ends a longer word (for example "Oscar" with "car"). The path is latent (an upstream ledger refusal), so add one row.
- N-C: authenticity residual. `IdentityEvidence` and `GenerationVerificationProvenance` are freely constructible, so the constructor re-checks prove consistency, not origin. Record this for GEN-PIPELINE: only `judge_candidate` output may be trusted, never a deserialized or hand-built verdict.

## Coverage

| Dimension | Result |
|---|---|
| Pass invariant (judge path) | Unchanged and correct. Explore properties: 4 passed. |
| Binding: reports (rows, prompt, references, bytes, index, job, ledger) | Fixed. The real producer was probed, and the hunt found no forged pass. |
| Binding: identity | Fixed in `judge_candidate`; open in the verdict constructor (A2-F01) |
| Binding: result construction and order | Fixed (`verdicts_span_jobs`, `_ledgers`, `ranking_order_invalid`, re-derived `best`); mutant M-B killed |
| Counters against the report | Fixed; mutant M-A killed |
| DINO deadline and lifecycle | Fixed (whole-attempt `asyncio.timeout`, earlier of job and client deadline, the error body bounded, no send after expiry). `AsyncClient` is still closed by `async with`. |
| Selection and 237 (b) | Correct (PM decisions 1-3 above) |
| Configuration and pins | YAML comment-only edits in 5 files. The golden pins test passes. The registered credential path is a direct `.secrets` child. No new literal chooses a model, device, timeout or path. The `_DIGEST` regex is protocol-bound. |
| Security and secrets | No key in repr or errors; fixed error codes. `.secrets` was not touched by this review. |
| Failure paths and causes | F-03 and N-3 fixed |
| Tests | 431 delta tests pass. Gaps: A2-F01 (no replace-based identity test), N-B. |
| Docs | Docstrings and YAML comments match the code. Docs are due once, at acceptance. |

## Checks run

| Check | Result |
|---|---|
| Delta tests (worktree `src`, `-n 2`): `test_generation_acceptance`, `test_dino_identity_client`, `test_generation_acceptance_config`, `test_generation_verification`, `test_visual_verifier`, `test_auto_reference_off_golden`, `test_generation_retrieval_config`, `test_loopback_test_security` | 431 passed, 1 skipped (a Windows symlink privilege) |
| Explore Hypothesis, `-k property`, `test_generation_acceptance.py` | 4 passed |
| Reviewer probes (scratch copy): 10 tests | F-01 (a-d) and F-02 refused or bounded as above. A2-F01 reproduced (3 forms). Selection decisions correct. |
| Reviewer Hypothesis hunt (explore, 3 × 3000) | 2 falsified (identity, caps; see the sweep), 1 passed (report and counters) |
| Mutants (scratch copy, focused `-k`) | M-A (counter re-check off): killed. M-B (ledger-span check off): killed. M-C (label lookbehind off): **survived** (N-B). |

**not_run:** ruff and mypy (no concrete suspicion); the full suite (CI is canonical); my a1 F-03 probe and M-R3 replay (superseded by the tracked test and the author's replay of M9); the author's 14 mutants (not replayed, as the handoff says); live DINO, Qwen, judge and GPU; real-transport httpx timing (mock transports with `asyncio.sleep`; the whole-attempt bound does not depend on httpx per-chunk semantics); the real `.secrets` loader on an existing key (not touched by policy).

Probe sources are kept as `.tmp/gsa2-review-claude/probes/` (two small `.py` files). Everything else in the scratch tree was deleted. Nothing was staged or committed, and no process is left running.
