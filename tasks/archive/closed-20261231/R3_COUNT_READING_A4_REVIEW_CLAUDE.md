> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING attempt 4 review (Claude)

Reviewer `opus-countread-a4-rev` (opus-qa-high, Claude Opus 5.5, effort high). Scope: `git diff 180c7e91 HEAD` (HEAD 047ab6a3), single pass (decision 112), high risk (false passes, binding). R-IDs: R3 count reading, decisions 298d, 302b, 302c, 299d.

**Verdict: RETURN** on one P2 (F-A4-1). Every other dimension is clean or has only P3 findings.

## Findings

### F-A4-1 (P2, blocking): T2 automatic pass trusts the verifier's SOURCE count M without matching the application-held SAM M

- **Bug class:** identity/binding of the source quantity. The `M − k` check uses an M that the application already holds independently, yet F4 takes the M from the same VLM reply that it is checking.
- **Location:** `src/image_correction/candidate_coordinator.py:1566-1578`. The T2 gate is `change == -k and check.count.source is not None and check.count.source > k`, and `source` is the verifier's `source_counted`.
- **Independent M already stored:**
  - Where it lives: `support_request.evidence.plural_candidates[region_id].candidate_ids` (`reviewed_authorizations.py:263`, written at `correction_review_operator.py:1658-1675`).
  - How it is checked at selection time: the selection VLM's `visible_count` must equal `len(task.candidate_ids)` (`count_removal.py:548`).
  - Gap: `_count_attested` never reads `evidence`.
- **Probe (reproduced, unit level):**
  - Call: `observe_count("Remove one of the cups", CountBound.RELATIVE, 1, 3, ("cups",), 4)`.
  - Result: `typed=True`, `MATCH`, `source=4`, `change=-1`. `count_check_status` returns satisfied, and the F4 gate expression (`-1 == -1 and 4 > 1`) is True.
- **Full path (reasoned):**
  1. SOURCE has 5 cups. SAM finds 5 candidates and the selection reply's `visible_count` is 5, so the stored M is 5. The request is k = 1.
  2. The editor erases two cups, so CANDIDATE shows 3.
  3. The verifier undercounts SOURCE by one (4) and counts CANDIDATE correctly (3). That is a change of −1 = −k.
  4. F4 lifts G17 and the job passes automatically with 3 cups where 4 are required.
- **Observed vs expected:**
  - Observed: automatic pass.
  - Expected: G17 stays (review or unverifiable), because the verifier's M (4) disagrees with the stored SAM M (5).
- **Impact:** a false pass on the exact case 302c names ("Remove one of the cups"). One VLM undercount combined with one over-removal is plausible on the 8 GB Qwen3.5-2B default.
- **Decision (k):** the missing cross-check is **not acceptable**. It is P2, because the independent M exists and costs nothing to compare.
- **Minimal fix:**
  - Carry `region_id` in `CountBinding`.
  - In F4, for each T2 removal, require `check.count.source == len(raw["support_request"]["evidence"]["plural_candidates"][region_id]["candidate_ids"])`, and refuse (keep G17) if that evidence is absent or malformed.
  - Add tracked tests: (a) verifier M ≠ SAM M keeps G17; (b) missing evidence keeps G17; (c) equal M still lifts.
- **Sibling forms probed:**
  - Relative COUNT ADD (no SAM M exists): F4 does not lift it as T2, and the relative check alone stays bounded by typed + MATCH. Without an independent M this remains a residual for a PM decision, not blocking.
  - k ≥ M: a negative total gives `expected_total` None, so UNKNOWN and unverifiable, and T2 also requires M > k. Clean.
  - Untyped M: unverifiable. Clean.

### P3 (nonblocking)

- **P3-a:**
  - `count_removal.py:183` `_removal_phrase` no longer has a production caller. Its only user is `tests/unit/test_count_removal.py:360`.
  - Fix: delete it and its test, or mark it test-only.
- **P3-b:**
  - A relative COUNT removal accepts M == k (expected total 0), while T2 requires M > k. The two rules are inconsistent.
  - Total 0 is a legitimate "remove all" reading, so this is arguably intended. Document which one is intended.
- **P3-c:**
  - Ungrammatical forms are read: de `ein Tassen mehr` reads as +1 and es `un vasos menos` reads as −1.
  - This is harmless, because the number is unambiguous and the noun is still bound.
