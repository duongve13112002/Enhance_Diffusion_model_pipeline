> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-FIX attempt 2 delta re-review (Claude)

Reviewer `opus-countfix-rerev` (`opus-qa-high`), Claude Opus 5.5, effort high; decision-112 step 4 (delta only). Attempt 2 `d05491f6` against attempt 1 `f368bc10`, branch `r3-count-fix-20261013`. Inputs: `R3_COUNT_FIX_REVIEW_CLAUDE.md` (A-F), `R3_COUNT_FIX_REVIEW_GEMINI.md` (F-01..F-03), the task file's "Attempt 2" section.

**Verdict: RETURN**, on G1 and G2 (both P2, changed lines, reproduced).

## Round-1 findings

| ID | Status | Evidence |
|---|---|---|
| A | Fixed for typing. English words 1..999 are typed and contradicted ("five" read as 7 → unverifiable). Ambiguous texts are refused, not guessed. N087 states the non-English limit. **G2 is a regression in the same class** | probe p1; property test under explore |
| B / F-01 | **Partly fixed.** Lenient forms no longer attest (`attested_match` needs EXACT). The number is now app-read (`application_count`), and the ADD total must equal it. F-01 is fixed in both `count_check_status` and the `RequirementCheck` validator. **The EXACT form is still the reply's, not app-read (G1)** | diff; scratch probe |
| C | Fixed. `_count_reseed` passes `replace(run.context(), escalation=False)`. The runtime `accept` gates on `may_escalate`. The test shows `calls == [1]` over 3 acceptances. The other escalation composers (planner, prompt enhancement, edit composition) are outside the reseed path | grep; mutant M2 killed |
| D | Fixed: WP9/WP10 added to the stale list. Every scope that hashes the edited modules is listed (grep below) | grep |
| E | Fixed: the mixed-plan test was added, and the R2 replay is killed | mutant R2 |
| F | Fixed: requalification step (3) lists the lenient-form, word-numeral, multiplier and non-English cases | doc |
| F-02 / F-03 | Fixed: limit stated; row `("three", EXACT, None, 3)` → unverifiable added | test file |

## New findings

