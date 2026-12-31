> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CONCEPT-SRC-FIX: Gemini review findings on the merged concept retrieval source

R-IDs: R-261 (zero false pass, messy-input drop). Decisions 130, 385, 386, 387, 393, 403.

## Input

- Gemini supplementary review of the concept retrieval source merged at `8e5f8e3b`. The verdict is RETURN, reached by reasoning only, with no code run: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/concept-src-g/REVIEW.md`.
- Its findings:

  | # | Sev (Gemini) | Claim |
  |---|---|---|
  | F1 | P0 | Rule D2 (`concept_mentions.py` `_read_as_cue`, `_KEPT_PLAIN_CUES = {"khong"}`) drops the unmarked `chua`/`cho`/`tranh`/`cha` cue in a prompt that has any marked Vietnamese letter. Example: `Áo dài, chua có nón lá` leads to `non_la` being accepted as a plain window |
  | F2 | P1 | `negation_checks.py`: `hong`/`deo` are in `POSITIVE_READINGS` and missing from `NEVER_CLEARED`. The restorer's `hồng`/`đeo` reading clears the slang negator (`pho tai hong hanh`) |
  | F3 | P1 | Spaced letters of slang negators, marked removal verbs and removal runs (`b ớ t hành`, `đ é o hành`, `l o a i  b o`) evade `_SPACED_CUES` and `_cue_tokens` |
  | F4 | P2 | `concept_decision.py` (about :321): the whole-prompt fallback fires even when an ambiguous word window was accepted, so two concepts are admitted |
  | F5 | P2 | `window_evidence` ignores `negation_unverifiable` (`keep_flagged`), so the window fails open as `not_required` |
  | F6 | P3 | `word_windows` `_planned()` builds every slice before the `max_windows` check |

- Decision 393 (user): unmarked `chua`, `cho`, `tranh` and `cha` stay refused when they may be negators; `thay thế … bằng` still counts as negation.
- Decision 386: restored text may add candidates but never bypasses negation.

## Progress

## Reproduction (implementer Sonnet 5.5, head 1d9aa30e; read-only probes, no product edit)

Probes: `.tmp/concept-src-fix/probe_f1.py`, `probe_f23.py`, `probe_f3b.py`, `probe_f456.py`, `probe_f6.py` (outputs `*.out`; the probe scripts, measure scripts and row files were deleted at handoff per the brief, the outputs, summaries, `red.log`, `mutants.log` and `held/` stay in `.tmp/concept-src-fix/`). Settings: `phrase_v1`, `keep_flagged` rule 6, whole prompt on, 4 words.

| # | Verdict | Observed | Design rule and decision |
|---|---|---|---|
| F1 | exact input **not reproduced**; class **reproduced** | `Áo dài, chua có nón lá` is excluded (`chua có nón lá`): D2 needs a Vietnamese-only letter (`đăơưĩũ` or U+1EA0-1EF9) and `á`, `à`, `ó` are not. Reproduced with `Người mặc áo dài, cha có khăn đóng` (`ặ`): `cha` dropped, windows `có khăn`, `khăn đóng` plain. `Phở bò, chua hành` (`ở`): plain window `hành`. Same for every unmarked Vietnamese negator homograph: `dung`, `bo`, `tru`, `vang`, `thieu`, `mien`, `xoa`, `khoi`, `ngoai` (`Phở bò, bo hành` keeps `hành`). `chuẩn không hành` is fine (marked `không`). `Bức ảnh Chùa Một Cột, tranh tượng Phật`: `tranh` is no gate cue at all (also in unmarked prompts), see Q3 | D2 is a deliberate rule (measured over-refusal, tests `test_concept_mentions.py:343-345`: `cà chua`, `Chân dung`, `hoa mai`; decision 385(2): real negation still refused). 393 (later) overrides it for `chua`, `cho`, `cha` (and `tranh`); the class (every Vietnamese negator skeleton) follows 386 and the brief |
| F2 | **reproduced** | `pho tai hong hanh` -> `phở tái hồng hành`: `restored_check` = `passed`; `pho tai deo hanh` -> `đeo`, `dẻo`, `đèo`: `passed`. `ko`, `hem`, `khum`, `ngung`, `hok` are `failed` or `not_run`. Key overlap `POSITIVE_READINGS` and `_UNMARKED_SLANG`: `hong`, `deo`; marked slang skeletons `hong` (hổng, hông), `deo` (đéo), `ko`, `khog`, `hom` are covered only by chance | Deliberate PM answer 1 (positive readings; tests `test_negation_checks.py:339-340`: `hoa hồng đỏ`, `đeo kính` `passed`). PM answer 1 lists the never-cleared words as `khong ko hok chang dung cho chua`, not `hong`/`deo`; U4 in the pre-mortem expected `hong`/`deo` to fail. 386 ("restored text never bypasses negation") and the brief override it |
| F3 | **reproduced** for 36 spaced forms; the two quoted inputs are caught only by accident | `b ớ t hành` and `l o a i  b o` are caught because a sub-piece (`b ớ`=`bo`, `b o`) is a gate cue. Misses (plain form `failed`, spaced form `passed`, gate silent, no exclusion): marked slang `đéo hổng hông hơm`; unmarked slang `hem deo hong`; marked removal `hủy huỷ dẹp ngừng ngưng hết mất tắt thôi` (`bớt`, `dừng`, `ngăn`, `gạt` are caught only through a sub-piece cue); `ngung`; English removal `wo wthout barring nah`; telex `chuwa dduwfng`; replacement runs `thay vì`, `thay thế`, `hơn là`, `in place of`, `in lieu of`, `replace`, `swapped`; gapped `đổi X thành`, `chuyển X sang`; and the **gate** bigrams `other than`, `apart from`, `all but`, `but for`, `save for`, `aside from` spelled as letters. Unspaced plain windows are not checked against these lists either (see Q3). Source: `_SPACED_CUES` holds the cue tables only, no slang, removal, run or bigram | No rule exempts them. 130 (spaced, split, confusable) and the module docstring ("a window of two or more consecutive words whose joined skeleton is a cue skeleton is a cue") apply |
| F4 | **reproduced on synthetic evidence only**; unreachable from `word_windows` | `decide_concepts([ambiguous passed non_la, whole ao_dai])` accepts `ao_dai` and `non_la`. No real plan has ambiguous windows and a whole window together (0 of 9 prompts): the whole window needs `not excluded`, and every ambiguous scope is an excluded span | The docstring contradicts itself: rule 6 says an ambiguous window "never hides the whole-prompt fallback"; the fallback paragraph says "only when no word window claims any concept". An accepted ambiguous window is a word window that claimed. Gemini's line fix is right: add `not hits` |
| F5 | **reproduced** | `keep_flagged` windows with `negation_unverifiable=True` (`ชุดไทย without hat`, `ao dai ชุดไทย`, whole window too): `window_evidence(..., negation_check=None)` gives `not_required`, `decide_concepts` accepts `non_la`. Four of four prompts | Docstring of `concept_mentions` rule 3: flagged windows "cannot be proven negation-free"; `structural_check` already refuses them. No rule allows acceptance |
| F6 | **not reproduced** | `_planned` builds only run unit lists (linear) and counts windows arithmetically; `_cut` runs after the limit check. 1k/5k/20k words: 1.2/6.2/24.8 MB peak, 0.5/2.6/11 s, linear; 95 % of the time is `denial_cues` in the gate, not `_planned` | P3, no change; one green pin test that a refused plan never calls `_cut` |

## Plan (implementer Sonnet 5.5, head 1d9aa30e)

Fail-closed invariants, one per class:

- **F1:** a word that is the unmarked skeleton of any marked Vietnamese negator (`chua`, `cho`, `cha`, `dung`, `thieu`, `vang`, `tru`, `ngoai`, `khoi`, `mien`, `xoa`, `bo`, `khong`, `chang`) is never read as a non-cue because the prompt holds a marked letter. It leaves the cue set only inside a listed marked non-cue pair (`cà chua`, `chân dung`, exact marks). D2 stays for foreign and English liftable homographs (`mai`, `non`, `ban`, `ni`...).
- **F2:** `NEVER_CLEARED` is a superset of every slang skeleton (`_UNMARKED_SLANG` plus the folded `_MARKED_SLANG`), derived, not copied; `POSITIVE_READINGS` keys and `NEVER_CLEARED` are disjoint, enforced at import.
- **F3 (metamorphic):** for every cue family and every spelling transform (single-letter spaced, piece-split, any gate separator, confusable letter), the transformed prompt is refused wherever the plain form is. Built on the gate scanner, not a second scanner.
- **F4:** the whole-prompt window is read only when no word window produced a hit and no plain window claimed.
- **F5:** a `WindowEvidence` is `not_required` only when both `negation_unverifiable` and `negation_ambiguous` are false. Any flagged window, whole kind included, needs a `passed` check before it accepts; no verifier exists today, so it stays refused.

Fix per finding, with the functions touched:

| # | Change | File, functions |
|---|---|---|
| F1 | `_read_as_cue` D2 branch keeps negator skeletons (set derived from `_VIETNAMESE_MARKED_CUES` through `trigram_fold`); `_NOT_CUE_PAIRS` gains `cà chua`, `chân dung`; docstrings and rule 2 text updated | `concept_mentions.py`: `_read_as_cue`, `_NOT_CUE_PAIRS`, module docstring |
| F2 | `NEVER_CLEARED` gets `_UNMARKED_SLANG` and the marked-slang skeletons; `hong`, `deo` leave `POSITIVE_READINGS`; two tests flip to `failed` | `negation_checks.py`: `NEVER_CLEARED`, `POSITIVE_READINGS`, import-time guard |
| F3 | (a) gate: `_SPACED_CUES` also holds the joined `_CUE_BIGRAMS`; `_spaced_letter_cues` takes optional `cues` and `prefixes` (default: the module sets) and a new public `spaced_cue_spans(text, skeletons)` wraps it. (b) `negation_checks._cue_tokens` adds a spaced pass over the target skeletons of every family (slang, unmarked, removal, English removal, typed forms, joined replacement and removal runs, joined gate bigrams); `_phrases` takes the spaced pieces as virtual words so the gapped markers (`thay ... bằng`) match | `generation_keyword_gate.py`: `_SPACED_CUES` (one expression), `_spaced_letter_cues` (two optional parameters), new `spaced_cue_spans`; `negation_checks.py`: `_cue_tokens`, `_phrases` |
| F4 | `if not hits and not any(...)`; docstring rule 6 and fallback paragraph made consistent; the existing oracle in the property test counts an accepted ambiguous window | `concept_decision.py`: `decide_concepts`, docstring |
| F5 | `window_evidence` derives the state from both flags (`negation_check` required for either flag, refused for neither); `WindowEvidence` allows a check state on a whole window; the fallback loop accepts a whole window only if `not_required` or `passed`, else `NEGATION_CHECK_NOT_PASSED` | `concept_decision.py`: `window_evidence`, `WindowEvidence.__post_init__`, `decide_concepts` |
| F6 | none; green pin test | `tests/unit/test_concept_mentions.py` |

Tests, red first on `1d9aa30e`: one case per reproduced row above plus the sibling lists; Hypothesis (1) any cue of any family in a spaced, split or confusable spelling inside a prompt never gives the object window an accepted or `passed` status (planner exclusion or `structural_check` = `failed`); (1b) no reading of a slang skeleton makes `restored_check` `passed`; (2) fallback exclusivity: adding whole windows to word evidence with an accepted word window never changes `accepted`; (3) every flagged `MentionWindow` through `window_evidence` and `decide_concepts` is accepted only with `passed`. Mutants: 3-10 on the changed lines, focused tests, at most 2 workers.

### Over-refusal cost (CPU, saved rows, before 1d9aa30e; no model)

Method: `.tmp/concept-src-fix/measure.py` recomputes the added-origin checks with the worktree source from the saved fit rows (`runs/retrieval-eval/reports/d27-contrast-fit`, pool `g26-gemma2-gpu`, restorations `rs26-fit`, queries `tune-g1`), plus each query's window plan; `measure_req.py` does the plans and `structural_check` of the 70 numbered prompts of `data/requirement_experiment/` (train/dev, 392). It reproduces the recorded checks for all 1142 rows (mismatch 0) and gives accept-eligible r@5 0.935 (clean 0.955, messy 0.842, drop **11.27** points; the recorded post-(d) figure is 11.4). `gate_overrefusal_measure.py` compares the gate only and needs `--baseline-gate`; the gate edits here add refusals only for spelled-out cues, so it is run once after the edit.

A scratch prototype of F1 and F2 (deleted) gave, before -> after:

| Measure | before | F1 all negator skeletons (default) | F1 only `chua cho cha tranh` |
|---|---|---|---|
| tune plans with an excluded span (of 1142) | 102 | 115 (+13) | 110 (+8) |
| requirement prompts with an excluded span (of 70) | 13 | 17 (+4) | 16 (+3) |
| requirement windows total | 2429 | 2281 | 2328 |
| added-origin checks (`whole_only` 210/309, `flagged_only` 48/5/6, `restored_only` 49/100/1 failed/passed/not_run) | | unchanged | unchanged |
| accept-eligible r@5 clean / messy / drop | 0.955 / 0.842 / 11.27 | same | same |

Changed plans lose whole clauses: `cho nam đứng nghiêm...`, `cho nữ đứng chào...`, `cho nam giới`, `cho người chơi`, `bo cong mềm mại...`, `bo mạch điện tử`, `vang trời`, `vang dội`, `chua ngọt`, `chua cay...`, and in the requirement set `Cho bé cầm một tô phở nhỏ`, `Cho cô gái mặc áo thun...`, `Cho hai bạn ở giữa nắm tay nhau` (imperative `cho` is not a negator, but `chớ` is and the two read alike unmarked; decision 393 accepts this) plus one mixed English line (`... eating pho bo`, under a marked `Nguồn:` header). F2 changes no saved row (no `hong`/`deo` row in the fit side), so its cost is only real-user recall (`hoa hong`, `deo kinh`). The measured messy drop at the check level stays 11.27; the plain-window loss is a window-level recall cost that needs the GPU window stage (`not_run`). F3-F6 change no row of either set. After the edit I rerun both scripts once and report the diff.

### Questions (at most 5, defaults)

1. **F1 breadth.** Decision 393 names `chua cho tranh cha`. Default: the whole class (every Vietnamese negator skeleton, +13 tune plans, +4 requirement prompts) because 386 and the brief say real negation is always refused (`Phở bò, bo hành`). Cheaper alternative: only the four (+8, +3). Pairs listed: only `cà chua`, `chân dung` (existing tests); `chua ngọt`, `chua cay`, `bo mạch`, `vang dội` stay refused (a dictionary was not consulted).
2. **F2 cost.** Default: `hong` and `deo` are never cleared by a restorer (386, brief), so `hoa hong do` and `co gai deo kinh` through a restored candidate become `failed`; two tests flip. The alternative is to keep them readable and document the leak.
3. **`tranh` and plain windows.** `tranh` is no gate cue (painting noun, gate decision), so unmarked `tranh` is refused only for added candidates, never for plain windows; and the slang, removal and replacement lists of `negation_checks` guard added candidates only (`Phở bò, đéo hành`, `thay vì hành` keep a plain `hành` window; the entailment check (d) is the second layer). Default: no change, recorded as residual risk. Say if 393 means a plain-window cue.
4. **F5 meaning.** Default: an unverifiable (uncovered script) window is accepted only with a caller-supplied `passed` check; none exists today, so `keep_flagged` windows score but never accept. It also lets a whole window carry a check state (a validation change).
5. **Gate edits.** F3 needs three small edits in `generation_keyword_gate.py` (`_SPACED_CUES` expression, two optional parameters of `_spaced_letter_cues`, new `spaced_cue_spans`). `sonnet-residual-p3` edits other places of the file (`Pe` closers); the hunks do not overlap. Default: proceed. Alternative: a second scanner in `negation_checks`, which duplicates the separator, clitic and invisible-character rules.

Status (plan stage): STOP for the PM go (decision 336). Scratch kept: `.tmp/concept-src-fix/` (probe scripts, `*.out`, before/after rows).

## PM decisions after the go (pending user review, board q-405)

PM go (board q-405): Q1 whole class (narrow set `chua cho cha tranh` as a documented alternative), Q2 `hong`/`deo` never cleared, Q3 changed (planner also excludes marked slang, removal and replacement markers from one shared table), Q4 default, Q5 gate edits. First update: F1 on HOLD. **Later overriding decision 406 (user, pending review on q-405): the merged VLM step judges negation in every language and the rule layer is frozen. Final scope: F4, F5 and the F6 pin test. F1, F2, F3 and the Q3 change are dropped; no cue table, spelling rule or spaced-form detector is added or widened.**

### Reverted items (decision 406) and VLM negation-test inputs

All F1-F3/Q3 edits were prototyped and measured, then reverted. Verified by `git status` and `git diff --stat`: only `concept_decision.py` and `test_concept_decision.py` differ from `1d9aa30e`, plus this file and the F6 test. Reverted: `generation_keyword_gate.py` (`_SPACED_CUES` joining `_CUE_BIGRAMS`, `spaced_cue_spans`), `negation_checks.py` (derived `NEVER_CLEARED`, table-based `_cue_tokens`), `concept_mentions.py` (planner marker spans, `_preposed`, `_marker_scope`, imports from the shared table), `test_negation_checks.py` (two flipped `hong`/`deo` entries), the F1-F3/Q3 tests. The shared table `src/image_correction/negation_cues.py` is untracked; the shell guard refused `rm`, so the file is overwritten with a one-line docstring and **the PM must delete it** (nothing imports it). A copy of every reverted artefact is in `.tmp/concept-src-fix/held/` (patch, shared table, F1-F3/Q3 tests, original `negation_checks.py`) while this task is open; the inputs below are the durable record.

Inputs for the multilingual VLM negation test (all reproduced on `1d9aa30e`; expected: a negation, so the object must not be accepted):

- F1, unmarked negator homograph read as a non-cue because the prompt has a Vietnamese-only mark: `Người mặc áo dài, cha có khăn đóng`; `Phở bò, chua hành`; `Phở bò, bo hành`; the same with `dung`, `tru`, `vang`, `thieu`, `mien`, `xoa`, `khoi`, `ngoai`. Counter-cases that must stay accepted: `Cho bé cầm một tô phở nhỏ`, `cà chua`, `Chân dung`, `hoa mai`, `chua ngọt`, `bo mạch`, `vang dội`. Class prototype cost: all negator skeletons +13 tune plans and +4 requirement prompts with an excluded span; narrow `chua cho cha tranh` +8 and +3.
- F2, restorer reading of a slang skeleton: `pho tai hong hanh` -> `phở tái hồng hành` and `pho tai deo hanh` -> `đeo`, `dẻo`, `đèo` all gave `restored_check` = `passed`. Counter-cases that read as content: `hoa hong do` -> `hoa hồng đỏ`, `co gai deo kinh` -> `cô gái đeo kính`. No saved row changed.
- F3, spelled-out cues the planner and `structural_check` miss (plain form refused, spaced form `passed`; probe `probe_f23.py`, `probe_f3b.py`): marked slang `đ é o`, `h ổ n g`, `h ô n g`, `h ơ m`; unmarked `h e m`, `d e o`, `h o n g`; removal `h ủ y`, `d ẹ p`, `n g ừ n g`, `h ế t`, `m ấ t`, `t ắ t`, `t h ô i`, `n g u n g`; English `w o`, `w t h o u t`, `b a r r i n g`, `n a h`; telex `c h u w a`, `d d u w f n g`; replacement runs `t h a y  v ì`, `t h a y  t h ế`, `h ơ n  l à`, `i n  p l a c e  o f`, `r e p l a c e`, `s w a p p e d`; gapped `đổi hành thành`, `chuyển hành sang`, `thay hành bằng` spelled out; gate bigrams `o t h e r  t h a n`, `a p a r t  f r o m`, `a l l  b u t`, `b u t  f o r`, `s a v e  f o r`, `a s i d e  f r o m`. Example prompt shape: `Phở bò, đ é o hành`. The quoted `b ớ t hành` and `l o a i  b o` are caught only because a sub-piece is a gate cue. Unspaced plain windows also keep an object after slang, removal and replacement words (`Phở bò, đéo hành`, `thay vì hành`, `đổi hành thành bún`): the entailment step (d) was the only layer.
- Residual risks, not fixed: unmarked `tranh` and every cue-table word stay non-cues for plain windows; D2 stays a deliberate rule (decision 385(2)); `hông` (hip) has a content sense.

## Build progress (context checkpoint)

### Result (final scope F4, F5, F6 pin)

Changed files: `src/image_correction/concept_decision.py` (F4, F5, docstring), `tests/unit/test_concept_decision.py`, new `tests/unit/test_concept_negation_fixes.py` (F6 pin only; the name is kept so the earlier file reference stays valid). No new rule, table, spelling rule or config key.

- **F4** (synthetic only, unreachable from `word_windows`): the whole-prompt fallback runs only `if not hits and not any(plain window claimed)`. An accepted flagged word window is a hit and hides the fallback; an unaccepted one is not.
- **F5**: `window_evidence` requires a check state when `negation_ambiguous` or `negation_unverifiable` (any kind, whole included) and refuses one for a plain window; `WindowEvidence` no longer forbids a check state on a whole window; the fallback accepts a flagged whole window only with `passed`, else `NEGATION_CHECK_NOT_PASSED`. No verifier for an unverifiable script exists, so such windows score but never accept.
- **F6**: pin test only (a refused plan never calls `_cut`); green by design.
- **Red first** on `1d9aa30e` (`.tmp/concept-src-fix/red.log`): `test_accepted_flagged_window_hides_the_whole_prompt_fallback`, `test_property_a_flagged_mention_window_accepts_only_with_a_passed_check`, `test_unverifiable_script_window_is_never_accepted_without_a_passed_check` red; `test_property_whole_prompt_never_adds_to_an_accepting_word_window` did not find the F4 case on the old code (the explicit test covers it). Removed `WindowEvidence(0, 3, "whole", (), "passed")` from the invalid-evidence list (now valid under F5).
- **Tests** (`test_slot`, `-n 2`): the brief's selection (`test_concept_negation_fixes`, `test_concept_*`, `test_negation_*`, `test_generation_keyword_gate*`, `test_retrieval_eval_*`) 2937 passed in 384 s; after the lint-only edits to two test lines, `test_concept_decision.py` plus the F6 file 77 passed. Hypothesis `ci` profile (derandomized); two properties added (fallback exclusivity; flagged window accepts only with `passed`).
- **Mutants** (scratch copy, `test_concept_decision.py` only, `-n 2`, `-x`): 8 of 8 killed: drop `not hits`; invert it; whole fallback ignores the check; whole fallback accepts `failed`; unverifiable flag dropped from the state rule; ambiguous flag dropped; both flags required (and); plain window may carry a check. First run was invalid (the scratch copy imported the worktree `src` through `pyproject` `pythonpath`; all 8 "survived"); redone with the scratch `pyproject.toml`, imported path checked.
- **Lint** (once on final bytes): `ruff check` "All checks passed!"; `ruff format --check` "3 files already formatted" (earlier run caught one E501/format finding on the `decide_concepts` line, fixed) and `flake8` exit 0 (two E501 in new tests, fixed); `mypy` (project scope `src/image_correction`) `Success: no issues found in 343 source files` for `--platform win32` and `--platform linux`. Tests are outside the mypy scope and carry earlier errors at lines 188 and 605; no new ones in my lines.
- **Over-refusal before/after** (`measure.py`, `measure_req.py`, final bytes, 0 mismatches against the recorded checks): identical, 0 of 1142 tune rows and 0 of 70 requirement rows changed; r@5 all 0.935, clean 0.955, messy 0.842, drop 11.27 points; plans with excluded span 102 of 1142; requirement set 13 of 70 with excluded span, 23 `structural_failed`, 2429 windows. F4/F5 only add refusals for flagged windows, none of which accepted in the saved rows.

### Configuration impact and audit (decision 315, N088)

Configuration impact: none operational, with the concrete reason that F4/F5 change decision logic, not a deployment, model, threshold, budget or path. The changed path adds no literal beyond the existing wire names (`NEGATION_CHECK_NOT_PASSED`, `"whole"`, `"passed"`).

| Audit row | Value | Source / validation | Classification |
|---|---|---|---|
| model family/variant/task/format; provider/endpoint; device/dtype/RAM/VRAM; workers/batch; geometry/steps/guidance/strength/seed; retries/deadlines; cache/temp/output paths; lifecycle | not touched | no service or backend changed | n/a |
| `"passed"` as the only accepting check state, `"not_run"`/`"failed"` refuse | state names | `NEGATION_CHECKS` validated in `WindowEvidence.__post_init__`; unknown state refused (test) | safety-bound (fail-closed invariant, decisions 130, 385, 386) |
| `window.kind == "whole"` fallback | kind names | existing wire constant | protocol-bound |
| `negation_ambiguous`/`negation_unverifiable` flags | planner outputs | `window_evidence` refuses a missing or surplus state (tests, non-default combinations by the property) | safety-bound |

Handoff labels: **Current status**: F4, F5, F6 pin done and checked; F1-F3 and Q3 reverted per decision 406; no commit. **What was already done**: reproduction table, red-first tests, source and tests above, 8 mutants, lint, mypy, over-refusal measure. **What the next agent must do**: the PM deletes untracked `src/image_correction/negation_cues.py` (blanked, unused), integrates, and runs the Ubuntu CI; the VLM negation test set takes the inputs listed above; docs (README, implementation-notes, STATUS) are left to the PM at acceptance. **What must not be repeated**: do not re-add cue tables, spelling rules or spaced-form detectors in the rule layer (decision 406); do not rerun the measure scripts on unchanged bytes.

## AUTO PROGRESS 2026-10-16T14:28:06+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix):
  - `## r3-concept-src-fix-20261016`
  - `M src/image_correction/concept_decision.py`
  - `M src/image_correction/concept_mentions.py`
  - `M tests/unit/test_concept_decision.py`
  - `M tests/unit/test_negation_checks.py`
  - `?? src/image_correction/negation_cues.py`
  - `?? tasks/R3_CONCEPT_SRC_FIX_TASK.md`
  - `?? tests/unit/test_concept_negation_fixes.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\src\image_correction\negation_checks.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\src\image_correction\generation_keyword_gate.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\tests\unit\test_concept_negation_fixes.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\src\image_correction\concept_mentions.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\src\image_correction\negation_cues.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\.tmp\concept-src-fix\f1_held_tests.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\src\image_correction\concept_decision.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\tasks\R3_CONCEPT_SRC_FIX_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\tests\unit\test_negation_checks.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-src-fix\tests\unit\test_concept_decision.py`
- last assistant text: Now restoring 'negation_checks.py' and 'concept_mentions.py' from HEAD, with 'git show' (read-only) into '.tmp', then checking the diff is empty.
