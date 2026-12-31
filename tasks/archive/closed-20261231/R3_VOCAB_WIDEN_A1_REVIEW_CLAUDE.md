> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VOCAB-WIDEN a1: first-pass review (Claude)

- **Reviewer:** fresh Claude Code CLI session, Opus 5.5 (`claude-opus-5-5`), effort high. QA role, single-pass review (decision 112).
- **Diff:** `git diff 7be1b36 fe1c035`. The worktree HEAD is `fe1c035`, with no diff in `src`, `tests` or `configs`.
- **Verdict: FAIL.** Two P2 findings are reproduced.
  - **F1:** a caller keyword that drops an accent ("pinata") returns an object the original prompt negates ("piñata"). This reopens the a2 F1 class; base `7be1b36` blocks it.
  - **F2:** the new subject gate admits index and deixis forms that the replaced `subject_is_safe` refused ("the other one", "fig ii"). They reach the roster as `Image 1 shows the other one.`
  - The other findings are P3 or residuals.

## Findings

| ID | Sev | File:line | Bug class | Sibling sweep | Probe | Observed vs expected | Minimal fix | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F1 | P2 | `generation_retrieval.py:450-493` (`_fold`, `_words`, `_word_overlaps`), used at :384 | Identity and binding / Unicode: the caller-overlap check folds only NFKC and case, not diacritics. a1 widened the vocabulary, so accent variants now pass the gate (a2 F1 sibling, ATK-CLR-01). | **Leak:** `dög`, `dôg`, `dóg`, `DÖG` against `negative:dog`; `pinata`/`jalapeno`/`cafe` against `piñata`/`jalapeño`/`café`; prose "A birthday party with no piñata." against caller "colorful pinata". **Leak (adversarial, P3):** `d-o-g`. **Caught:** `dogs`, `chiến dog`, Cyrillic and fullwidth (refused by the gate). **Residual:** synonyms (`puppy`). | `_keyword_set("entity:party table, negative:piñata", enhanced_tags="entity:colorful pinata, entity:balloons")`; the same for `jalapeño`/`café`; the prose ledger via `_prose`. The base tree gives `dög` → only `bench`. | **Observed:** caller queries `['colorful pinata', 'balloons']`, `['jalapeno slices', 'basil']`, `['cafe terrace', 'lamp']`. The prose case also requests `colorful pinata`, and its references would condition the generator. **Expected:** each is excluded as `negated_in_original`. | Fold both sides through the gate's skeleton (NFKD, drop marks, đ→d, confusables) before the word and text overlap. Add accent and mark variants of the denied noun and of the caller form to `test_a_denied_tags_object_never_returns_through_the_caller_property`. | reproduced |
| F2 | P2 | `generation_keyword_gate.py:134-157, 416-438`; used at `generation_references.py:506` and `generation_keywords.py:169` | Identity and binding (reference safety): the gate's image-noun, deixis and index lists are a subset of `auto_reference_safety`. They drop number words, ordinals, Roman numerals, `fig/figure/exhibit/example`, `other/another/last/next/first/top/bottom/following/earlier/later`, the weak-noun-near-deixis window, CJK `第 左 右 上 下 前 后`, and Vietnamese `trái phải khác cuối trước sau` plus number words. The docstring says these lists "follow auto_reference_safety". | **Admitted (keyword and subject):** `figure two`, `fig ii`, `exhibit b`, `example one`, `the second one`, `the other one`, `last one`, `first dog`, `top dog`, `dog number two`, `chó thứ hai`, `hai chó`, `chó khác`, `左边的狗`, `上面的狗`. **Refused:** `image`, `pic`, `photographer`, `that`, `it`, `left`, digits, `第二`. The inconsistency: `dog 2` is refused (non-zero numeral, "could name an image") but `dog two` is admitted. | `generation_subject_refusal(...)` and `_keyword_set("entity:the other one")`. The old `subject_is_safe` returns False for all five sampled forms; the new gate returns None. | **Observed:** `('the other one', 'request', subject 'the other one')`, so the roster line is `Image 1 shows the other one.` (and `... the second one.`, `... the fig ii.`). **Expected:** `query_unsupported` / `dropped_subject_unresolved`, per invariant 3 ("image index or deixis token") and allocation rule 3 ("exactly one safe noun"). | Add the missing denial classes as safety-bound lists in the gate, without importing the closed admission vocabulary. `auto_reference_safety.py` must stay byte-identical. Record the new over-blocks (`Henry VIII`, `Formula One`, `top hat`) in the over-block table. | reproduced |
| F3 | P3 | `generation_keyword_gate.py:301-302` (skeleton) | Unicode: Latin letters inside the admitted ranges that do not decompose under NFKD and are not in `_CONFUSABLES` are not folded. | **Admitted:** `ŋo dog`, `ƞo dog`, `witħout dog`, `ŋë` (Hypothesis hunt, shrunk). **Caught:** `nø`, `noŧ`, `łess`, `ı`, `ſ`, Cyrillic, Greek, math alphanumerics, fullwidth. The reviewed lexicon shares the gap (N054). The gate only fires after a planner mislabel, so this is defense-in-depth. | Scratch property: 6000 examples over every listed cue, with look-alikes, case, NFC/NFD/NFKD and 11 separators. | Not refused; expected `negation_cue`. | Admit a Latin letter only if its NFKD base is ASCII or it is on an explicit closed map (đ, ß, æ, œ, ø, ł, ...); otherwise return `script_unsupported`. | reproduced |
| F4 | P3 | `generation_keyword_gate.py:85-129` | Negation lexicon completeness (shared with the reviewed lexicon, N054). | **Missed:** Vietnamese `ko`, `k`, `hông`, `hok`, `cấm`, `tránh`, `xóa`; accent variants `khóng`, `khòng`, `chẵng` (the exact-match design choice); English `skip`, `drop`, `delete`, `erase`, `hide`, `fewer`, "all but"; CJK `去掉`, `冇`, `空`. | Gate probe table (about 200 strings). | Admitted; these are cues a planner mislabel could leave behind. | Add the unambiguous ones (`ko`, `cấm`, `tránh`, `xóa`, `去掉`, `冇`) and record the rest as misses. | reproduced |
| F5 | P3 | `tests/unit/test_generation_retrieval_attacks.py` (N1 rows), `generation_keywords.py:169-171, 236-240` | Test gap. | Mutants on a copied tree, focused tests, `-n 2`. **MR1:** drop the reach-to-segment-end condition → killed. **MR2:** drop the denial → `negation_scope_unproven` mapping → survived (no test pins the reason of a denial found only in the joined query, e.g. a bigram across two spans). **MR3:** drop the NEGATIVE-span overlap denial in `original_denied_texts` → survived. | 329 focused tests per mutant. | Two safety rules have no regression test. | Add a row: "A room with no dog wearing a hat." with caller `hat` → denied. Add a row: a cross-span bigram → excluded `negation_scope_unproven`. | reproduced |
| F6 | P3 | `test_generation_keyword_gate.py:320,393`; `test_generation_retrieval_attacks.py:682,704` | Test tooling: explicit `@settings(max_examples=...)` overrides the profile, so `--hypothesis-profile=explore` cannot widen these hunts. | Explore run: 4 passed, at the pinned counts. | — | — | Keep only `deadline=None` in the decorators and let the profiles set `max_examples`. | reasoned (Hypothesis settings inheritance) |

