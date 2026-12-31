> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-ADD + ADD-REVIEW-PAGE attempt 1, first review (Opus, `opus-review-autoadd`)

Base `08bd7b62`, head `22a1357e`. Requirements R-163, R-189, R-190, R-193, R-194, R-195. Read-only, single-pass review (decision 112). Scratch `.tmp/autoadd-rev/` (deleted).

**Verdict: RETURN** (two P2 findings: F1, F2). Everything else is P3 or clean.

## Findings

### F1 (P2, blocking): the unquantified-plural guard reads the model-named target, so "apples" adds one apple

- **Location:**
  - `src/image_correction/automatic_placement.py:370-378`: `_is_unquantified_plural` decides from `group.target`.
  - `src/image_correction/observation_audit.py:2727`: `group.target` comes from `proposals[index].target`, the VLM's EditProposal parsed at `observation_audit.py:463`, not from the ledger.
- **Bug class:** a fail-open denylist keyed on untrusted input.
  - The plural test only runs when the model's target *looks* plural. Anything else returns `False` before the trusted ledger text is read.
  - C2 `_bind_group` tolerates number at the head noun, so the binding still succeeds with `required_total=1`.
- **Probe (reproduced):** scratch pytest `tests/probe/test_probe_f1.py`, calling `_bind_group(make_ledger(text,[("entity",text)],max_excerpt_units=16),(0,),target,vetoes=LIMITS.semantic_vetoes)` and `_is_unquantified_plural` on the same inputs.

  | ledger text | target | `bind` | `unquantified_plural` |
  |---|---|---|---|
  | `apples` | `apple` | 1 | False |
  | `the cats` | `cat` | 1 | False |
  | `candles` | `candle` | 1 | False |
  | `glasses` | `glass` | 1 | False |
  | `buses` | `bus` | 1 | False |
  | `dice` | `dice` | 1 | False |
  | `cacti` | `cacti` | 1 | False |
  | `sheep` | `sheep` | 1 | False |
  | `fish` | `fish` | 1 | False |
  | `deer` | `deer` | 1 | False |
  | `apples` | `apples` | — | True (refused, correct) |
  | `apple` | `apples` | — | True (false refusal, fail-closed) |

- **Observed vs expected:**
  - Observed: "add apples" with a VLM target of "apple" passes the guard. One box is derived (`expected_count = 1 - visible`), and the job runs to `completed_unverified` with one added apple.
  - Expected (task decision 3, R-195): an unquantified plural ends terminal with `automatic_add_count_unquantified`, and a count is never guessed.
- **Impact:** an automatic job edits the image with a guessed count. That is the exact invariant decision 3 set.
  - Zero and irregular plurals that are not in the lexicon (dice, cacti, sheep, fish, deer) are the same class, as is any "the X" lead.
  - The result is still `completed_unverified`, never `passed`. It is a wrong edit, not a false pass.
- **Siblings probed:**
  - Singular target with a plural ledger: open.
  - Zero plurals: open.
  - "the" lead: open.
  - Plural target with a singular ledger (`apple`/`apples`): fails closed.
  - Quantified (`3 apples`, `two mugs`): correct.
  - Non-closed-alphabet text (`hai quả táo`): `COUNT_UNESTABLISHED`, terminal.
  - Phrase-bearing text (`cats on the sofa`, `some cats`): `COUNT_UNESTABLISHED`, terminal.
- **Minimal fix:** make the guard an allowlist over the trusted ledger text and never read `group.target`.
  - A group may total 1 only if a requirement has a `trusted_count`, or the ledger text of every group requirement starts with a singular lead (`a`/`an`/`one`/`this`/`that`).
  - Anything else, including a bare noun, `the X`, a zero plural or a word outside the lexicon, ends `automatic_add_count_unquantified`.
  - Add a parametrized test over (ledger text × target form) with the rows above, plus a Hypothesis property: for any target string, a ledger without a lead or count is refused.
- **Evidence:** `reproduced` at the unit level; `reasoned` for reachability (the target is model output at `observation_audit.py:463`).

### F2 (P2, blocking): R-195's own example "add a second mug" ends terminal (A7 narrows a user requirement)

- **Location:**
  - `src/image_correction/observation_audit.py:2409-2575`: `_bind_group`/`trusted_count` have no ordinal grammar.
  - `src/image_correction/automatic_placement.py:120`: maps `COUNT_UNESTABLISHED` to `automatic_add_count_unquantified`.
  - `tasks/R3_AUTO_ADD_TASK.md:140` (A7).
