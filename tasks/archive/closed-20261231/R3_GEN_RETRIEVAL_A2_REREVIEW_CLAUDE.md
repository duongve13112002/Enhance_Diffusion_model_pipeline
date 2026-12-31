> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RETRIEVAL a2: delta re-review (Claude, opus-qa-high, round 2 of 2)

- **Scope:** `git diff 66c99bd..9961907`, covering my findings F1-F6 and Gemini F-01, plus a regression check on the changed lines. The worktree equals `9961907`. Probes and mutants ran on a copied allowlist tree under `.tmp/gr-rereview-opus/`, which has since been deleted.
- **Verdict: PASS.** F1-F4 are fixed as classes, and the P3 items (F5, F6, Gemini F-01) are handled. The changed lines show no regression.

## Findings

No P0-P2 findings.

These notes do not block:

| ID | Sev | file:line | Note |
| --- | --- | --- | --- |
| N1 | P3 (quality, fail-closed) | `generation_retrieval.py:416-431` | The all-kinds negative scope over-excludes optional caller keywords. For example, `negative:red` blocks a caller keyword `red scarf`. In a natural-language prompt, every requirement in a tainted segment also blocks (e.g. "kitchen" in "a kitchen with no microwave"). Separate TAGS segments do not over-block: `entity:red hat, negative:dog` still admits `red scarf`. This is allowed by design. |
| N2 | residual for GEN-PIPELINE / GEN-CORRECT | `generation_references.py:280-318` | A *consistent* rewrite of a stored bundle is accepted. My probe rebound the cat image to the hat keyword in both the reference and its allocation, then recomputed the digest. The sha256 is unkeyed, so only re-verification against the service bundle can catch this (`service_bundle_sha256` and `GenerationRetrievalOutcome.service_bundle_bytes`). The consumer that loads a stored bundle should re-verify it. Inconsistent tampers are all refused (F3). |
| N3 | P3 (unchanged a1 line, fail-closed) | `generation_retrieval.py:318-319` | A hand-built `EnhancedKeywordPlan("caller_enhanced", 1)` with no ledger makes `build_generation_bundle` raise `ValidationError` at retrieval: a crash, not a pass. `plan_caller_enhanced_keywords` never builds this shape. Optional fix: a `__post_init__` invariant on `EnhancedKeywordPlan`. |

## Coverage

| Item | Result |
| --- | --- |
| F1 negation over every kind | Fixed. These cases are all blocked: bare `negative:dog` against caller `DOG`, `dog` and `dogs`; `negative:dogs` against `dog`; `negative:red hat` against `hat`; `negative:police officer` against `officer`; `negative:no dog` (double negation); several negatives; attribute plus negative against `red dog`. The untainted caller keyword `bird` is still admitted. Over-blocking is N1. Synonyms (Gemini F-02) remain a recorded residual. |
| F2 principal in the credential role | Fixed. Same-file sharing is refused in each case I probed: separate loopback listener, remote listener, two different listeners, remote against loopback, a combined profile reusing the correction principal's file, and a remote generation client reusing its own profile's correction-principal file. A legitimate combined profile is still accepted. Same *value* in different files is refused at service start: `test_composition_refuses_a_generation_key_equal_to_another_principal` passed for both cases (equal to correction, equal to curator). No profile digest changed (off-golden pins pass unmodified). |
| F3 cross-field rules | Fixed. I tampered a stored bundle, recomputed its digest and validated it as a stored bundle. All eight inconsistent tampers were refused with the intended messages: reference requirement swap, allocation requirement swap, failure without a cap, failure with references, reference without a sent allocation, sent allocation without a reference, reference to an unmatched keyword, and a keyword named twice. Control: the untampered body re-stamped validates with the same sha256. Consistent rewrite: N2. |
| F4 untrusted original ledger and sibling | Fixed. An untrusted original ledger gives no keyword and cap `ledger_untrusted`; retrieval makes no client call and freezes a text-only, capped bundle. That holds even when an enhanced plan is supplied (lineage `none`, calls 1, truthful). A hand-built plan with an untrusted caller ledger gives `caller_enhanced_untrusted` and admits no extra. |
| Hash scopes (F5) | The list is complete: ten stale digests. I recomputed all 18 digest definitions from base `432b11b` and a2. My a2 values match the handoff's prefixes for the nine file-list and placement scopes. For wp8 I hashed the closure differently, so only its STALE status is comparable, and that matches. The six claimed unchanged (editor-smoke, editor-concurrency service, flux2-smoke, flux2-concurrency service, qwen21 base, qwen21 service) all match base. The capacity-one qualification shares the capacity-one tuple. |
| F6 and Gemini F-01 | The docstrings and test rename are done. N067 is left for the PM at acceptance. The F-01 helper split changes no behaviour, and the delta tests pass. |
| Regression in the changed lines | None. Delta suite: 543 passed, 1 skipped (symlinks unavailable on this machine). |

**Mutants** (copied tree, focused tests, slot limiter, `-n 2`; all three restored and byte-compared):

| Mutant | Target in `generation_references.py` | Result |
| --- | --- | --- |
| MX1 | `sent != carried` rule removed | killed |
| MX2 | keyword-named-twice rule removed | killed |
| MX3 | matched-resolution rule removed | killed |

**Commands:**
- Environment: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the copied `src` (import origin checked), `ANTHROPIC_*` unset, TEMP/TMP and `--basetemp` under the scratch dir, all through `test_slot.py`.
- Delta suite: the nine delta files with `-n 2`, giving `543 passed, 1 skipped`.
- Probes: 34 probes, all passing.

## not_run

- ruff and mypy: not run, per the brief (the PM ran them).
- Full suite and heavy auto-reference suites: not run; CI owns them.
- Implementer mutants MA1-MA9: not replayed; sampled by reading.
- Hypothesis `explore` profile: not run.
- Live, GPU, cloud and network work: not run; none is in scope.