| ID | Sev | Location | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| G1 | P2 | `count_observation.py:208-221` (`attested_match`), `candidate_coordinator.py:1478-1501` (`_count_attested`); N087 F4 bullet | Scratch copy of `test_count_attestation.py` with `counted_result("j", text=T)` and `plan=count_plan(text=T)`; reply `exactly 2`, counted 2, `count_verified`; T ∈ {"fewer than 2 apples", "more than two apples", "not two apples", "höchstens 2 Äpfel"} | Observed: all 4 give `automatic_pass` with `final_count_verifier_attested`. The form is still the reply's choice; only the number is app-read. Expected (brief: "F4 attests only the app-read exact form"; the author's own class statement: "form/number from the reply"): the application itself reads that the text asks for exactly N | False automatic pass whenever the VLM labels a comparator or negated text "exactly". This is the B class with the opposite bound. N087 says "the EXACT form whose N the application read", which overstates it | In `_count_attested`, take N from a public wrapper over `observation_audit._count_phrase(text, entity_names)`. This is the closed decision-278 exact-count grammar: the closed leads (empty, exactly, only, just, the, these, those, its, his, her, their, there is/are, there is/are exactly), affirmative tails, no comparator or other-language text. Probe: it returns `None` for all 4 texts and for "at least 3 mugs", and reads `2 apples`, `two apples`, `exactly three red mugs` and `a hundred and one dalmatians`. Anything it cannot read keeps G17. Add these 4 texts as G17 rows and correct N087 | reproduced (4 passed probe test) |
| G2 | P2 | `count_observation.py:104-117` (`text_numerals`), used by `contradicts_text:137-147` | `observe_count(T, EXACT, 7, 7)` then `count_check_status(SATISFIED, T, ...)`, with T ∈ {"3 mugs on the first shelf", "3 mugs on a couple of plates", "2 cats with three-legged stool", "5 cats, half of them black"} | Observed: attempt 1 (`f368bc10` module) gives **unverifiable** for all 4; attempt 2 gives **satisfied**. When the English reader returns `None` (ordinal, multiplier, hyphen word), `text_numerals` discards the readable digits too, so a misread digit count is no longer contradicted. Expected: adding a reader never removes a contradiction (demotion only) | A misread number ("3" read and counted as 7) stands as satisfied, which is finding A's class widened by the fix. Ordinals and "couple/half/pair" are common in prompts | Separate contradiction from typing. Keep `application_count`/`is_typed` strict, but let `contradicts_text` use the readable digit/Han values even when the English reader fails. Optionally treat a failed English read that found a numeral word as "numeral present" (demote). Add the 4 rows | reproduced (probe p2, both attempts) |
| G3 | P3 | `english_numeral_values` / `contradicts_text` | "three cats, one of them black" or "2 cats, one of them black" read as 3/2 | Every reading is contradicted, so the check is always unverifiable | Pass-rate and latency cost, never a false pass. Documented in N087 | Include the pronoun "one" in the R-073 set to measure it; nonblocking | probe p1 |
| G4 | P3 | `scripts/wp9_gemini_diagnostic.py` | WP9 hashes `verification_contracts.py`, which now imports `COMPARABLE_BOUNDS` from `count_observation.py` | The WP9 scope still omits `count_observation.py` (round-1 D's optional part) | A WP9 manifest does not cover a behaviour-bearing dependency | Add `count_observation.py` to WP9 sources when refreezing | grep |

## Regression checks on changed lines

| Dimension | Result |
|---|---|
| False passes | G1, G2 |
| Defaults, profiles, goldens | Clean: no setting added. `StageContext.escalation` defaults to True, so the normal path is unchanged. No prompt revision change |
| Hash scopes | Clean: no new module. `count_observation.py` now imports `observation_audit.py`, which is already declared in all 4 scopes that hash it. `generation_pipeline*.py` is in no scope. The stale list covers WP9/WP10 (G4 residual) |
| Stale evidence | Clean (D fixed) |
| JSON depth | Clean: no new parse site. `_count_attested` reads already-decoded `plan` fields with type checks |
| Validator change | Clean: dropping the SURPLUS/DEFICIT clause is safe because non-comparable forms always compare UNKNOWN (`compare_count`) |
| Import cycle | Clean: `observation_audit` imports neither `count_observation` nor `verification_contracts` |
| Configuration audit | Clean: impact "none" is justified. The literals `_COUNT_MULTIPLIERS` and `_NUMERAL_TEXT_TOKEN` are classified protocol-bound, and `escalation=False` safety-bound |

## Checks run (scratch `.tmp/rerev/scratch`: `src`, `tests`, `prompts`, `configs`, `contracts`, `pyproject.toml`; `image_correction` origin asserted; `test_slot.py`, `-n 2`)

- Hypothesis `--hypothesis-profile=explore`, the 4 property tests in `test_count_observation.py`: **4 passed**.
- Mutants (focused tests, `-x -n 2`):
  - R2 replay (`matched != count_ids` → `not matched`): **killed**.
  - M1 (`text_numerals` keeps the digits when the English read fails): **killed**.
  - M2 (`may_escalate` ignores `escalation`): **killed**.
- Probes: p1 (30 texts through the reader, typing, status and attestation); p2 (the attempt-1 vs attempt-2 contradiction); the `_count_phrase` check; the G1 probe test (4 passed). All are deleted with `.tmp/rerev/`.
- `not_run`:
  - Ruff/mypy (author ran them; no suspicion);
  - full suite (worktree rule);
  - live VLM/Claude, R-073 and GPU (not authorized);
  - the author's 10 mutants and focused runs (decision 111).

## Attempt 3 delta check

Scope: `git diff d05491f6 HEAD` (HEAD `f3b0e16d`), decision 130, after two review rounds.

**Verdict: RETURN**, on H1 (P2, reproduced, G1 bug class).

- G2, G4 and the WP9 test fix are accepted.
- The I2 side effect and G3 are agreed as P3 residuals.
- H1 is less likely than G1 and stays opt-in behind R-073 qualification. It remains a false automatic pass, the same class as G1 (P2), so it blocks for consistency.

| Point | Answer | Evidence |
|---|---|---|
| 1 G1/I1 | The mechanism is fixed. `attested_match` needs `exact_count_total(text, entities)` == requested == observed, plus typed, EXACT and MATCH. The reply can only refuse. The four G1 texts read `None`, and so do these siblings: "or more", "at most", "or fewer", "and more", "plus", "about", "at least", "more", "extra", "additional", "fewer", "less", "per", "each", "in total" and a trailing "only". **The class is not closed, though: see H1.** "<count> on the table" is sound. The tail attests only when it equals a ledger ENTITY's certified nominal. "3 mugs on the wooden table" with entity "a wooden table" → 3, but "on the table" or "on the floor" → `None`. A non-string ENTITY or COUNT text keeps G17 | probe p1 |
| 2 G2/I2 | Fixed as a class. `read_numerals` reads digit/Han tokens one by one and English spans independently, and an unreadable span only clears `complete`. "3 mugs on the first shelf" read and counted as 7 → unverifiable. "三只猫" 3/3 → satisfied, 3/4 → unverifiable. Texts with no readable numeral ("1,200", "3-4") are not contradicted, the documented limit since attempt 1 | probe p1; mutant N2 |
| 3 G4 | Fixed. `count_observation.py` is in WP9 `IMPLEMENTATION_SOURCES`. The WP9 change is test-only: the `answer_for` double fills the count fields with protocol tokens. Residual P3 (pre-existing, recorded by the author): `add_counts.py` is absent from WP9 | diff |
| 4 PM view | Agree it is not P0-P2: demotion only, never a false pass. **The cost is broader than "at least 3 counted 5", though.** These are also unverifiable now: "at most 3 mugs" counted 2; every relative edit with a numeral ("add two more cats" counted 5, "remove one cat" counted 2), because the RELATIVE exemption was removed; and any text whose numerals differ. The residual record should list all three forms. The fix needs an app-read lenient/relative grammar (under I1 the reply's form cannot lift a demotion), not only F2 | probe p1 |
| 5 G3 | Agree it is a residual: a pass-rate cost, never a false pass | attempt-2 probe |
| 6 Regressions | One P2 (H1). One neutral relaxation (below). Otherwise clean: no setting, default, golden, prompt revision or new module changed; no new parse site; no import cycle; `count_observation.py` is now in WP9 | diff; probes |

| ID | Sev | Location | Input / probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|
| H1 | P2 | `observation_audit.exact_count_total` → `_count_phrase` → `_certified_nominal`. The noun slot is a function-word *denylist* (`_NOMINAL_FUNCTION_WORDS`), so absence, deficit and distributive post-modifiers pass as part of the noun | Scratch copy of `test_count_attestation.py`: `counted_result("j", text=T)`, `plan=count_plan(text=T)`, reply `exactly 2`, counted 2, `count_verified`. T ∈ {"2 apples removed", "2 apples missing", "2 apples gone", "2 apples short", "2 apples apiece"}. `exact_count_total` also reads 3 for "3 mugs deleted", "hidden" and "replaced", and for "the 3 mugs removed" | Observed: all 5 give `automatic_pass` with `final_count_verifier_attested`. Expected per the I1 docstring ("negation ... is never attested"): `None`. With 2 apples visible, an automatic pass is wrong for all of them. This is the G1 class: the text does not ask for exactly N present instances | Either (a) an allowlist: attest only when the counted noun phrase equals a ledger ENTITY's certified nominal (`_same_phrase`, as the location tail already does); or (b) a closed refusal set over noun-phrase words: absence participles (removed, deleted, erased, missing, gone, hidden, absent, replaced), deficit and surplus words (short, extra, fewer, less, more) and distributives (apiece, each). Add G17 rows and an I1 property sibling. Max, min, tops, upwards, total and "are present" are benign (observed == N satisfies them) | reproduced (probe test, 5 passed) |
| R-UNQ | none (neutral) | `contradicts_text` | `UNQUANTIFIED`, requested 3, observed 3, on "3 mugs" or "more than 3 mugs" | Now satisfied; attempt 2 demoted it. No new false-pass class: EXACT 3/3 on "more than 3 mugs" was already satisfied in both attempts, and F4 is grammar-gated | none | probe p1 |

Checks (scratch `.tmp/rerev3/scratch`; `image_correction` origin asserted; `test_slot.py`, `-n 2`):

- Hypothesis `--hypothesis-profile=explore`, property tests in `test_count_observation.py` and `test_count_attestation.py`: **6 passed**.
- Mutants:
  - N1 (`contradicts_text` ignores `requested`): **killed** (2 failed).
  - N2 (an unreadable English span keeps `complete`): **killed** (1 failed).
  - Sources restored, `diff -rq` clean.
- Probes: p1 (grammar leads and tails, readers, I2 statuses); the H1 coordinator probe test.
- `not_run`:
  - the author's 9 mutants and focused runs (decision 111);
  - WP9 tests (test-only change, checked by inspection);
  - Ruff/mypy (author ran them; no suspicion);
  - full suite (worktree rule);
  - live VLM, R-073 and GPU (not authorized).

## Attempt 4 delta check

Scope: `git diff f3b0e16d 1bfcb687`, excluding the a3 section. The changed code is:

- `observation_audit.exact_count_total` (now routed through `trusted_count`);
- `count_observation.attested_total` and `attested_match` (now take `bound_entities`);
- `candidate_coordinator._count_attested` (resolves `depends_on` to ENTITY texts);
- WP9 sources and their test;
- the tests and N087.

**Verdict: ACCEPT.** No P0-P2 finding remains. There is one new P3 (J1).

| Point | Answer | Evidence |
|---|---|---|
| 1 H1 | **Fixed as a class.** The counted noun phrase must equal the whole certified nominal of an ENTITY text bound by `depends_on` id (`trusted_count` → `_same_phrase`; only the head may change number). <br>• **Never attest** with entity "apples": my 5 texts and "each", "extra", "max", "total", "lost", "taken", "eaten", "less", "fewer", "only" after the noun; "missing", "removed", "extra", "fewer", "other", "more", "remaining" and "red" before the noun; and "these 2 apples". <br>• **Still attest:** "2 apples are present", "the 2 apples", "exactly 2 apples" with entity "an apple", "2 apples on the table" with ledger entity "a table". <br>• **Coordinator (G17 cases):** a missing, empty, string, unknown-id or non-ENTITY `depends_on`; a duplicate ENTITY id; a non-string id or text. Each returns False, and a `KeyError` or `TypeError` is caught. <br>• **Property (`test_property_i3_only_the_bound_entity_is_ever_counted`) is sound:** it checks that the positive case attests. Every non-tail suffix, and every other noun outside the entity's word stems, is refused. Its `assume` filters drop only the two affirmative tails and nouns sharing the entity stem. They do not remove the H1 words | probe p1 (42 rows); coordinator tests read; mutants N3, N4 |
| 2 WP9 | Fixed. `add_counts.py` is in `IMPLEMENTATION_SOURCES`, and `test_every_certified_implementation_source_exists` names it. The author's M3 (entry dropped) was killed. WP9 manifests need a refreeze (PM) | diff; grep |
| 3 Regressions | None in the changed lines. <br>• `exact_count_total` has one non-test caller (`attested_total`). `trusted_count` is unchanged. <br>• The location tail is still bound to ledger ENTITY texts (`entities`). <br>• No setting, default, prompt revision, module or parse site was added. <br>• Positive paths (one bound entity, two bound entities with a place) still attest | probe p1; diff |
| 4 Residuals | **Agree: all fail-closed.** "At most N", relative edits with a numeral and two-number texts only demote to `unverifiable`. An unbound COUNT, a non-ENTITY target and a modified noun ("2 red apples" bound to "apples") keep G17. Add one fail-closed sibling to the record: an ENTITY recorded as a phrase rather than a bare nominal ("a red apple on the table") never attests | probe p1 |

| ID | Sev | Location | Input / probe | Observed vs expected | Impact | Fix (nonblocking) | Evidence |
|---|---|---|---|---|---|---|---|
| J1 | P3 | `exact_count_total` → `trusted_count` → `_certified_nominal(target)` (function-word denylist) | `attested_total("2 apples removed", ("apples removed",))` → 2; `attested_total("2 missing apples", ("missing apples",))` → 2. "Extra apples" is refused (it is a quantity word) | The allowlist is only as strong as the ENTITY's recorded text. That text is certified by the same denylist nominal, so an absence word is caught only if the planner keeps it out of the ENTITY itself | A false pass needs the planner to record an absence word as the ENTITY *and* as the COUNT noun, and the VLM to answer exactly N. An ENTITY "missing apples" is already a planner defect, and the same trust root (N5 `trusted_count`) gates placement today. So J1 is not this task's class regression | In a later ledger/N5 task, refuse absence and distributive participles in `_certified_nominal` for ENTITY texts, with a sweep of `trusted_count` callers | reproduced (probe p1) |

Checks (scratch `.tmp/rerev4/scratch`; `image_correction` origin asserted; `test_slot.py`, `-n 2`):

- Hypothesis `--hypothesis-profile=explore`, `-k property` over `test_count_observation.py` and `test_count_attestation.py`: **7 passed**, including the new I3 property.
- Mutants:
  - N3 (`_count_attested` ignores the `depends_on` ids, so every ledger ENTITY is a target): **killed** (3 failed, 222 passed).
  - N4 (`exact_count_total` needs only a non-empty binding, not the bound noun): **killed** (17 failed, 208 passed).
  - Sources restored, `diff -rq` clean.
- Probe: p1 (42 texts and bindings through `attested_total` and `attested_match`).
- `not_run`:
  - the author's 3 mutants and 444-test focused run (decision 111);
  - WP9 tests and `test_evidence_hash_scopes.py` (list entry checked by inspection);
  - Ruff/mypy (author ran them; no suspicion);
  - full suite (worktree rule);
  - live VLM, R-073 and GPU (not authorized).