- **Bug class:** scope narrowing of a mandatory requirement. Siblings: "another mug" and "2nd mug" (both terminal), and multilingual ordinals.
- **Probe (reproduced):** the same harness gives `a second mug` → `placement_count_unestablished` and `another mug` → `placement_count_unestablished`. The tracked test `test_ordinal_request_is_terminal_not_guessed` (`tests/unit/test_automatic_add_selection.py:237-256`) asserts the terminal outcome and accepts either of two reasons.
- **Observed vs expected:**
  - Observed: "add a second mug" with one mug visible ends FAILED/terminal.
  - Expected: R-195 (`tasks/REQUIREMENTS.md:228`) says automatic ADD "supports counted, plural and ordinal requests ("add 3 apples", "add a second mug")". The VLM proposes the requested number and the job ends `completed_unverified`.
- **Impact:**
  - One of the two verbatim acceptance examples of R-195 is unmet.
  - CLAUDE.md §10 forbids dropping mandatory requirements to finish.
  - A7 discloses the gap, but only the user can narrow R-195, not the PM or the implementer.
- **Minimal fix:** add a closed, fail-closed ordinal form to the trusted-count path.
  - The form is `(a|the|another)? (second..twelfth|2nd..12th) <certified nominal>`. It gives `required_total = n` and requires `visible_count == n-1`; any other visible count is `automatic_add_count_mismatch`.
  - Track tests:
    - one visible: adds 1;
    - zero or two visible: terminal;
    - ordinal above the cap: `count_above_cap`;
    - "first": terminal.
  - Bare "another X" may stay terminal, but give it a documented reason.
  - Alternative: the PM gets explicit user approval to move ordinals to a follow-up task. F2 then becomes a recorded residual.
- **Evidence:** `reproduced` for the terminal outcome; requirement text quoted.

### P3 (nonblocking)

| ID | Location | Issue | Fix |
|---|---|---|---|
| P3-1 | `automatic_placement.py:120` | Every `COUNT_UNESTABLISHED` (ordinal, Vietnamese text such as `hai quả táo`, phrase text) is reported as `automatic_add_count_unquantified`, which mislabels why it was refused. | Use a separate `automatic_add_count_unestablished` reason. |
| P3-2 | `test_automatic_add_selection.py:256` | The ordinal test accepts two reasons, so it cannot detect a reason change. | Assert one reason. |
| P3-3 | `reviewed_authorizations.py:758` | Mutant MA (drop `candidate_review_mode != "automatic"`) **survived** the focused tests. This is defensive: only the automatic-mode acceptor writes the artifact, so it is not reachable. | Add a registry test with a non-automatic job that holds a valid record. |
| P3-4 | `correction_review_operator.py:2543` | Mutant MC (drop the receipt `source_sha256` binding) **survived**. This is the same class as the implementer's M6, where only the plan-sha instance was covered. The `request_id` and `original_prompt_sha256` rows are presumably the same. Not reachable without store tampering. | Add one parametrized test that tampers each receipt field. |
| P3-5 | `automatic_placement.py:647`, `reviewed_authorizations.py` `_verified_automatic` | The record's `capability_id` is self-referential: it is never compared with `route_capability_ids[service_id]` at resolution. This fails closed downstream (`reviewed_authorizations.py:1405`, `correction_production.py:194-195`). | Compare the record's `capability_id` with the configured capability in `_verified_automatic`. |
| P3-6 | `configs/README.md:62`; `tests/unit/test_reviewed_placement_properties.py:161` | The README still documents `max_added_instances` as `2`, and the test name says "default two". The profiles now hold 3 (A3). | Update both at acceptance. |

## Scope checks (clean unless noted)

