> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING attempt 1 review (Claude, `opus-countread-rev`)

Reviewer: `opus-qa-high` (Claude Opus 5.5, effort high). Single pass (decision 112). Commit `04b59ada` against base `65e41963`; R-050, R-073, R-195, R-246, R-218, R-248.

**Verdict: RETURN.** F1 (P1) and F2-F4 (P2) block.

All probes called the worktree `src` directly (import origin asserted, Python 3.12.10, through the limiter). "base" means the 282d rule at `65e41963`. Each pair below is (status, typed) with reply form and number, then the counted value.

## Findings

| ID | Sev | Location | Input / path | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P1 | `src/image_correction/count_claims.py:701` (`_chars_range`) | `read_claim("减少2到4个杯子", ("杯子",))`; also "加两到四个杯子", "再加2~4个杯子", "删除2-4个杯子", "追加で2~4匹の猫", "고양이 추가 2~4마리", "고양이 제거 2-4마리", "แมว เพิ่ม 2-4 ตัว", and "至少2到4个杯子" (lead dropped). Reply at_least 2, counted 3. | RANGE 2..4 is read and the status is `satisfied`. Expected: a relative lead gives MORE/FEWER (always `unverifiable`, invariant 5), or None. For "加两到四个杯子" and "减少2到4个杯子" the base gave `unverifiable`, so this is a new false pass. | A relative edit ("remove 2-4 cups") is accepted as a total; this violates invariant 5 and R-REL. The same class affects zh, ja, ko and th. | Merge `lead_kind` into `_chars_range` the way `_chars_after` does (`_merge`): allow only an EXACT or neutral lead, and return the relative kind or None otherwise. Add a test per char language and per lead. | reproduced |
| F2 | P2 | `count_claims.py:431` (`_entity_ok`) with `count_numerals` scale words | Entity "mil tazas", text "al menos dos mil tazas", reply at_least 2, counted 3; also "тысячи кружек", "Dutzend Eier", "docenas de huevos", "tá trứng". | AT_LEAST 2 is read, the status is `satisfied` and typed is True; the base gave `unverifiable`. Separately, "dos mil tazas" reads as (2,) complete, while English "two thousand" is incomplete. Expected: the entity is refused, or the numeral is incomplete. | A count of 2000 cups passes as at least 2. It needs a ledger ENTITY text that contains a scale or multiplier word, and ledger texts come from a model. | Make scale and multiplier words hard (unreadable) in every reader: mil, mille, millón, тысяча/тысячи/тысяч, nghìn, ngàn, ribu, chục, tá, lusin, дюжина, пара, Dutzend, docena… Have `_entity_ok` also refuse an incomplete reading. | reproduced |
| F3 | P2 | `count_claims.py:419-428` (`_normal` then `_digits`) | Text "at most 1² mugs", entity "mugs", reply at_most 12, counted 5. Also "⑫" and "1٢" (mixed scripts). | The claim reader folds NFKC first, so "1²" reads as 12 and the lift returns `satisfied`. `add_counts.numeral_values("1²")` raises `CountUnreadableError`. Expected: unreadable, so None and the strict rule applies. | The two readers disagree on what a digit is: the claim reader (I1/I2) reads a token the 282d reader refuses. The base gave `satisfied` here too, but through reply trust, not through an application reading. | Read digits in the claim path with the 282d tokenizer on unfolded text, or return None when NFKC changes any numeric character. | reproduced |
| F4 | P2 | `count_observation.py:230` (`is_typed` rule 4) with `count_numerals.py:885` (equal spans kept) | Edit path (`count_entities=()`), F4 `candidate_coordinator.py:1520`: text "six apples", reply exact 6, counted 6. | `read_numerals` gives (6, 6), because French "six" is read too; `typed=False`, so `attested_match` is False. Expected: English "six" stays typed and attested, as at the base. Only "six" fails across all n in 1..999 × 3 entities (brute-force over the test speller). | This is a fail-closed regression of approved English F4 attestation and generation typing (unbound) for the count 6. The explore profile turns two tracked properties red: `test_property_an_english_word_numeral_types_its_value_and_contradicts_any_other` (`number=6`) and `test_property_i3_only_the_bound_entity_is_ever_counted` (line 596). The derandomized `ci` profile never draws 6. | When the English reader reads a token, drop a foreign reading of the same span with the same value (for example "six"); do not treat it as a foreign-only numeral. Add an exhaustive English 1..999 typed and attested test with `count_entities=()`. | reproduced |
| F5 | P3 | `tests/unit/test_count_claims.py`, `test_count_observation.py` | Reviewer mutants R1-R3 (below) | All three survived. | Untested guards: the foreign check in `_entity_ok`, the RANGE at-most agreement (I1), and cross-language ambiguity resolving to None. | Add one targeted test each. | reproduced |
| F6 | P3 | `count_claims.py` (Korean claim path; `numeral_prefix` has no counter check) | "고양이 세 이상" | Read as AT_LEAST 3 without a counter; `count_numerals` reads the determiner only before `KO_COUNTERS`. | The two readers are inconsistent; no false pass was found (the reply must agree). | Require a counter in the claim path. | reproduced |
| F7 | P3 | `count_numerals.py` tables | "두 번째" → 2 complete (ordinal); "ひとつも" (negation) → 1; "hai chục" → 2 complete (means 20); "centuno" and "centotré" unread; the Thai opening "ระหว่าง…ถึง" is never read (dead vocabulary); "elf" and "once" make English text incomplete; "cent", "Uno", "venti", "Otto" and "Lima" add contradicting values | Misreads and gaps. | Demotions only, except where they combine with F2 (scale or multiplier words). | Table fixes (`chục` belongs with F2). | reproduced |
| F8 | P3 | `tasks/R3_COUNT_READING_TASK.md:97` (residual row) | "dos tazas más", reply exact 2, counted 2, entity bound | The residual says these forms "read nothing", yet the strict path returns `satisfied` (same as the base). The same holds with no entities for "add two more mugs" with a relative or exact reply. | The residual misstates the behaviour: the relative amount still passes strictly when the count equals the amount. This is not a regression. | Reword the residual, or mark a trailing relative marker as a relative claim. | reproduced |