- **P3-d (naming, pre-existing):**
  - The legacy prompt revision literal `"V06"` (`visual_verifier.py:81`, `verification_contracts.py:461` and others) sits beside the new `OBSERVATION_VERIFY_V06`/`V07` in the same provenance Literal.
  - The two values are distinct strings, so this does not cause a functional collision. It does make the names ambiguous to read.
- **Residual (not a finding):** the Vietnamese `bỏ` ("put" vs "remove") homograph still needs native-speaker review (299d).

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Binding only from ledger `depends_on` / T2 SAM target | Clean | `count_removal._bindings` (shared by `count_bindings` and `stored_count_bindings`), `visual_composition._count_fields` (plan text must equal row text), `vlm_diagnostic.verification_stage`; F4 returns False for an unbound T2 edit (mutant X3 killed) |
| 73 COUNT-REMOVE tests restored, no weakened assertion | Clean | `tests/unit/test_count_removal*.py` unchanged in the diff; the `test_vlm_diagnostic.py` change is a split (unbound → review, bound → accept), not a weakening; `test_count_removal.py` passed 88 under explore |
| Sweep of `observe_count` callers | Clean | All callers pass `bound`/`source`; the other request rebuilders copy all fields (`claude_visual_transport.py:312`, `visual_composition.py:516`) |
| F-A3-REV-01 (I-1) fix | Clean | `_validate_observation_output` now passes `count_entities` and `count_sources` |
| M ± k: untyped M, k ≥ M, negative total, other entity, stale/reused reading, forged change | Clean | `_typed_relative`, `expected_total`, `attested_change` (line 476 re-reads the change), same row and bound noun; multipass refused; candidate and source sha bound (`visual_verifier.py:1161/1187`) |
| M ± k: misread M | **F-A4-1 (P2)** | See above |
| (j) Shared call: budget and hashing | Acceptable | Still one call; `prompt_sha256` covers system_text + user_text, including `SOURCE_COUNT_SYSTEM_TEXT`; the prompt byte budget includes it; V06/V07 are selected only when a source row is asked; unset `source`/`change` stay off the wire (`exclude_if`) |
| Multilingual change grammar (13 languages) | Clean (P3-c, residual `bỏ`) | About 170 probe inputs across en, vi, id, ru, de, es, pt, it, fr, zh, ja, ko, th. Negation, reduce-to forms, ranges, two numbers, zero, signs, zero-width characters, soft hyphens, superscripts, circled digits, keycaps, "dozen" and modifiers all return None. Arabic-Indic and Thai decimal digits read, consistent with a3 |
| Hypothesis `--hypothesis-profile=explore` | Pass | 5 count suites: 789 passed in 134.8 s; `test_count_removal.py`: 88 passed |
| V06/V07 prompt contracts and docs | Clean | `prompts/README.md` V06/V07 row; `docs/verification.md` covers binding, SOURCE count, numerals, Relative/T2; N087 and `implementation-notes.md` updated |
| Own mutants on the M ± k gate (3) | 3/3 killed | X1 `_typed_relative` without `requested == abs(change)` → `test_a_relative_reading_short_of_the_typed_target_is_unverifiable[reply k differs-changes2]`; X2 `attested_change` without `observation.change != change` → `test_a_forged_record_cannot_lift_a_relative_check`; X3 F4 unbound edit `continue` → `test_a_t2_counted_removal_never_passes_automatically[True]` |
| Security, secrets, lifecycle | Clean | No new I/O, credentials or processes in the diff; no `.secrets/` access |
| Configuration audit | Clean | New literals are protocol-bound (revision ids, grammar tables) or safety-bound (`COUNT_VALUE_MAX`) |

## not_run

- **Ruff/mypy:** not rerun, because the author ran them and I had no concrete suspicion (decision 111).
- **Full suite:** not run, because worktrees never run it; Ubuntu CI is canonical.
- **Golden, depth, stale-list and hash-scope tests:** not rerun separately. The implementer ran them and the diff gave no suspicion (decision 111).
- **Live VLM, GPU and paid calls:** not run; they are forbidden by the brief.
- **Native-speaker review of the 13-language grammar:** not run; it needs human reviewers.

Probes and mutants ran on a scratch copy under `.tmp/rev/`, which was deleted afterwards.