| Dimension | Result | Evidence |
|---|---|---|
| 1. Authorization | Clean | Own schema, media type and actor `automatic-mode`, so the record does not decode as an attestation (tracked test). The mint is refused for a person on a job holding `AUTOMATIC_PLACEMENT`, and the reviewed fork G36 refusal is kept. Re-derivation binds job, actor, request digest, stopped-plan sha (receipt and C2 regeneration equality), live limits, deadline and state set (same as F4), route 0 and seed. A foreign job finds no artifacts. Capability: P3-5. |
| 2. Outcome (R-190) | Clean | No ADD path ends `passed`. G17 gives `completed_unverified`, and refusals use `settle_automatic_exit`. An unexpected acceptor exception goes through `owned()` and `record_background_failure` (`correction_runtime.py:1730-1760`), which ends G05 terminal for automatic jobs, never waiting. A non-bundle return raises. |
| 3. Geometry and counts | Clean except F1, F2 | Area is normalized; aspect, pairwise and protected checks use outward-rounded pixels. Protected masks are binary rectangles rasterized by the same `normalized_box_to_pixels` (`masking.py:322-328`), so there is no anti-alias gap. An edge touch is allowed, and odd-size rounding fails closed. The cap is checked after count equality, with a bool count refused. The `explore` profile (2000 examples) passed 3 properties. EXIF: uses the bound `request.source_size` (pre-existing contract, reasoned). |
| 4. Scope gaps | F1, F2; English-only lexicon | Vietnamese and other non-closed-alphabet text fail `_closed_alphabet` and end terminal. This fail-closed residual is acceptable once F1 makes the guard an allowlist (the reason label is P3-1). |
| 5. HTML page | Clean | Every field is escaped, box styles use integers, and the CSP is `default-src 'none'; img-src data:`. There is no script, form or external asset. Images use a media-type allowlist, a size cap and a sha256 equal to the store record (mutant MB killed). It binds job, request and source hashes, writes only for `completed_unverified`, uses a contained `runs/` path with an atomic replace, logs only the exception class, and shows the banner. |
| 6. Configuration | Clean except P3-6 | `AutomaticAddSettings` requires every key explicitly and is valid only in automatic mode. It is cross-checked against `placement_planning` (cap and area) and present in all four profiles, with override tests. Cap 2→3: all four committed profiles are `mode: automatic`, where human F4 is refused (G36), so it changes human ADD admission only in user non-automatic profiles. F4 already qualified cap 3 (C05). |
| 7. Evidence | Clean | The stale list matches `test_evidence_hash_scopes.py:219-223` (five top scopes, all containing both new modules). The BASE/SERVICE qwen and service-concurrency lists are not affected by these files (scope tests pass). No golden pin changed. |
| Lifecycle | Clean | New code starts no process. The observer swallows and logs only the class. |
| Secrets | Clean | No secret access in the diff. `.secrets/` was not touched. |

## Commands (all through `tools/agent-workflow/test_slot.py`, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, import origin asserted, basetemp/TEMP/TMP under `.tmp/autoadd-rev/`)

- Focused suite on the worktree bytes: the 7 `test_automatic_add_*.py` files plus `test_evidence_hash_scopes.py`, `-n 2`, gave **229 passed in 115.91s**.
- `--hypothesis-profile=explore -k property` on `test_automatic_add_selection.py` and `test_automatic_add_review_page.py` gave **3 passed**.
- F1/F2 probe in the scratch copy: **33 probe rows** (table above).
- Mutants (scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` plus `pyproject.toml`; 6 focused files, `-n 2`, `-x`):
  - The control gave 103 passed.
  - **MA** survived (P3-3).
  - **MB** (`_embed` hash check) was killed by `test_page_refuses_an_image_whose_digest_differs_from_the_bound_hash`.
  - **MC** survived (P3-4).
  - The first mutant pass was invalid because the basetemp sat outside the copy's project root. It was rerun with a contained basetemp, and only the rerun counts.

## not_run

- Full regression, Ruff and mypy: not_run. Per decision 111, the author ran them on the same bytes; CI is canonical.
- Live VLM, GPU and editor runs: not_run (no model calls allowed).
- Windows/Ubuntu CI: not_run (needs PM and user go-ahead).
- End-to-end F1 through a real VLM reply: not_run. Reachability is reasoned from `observation_audit.py:463`/`2727`.

## Handoff

- **Current status:** review done; RETURN for F1 and F2.
- **What was already done:** a full single-pass review of all 7 dimensions, the focused suite, the explore properties, 3 mutants and the F1/F2 probes.
- **What the next agent must do:**
  1. Fix F1 as an allowlist on the ledger text and fix the class, not only the instance.
  2. Implement F2's ordinal grammar, or obtain the user's approval to split it.
  3. Optionally fix P3-1 to P3-6.
  4. The re-review covers only that delta.
- **What must not be repeated:** the authorization, page, configuration and evidence checks; the explore run on unchanged properties; mutants MA, MB and MC (unless the target lines change).