## Scope-narrowing check

| Claimed limit | Assessment |
|---|---|
| R-REL: relative forms are always unverifiable | Truthful: the wire carries no source count, and the brief forbids wire changes. It is not honoured for char ranges (F1) or for trailing markers (F8). |
| Edit path strict (no `depends_on`) | Truthful; recorded as a residual for the PM. F4 shows the strict path also lost English "six". |
| F4 attestation English-only | Truthful for this task (R3-COUNT-REMOVE owns F4), but F4 above narrows the existing English set. That is a regression, not a scope limit. |
| Native Japanese 1-9 | Truthful (the native series ends at とお = 10). Sino-Japanese numerals are covered by the Han reader. |

## Coverage

| Dimension | Result |
|---|---|
| False passes: lenient lift, relative, ranges | F1 (P1). The lift is bound by I3 (an unbound entity stays strict); a contradicting reply demotes; an exact reply to a lenient text stays strict; low > high is refused; "more than", "más de", "超过" and "초과" read no claim (clean). |
| Homographs and mixed language | "dos" in pt, "at least drei mugs" and "mindestens three mugs" are clean; F4 ("six"); F7 costs. |
| Two numbers and negation | "two or three" demotes; negation in en/zh/ko/ja demotes (clean). "ひとつも" is P3. |
| Unicode | Zero-width characters fail closed; fullwidth digits, Thai digits and NFD Vietnamese read correctly; F3. |
| Reader correctness per language | A known-answer table of 52 forms across vi, fr, de, ru, th, es, pt, id, ko, ja and it is correct except it "centuno" and "centotré" (unread, fail-closed). Scale and multiplier gap: F2 and F7. |
| Invariants I1-I3 | I1: the reply never raises the status (clean); F3 is an I1/I2 reader mismatch. I3: clean, except F2 (the entity filter). |
| Hypothesis `explore` | `test_count_numerals` + `test_count_claims`: 280 passed. `test_count_observation` (7 properties): 2 failed, both F4. |
| Mutants | Reviewer R1 (`_entity_ok` without the foreign-value check), R2 (`claim_agrees` RANGE at-most uses `>=`), R3 (`read_claim` returns the first of several claims): **all survived** against `test_count_claims`, `test_count_observation` and `test_count_numerals` (434 tests each) → F5. Implementer M8 is equivalent: for every kind, `claim_agrees` fixes `requested` to the claim bound, so `admits(observed)` implies MATCH. |
| Configuration audit | Clean: the vocabulary is protocol-bound, the `count_entities` caps are protocol-bound, and the lift is safety-bound (I3). No deployment value was added. |
| Hash scopes, stale evidence, golden and depth tests | The scope lists include the two new modules; the stale list (count verdicts, request digests) is complete. Not rerun (decision 111). |
| Docs and residuals | N087 and the notes index were updated. The residual row is misstated (F8). |
| Security and secrets | Clean: no I/O, network or secret access in the changed modules. |
| Lifecycle | n/a: pure functions; no processes. |

## Commands (limiter, `-n` ≤ 2, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` under `.tmp/rev`)

- `pytest tests/unit/test_count_numerals.py tests/unit/test_count_claims.py --hypothesis-profile=explore -n 2`: 280 passed.
- `pytest tests/unit/test_count_observation.py --hypothesis-profile=explore -n 2 -k "property…"`: 2 failed, 5 passed.
- Mutants: scratch copies under `.tmp/rev/mut_R{1,2,3}` (`src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`), focused on the 3 count test files, `-x -n 2`.
- Probes: `.tmp/rev/probe1-5.py` (deleted).

## not_run

- The implementer's 972-test focused run, the 449-test sweep and mutants M1-M11 (decision 111: same bytes).
- Live VLM, GPU, network, full suite and CI (barred by the brief).
- Explore runs of the other suites (out of scope).