Notes (not findings):
- **N1:** `_IGNORED_WORDS` is now all of `ENGLISH_FUNCTION_WORDS`, which includes nouns (`can`, `paint`, `show`, `front`, `will`, `style`). So `negative:soda can` admits caller `beer cans`, and `negative:dog show` admits `show ring`; base blocked both. Whether that is wrong is debatable. Consider an articles-plus-prepositions list.
- **N2:** the checks table says ruff and mypy output is "quoted in the handoff", but the task file does not quote it. This is a PM wording fix.

## Residuals (pre-existing on `7be1b36`, not regressions; for PM triage)

- **R1, cross-segment negation:** "Never draw these animals.\nDogs.\nCats." with a TRUSTED ledger requests `dogs` and `cats`. Base requests the same two. Contract v3 restricts `depends_on` to the same segment, and the reviewed scope is segment-local, so the invariant holds as written. a1 widens the exposure from 192 words to every noun. Suggested separate task, fail-closed: cap the prompt when a NEGATIVE path holds a deictic or collective target (`these`, `those`, `the following`, `below`, `above`).
- **R2, contradictory TAGS:** `entity:dog, negative:dog` requests `dog`, and so does `entity:red hat, negative:hat`. Base behaves the same.

## Conservative choices (the PM questions in the task file)

| Choice | Judgement |
| --- | --- |
| Q1: originals keep reviewed segment taint, not the refined N1 rule | **Safe to keep.** It only drops originals that share a sentence with a denial. The refined rule trusts planner dependency binding; a pre-posed negated subject with a misbound dependency ("dogs are not allowed") would leak. That is reasoned only: my trusted-ledger probe failed coverage. |
| Q2: `negative:red` keeps blocking caller `red scarf` | **Safe to keep.** It over-excludes an optional caller keyword only. |
| Q3: possessive `its`/`their` stays deixis | **Safe to keep.** It fails closed to `query_unsupported`, which drops only a reference. Revisit only together with F2's deixis lists. |

## Coverage

| Dimension | Result |
| --- | --- |
| Gate: Unicode | **Refused:** fullwidth, Cyrillic, Greek, math bold, ZWSP/ZWNJ/SHY/WJ, NFD, dotless i, long s, superscript, circled, Arabic-Indic and CJK zeros. **Gaps:** F3. |
| Gate: case, NFKC, apostrophes | Clean. **Refused:** `ISN'T`, `isn’t`, `isnˈt`; `isn＇t` is caught by `compatibility_form`. |
| Gate: Vietnamese with and without accents | **Refused:** `không`, `khong`, `không có`, `chẳng`, `chưa`, `đừng`, `trừ`, `miễn`, `khỏi`, `bỏ`, `ngoại`, `vắng`, `thiếu`, `chả`, `chớ`. **Admitted:** `chó` (kept). **Misses:** F4. |
| Gate: negation, quantity, affixes | **Refused:** `-less`, `-free`, `sans-`, `non-`, bigrams, `w/o`, zero words and numerals, `less than one`. **Misses:** `nodog` (whole-token design), `un-`, `anti-`, `nary`. |
| Gate: possessives, pointing words, numerals | **Refused:** digits, `its`, `left`, `that`. **Gap:** F2. |
| Ledger binding: negative scope, N1 | `generation_negative_scope` = reviewed scope plus NEGATIVE paths plus dependents. Clean. The clause screen covers each holding segment. N1 relaxes the caller path only, and only when every cue sits in a NEGATIVE with a dependency that reaches the segment end. **Tests missing:** F5. **Pre-existing:** R1. |
| a2 F1 forms | Still blocked: `negative:dog`, `entity:no dog` and `entity:zero dogs` against `dog`, `dogs`, `red dog`, `DOG`, plus the `-less`/`-free` forms (tests pass, probes agree). **Reopened through accents:** F1. |
| Reference ownership | Allocation binding checks unchanged (`generation_references.py:496-501`). **Weakened:** the subject rule (F2). |
| Configuration audit | Both settings are StrictInt 1..4096 and a unique non-empty tuple of `Literal["latin","han"]`. They are mandatory, appear in both profiles, have non-default override tests (`max_keyword_characters=7/8/9`, `han`) and refusal tests (0, 4097, True, "128", `()`, duplicate, `cyrillic`, a bare string, missing). The Literal is aligned with `KEYWORD_SCRIPTS` and tested. The profiles keep `mode: "off"`. Clean. |
| Hash scopes, stale evidence | Spot-checked base against a1. The `image_generation.implementation_digest` changes (`ea64a96c…` → `58232640…`) and its closure does not include the gate. The wp8 closure goes from 245 to 247 members, including `generation_keyword_gate`. Both match the handoff list. Not every scope was recomputed. |
| Correction path unchanged | `git diff --stat 7be1b36 fe1c035` touches none of the correction modules, and `config.py` changes only `GenerationRetrievalSettings`. Clean. |
| Tests and Hypothesis | Delta suite: 461 passed. Explore profile: 4 passed (see F6). My scratch hunt property failed at `ŋë` (F3). |
| Lifecycle, secrets, platform | Nothing is started and no secret path is touched. The code is platform-neutral. Clean. |
| Docs | Docs are due at acceptance. The docstring overstates parity with `auto_reference_safety` (F2). N2. |

## Commands (copied allowlist tree `src`, `tests`, `configs`, `contracts`, `prompts`; base extracted with `git archive 7be1b36`)

Every command ran through the slot limiter (`.venv` Python; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_*` unset, `PYTHONPATH=<copy>/src`, basetemp under `.tmp/r3-vocab-widen-review/`, `-p no:cacheprovider`):

- Delta suite: `pytest test_generation_retrieval_attacks.py test_generation_keyword_gate.py test_generation_retrieval.py test_generation_retrieval_config.py test_generation_references.py -n 2` → 461 passed.
- Explore: `pytest test_generation_retrieval_attacks.py test_generation_keyword_gate.py -k property --hypothesis-profile=explore -n 2` → 4 passed.
- Mutants MR1-MR3: `pytest test_generation_retrieval_attacks.py test_generation_keyword_gate.py test_generation_retrieval.py -n 2 -x`. The mutated file was restored and byte-compared against the worktree.
- Probes: a gate string table, ledger probes (F1, F2, R1, R2), a base-tree comparison, a hash-scope spot-check and the scratch Hypothesis hunt.

## not_run

- **ruff and mypy:** no concrete suspicion (decision 111).
- **Full suite and CI:** worktrees never run them.
- **Full recompute of all 17 `implementation_*` digests:** only 2 were spot-checked; the rest are trusted to the handoff.
- **Coverage replay on the 60 R3-E2E prompts:** depends on the implementer's double, which is not re-reviewed here.
- **GPU, live planner and knowledge service:** out of scope.
- **Mutants replayed after the fixes:** this is the implementer's next attempt.
