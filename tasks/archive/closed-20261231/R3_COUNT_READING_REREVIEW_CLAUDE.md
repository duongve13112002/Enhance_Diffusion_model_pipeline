> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING attempt 2 delta re-review (Claude)

Reviewer `opus-countread-rerev` (`opus-qa-high`, Claude Opus 5.5, effort high), round 2 of 2 (decision 112). Delta `04b59ada..6081b441`, worktree `r3-count-reading`. CPU only. No GPU, paid, VLM or Git-write calls.

**Verdict: RETURN.** Three P2 findings: one is new (N1, it opens new false passes in the changed lines) and two are round-1 classes not fixed as classes (F2-char, F8-class). The other round-1 findings are fixed as classes.

## Round-1 findings

| Finding | Status | Evidence (probes in 3+ languages; reply/counted given as form N / obs M) |
|---|---|---|
| Opus F1, class 1: relative and operator leads with ranges | FIXED | 48 inputs in 12 languages ("at least 2-4", "remove 2 to 4", "至少2到4个", "적어도 2~4마리", "mindestens 2 bis 4", "ít nhất 2-4", ...) are all `unverifiable`. A range still lifts only for a neutral lead (`count_claims.py:740`). |
| Opus F2, class 2: scale and multiplier words | **NOT FIXED** for zh/ja/ko/th entities (N2) | Spaced languages are fixed ("al menos dos mil tazas", "mindestens zwei Dutzend", "ít nhất hai chục"). Character scripts still lift (see N2). |
| Opus F3, class 3: one digit definition | FIXED | The claim is `None` for 1², ¹², ⑫, ⒓, ⑴⑵, ₁₂, mixed-script 1٢ / 1๒ / 1𝟐 / 1２. Full-width, Arabic-Indic, Thai and math-bold runs read consistently. |
| Opus F4 + Gemini F-03: cross-language homographs | FIXED | English 1..999 (hyphen and space forms): typed, `satisfied` and attested, with entities ("apples",) and with none. 0 failures. Mixes of a read but untyped homograph ("six", "dos", "tre") with another numeral demote. "police seize two cars" still demotes (documented, P3). |
| Gemini F-01 / F-02, Opus F6: Korean counters and determiners | FIXED | "열이 있는 환자", "앞 열", "세모난 컵" and "한국" read nothing. 두 번째, 둘째, 한 쌍, 두 켤레 and 세 다스 are blocked on the word reader and the claim path. |
| Opus F7: table misreads | FIXED | per the tracked tests in `test_count_reading_classes.py` |
| Opus F5: R1-R3 mutants | tests added | The implementer's kill record is `not_run` here (decision 111). Reviewer mutants are below. |
| Gemini F-04: spaced-hyphen range | FIXED in the claim reader | "2 - 4 mugs", "2 – 4 mugs" and "2 ~ 4개" read as ranges. The status-path sibling is N1. |
| Opus F8: relative amounts on every path | **NOT FIXED as a class** (N3) | Leading markers and "more/lagi/más/ещё" demote. Verb-final and participle forms pass (see N3). |

## New findings

### N1 — P2, reproduced: a claimed digit range plus a disagreeing reply is a false pass

- **Where:** `src/image_correction/count_observation.py:335` (`if claim is None and reads_digit_range(text)`).
- **Input:** "2-4 mugs", entities ("mugs",); the reply is exact 5 (also at_most 5 or at_least 1); counted 5.
- **Observed:** `satisfied`. **Expected:** `unverifiable`, because the request is 2-4 and 5 is outside it. Without entities the same input gives `unverifiable`, so binding an entity makes the result *less* strict.
- **Root cause:** the claim is read, but `claim_agrees` fails, so the lenient lift is skipped. The range guard is skipped because the claim is not `None`. The strict `contradicts_text` reads "2-4" as one unreadable token and does not demote.
- **Siblings, all `satisfied`:** "2~4个杯子", "고양이 2~4마리", "2〜4匹の猫", "แมว 2-4 ตัว", "2-4 tazas", "2–4 mugs", "2－4 mugs".
- **Impact:** a false pass on an out-of-range count. These texts first read as range claims in attempt 2.
- **Minimal fix:** drop `claim is None and` (any digit-range text that has not been lifted is `unverifiable`). Add a test for a claimed range with a disagreeing reply.
- **Dash sibling (same class):** U+2212 −, U+2010 ‐ and U+2012 ‒ are missing from `_DIGIT_RANGE` and `_SPACED_DASH` (`count_claims.py:417,419`). "2−4 mugs" with exact 5 / obs 5 gives `satisfied` even without entities. That part is base behaviour, but the attempt claims the spaced-dash class.
- **Dash fix:** add the three code points to both character classes.

### N2 — P2, reproduced: character-script multiplier entities still lift (F2 not fixed as a class)

- **Where:** `src/image_correction/count_claims.py:460-474` (`_entity_ok`); the gap is `_CHAR_MULTIPLIER` at `count_numerals.py:1321`.
- **Input:** "至少2打鸡蛋" with entity ["打鸡蛋"]; the reply is at_least 2; counted 3.
- **Observed:** `satisfied`, a lift on "at least 2" eggs. **Expected:** `unverifiable`, because the request is at least 24.
- **Same result:**
  - "至少两双鞋" / ["双鞋"], "至少2对耳环" / ["对耳环"], "2到4打鸡蛋";
  - "少なくとも2ダースの卵" / ["ダースの卵"], "少なくとも2組の靴" / ["組の靴"];
  - "적어도 2쌍 고양이" / ["쌍 고양이"], "적어도 2켤레 신발" / ["켤레 신발"];
  - "อย่างน้อย 2 คู่ รองเท้า" / ["คู่ รองเท้า"].
- **Root cause:** `_CHAR_MULTIPLIER` needs a numeral *before* the multiplier. When the entity starts with the multiplier, the numeral is outside the entity, so `_entity_ok` sees a complete, numeral-free noun phrase.
- **Impact:** a false pass on a multiplied count wherever the bound entity text includes the multiplier. The base gave `unverifiable`.
- **Minimal fix:** in `_entity_ok`, refuse an entity that contains a multiplier or scale word of any script (打 双 雙 对 對 副 ダース 組 対 足 다스 쌍 켤레 โหล คู่ 十 百 千 万 萬 ...). This is the same table without the leading-numeral requirement. Add the cases above as tests.

### N3 — P2, reproduced: verb-final and participle relative forms pass strictly (F8 class)

- **Where:** `src/image_correction/count_claims.py:848-893` (`_relative_spaced`, `_relative_chars`); consumed at `count_observation.py` (the first guard of `count_check_status`).
- **Input:** "猫を2匹追加"; the reply is exact 2 (or relative 2); counted 2.
- **Observed:** `satisfied`, with or without entities. **Expected:** `unverifiable` (R-REL: the wire carries no source count).
- **Same result:** "猫を二匹削除", "고양이 2마리 추가", "고양이 2마리 제거", "เพิ่มแมว 2 ตัว", "ลบแมว 2 ตัว", "把2个杯子删除", "2 mugs added", "2 mugs removed", "another two apples", "2 Tassen hinzufügen", "2 Tassen entfernen", "2 кружки добавь".
- **Docs that claim otherwise:**
  - `tasks/R3_COUNT_READING_TASK.md:97,171` say relative forms are "unverifiable on every path … every language including ja/ko/th". So do `count_observation.py:42` and N087.
  - The tracked relative-text list in `test_count_reading_classes.py` has no verb-final ja/ko/th forms.
- **Impact:** an edit that should be checked against a source count is passed on the absolute number. These are the canonical ja/ko/th word orders. Round 1 rated F8 P3; it is raised to P2 because attempt 2 asserts the property in docs and code comments and fails it on the primary word order of three supported languages.
- **Minimal fix:** read the relative verbs (追加/削除/加える/추가/제거/더/เพิ่ม/ลบ/添加/删除/hinzufügen/entfernen/добавь/added/removed/another) anywhere in the text, not only as leads. Add these inputs to the tracked list.
- **Alternative fix:** narrow the documented claim to the forms that are actually read.

### Nonblocking

- **P3 — M3 survived.** The guard is the Korean ordinal block `not found[2]` in `numeral_prefix` (`count_numerals.py:1388`). The mutant changes `numeral_prefix("ko", "둘째 고양이")` from `None` to `(1, 2)`. No claim or status changed in my probes, because the counter gate downstream masks it, so it is defence in depth. Add a direct unit assertion on `numeral_prefix`.
- **P3 — "고양이 두번"** ("cat, twice") reads as an EXACT 2 claim and is typed. Not a wrong pass for a request of 2, but 번 (times) is not a count of objects.
- **Base reply-trust design, not delta:** when a scale or multiplier word or an ordinal is unread and the claim is `None` ("적어도 두 쌍 신발", "최소 세 다스 계란"), the strict rule trusts the reply. That is the documented base design.

## Coverage

| Dimension | Result |
|---|---|
| Correctness of the delta lines | N1, N2, N3 |
| No new false pass for English 1..999 | clean |
| Homograph combinations | clean |
| Attestation path (`candidate_coordinator.py:1425-1539`) | clean: `attested_total` is `None` for every English relative form tested; attestation requires SATISFIED |
| Edge forms: superscript, circled, mixed-script, full-width digits | clean |
| Korean counters and determiners | clean (P3 test gap M3) |
| Security, secrets, lifecycle | not applicable (pure text functions; nothing started) |
| Tests and docs | the tests miss N1-N3; the docs overstate N3 |

## Checks run

All runs used the project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TEMP/TMP and basetemp under `.tmp/rev/`, and went through `tools/agent-workflow/test_slot.py`. The import origin was asserted as `<worktree>/src/image_correction`, and as the mutant copy for each mutant.

- **Probes:** `.tmp/rev/p1.py`-`p10.py` (`observe_count` + `count_check_status`, `read_claim`, `numeral_prefix`).
- **Hypothesis explore**, `test_count_numerals.py test_count_claims.py test_count_observation.py test_count_reading_classes.py -k property --hypothesis-profile=explore -n 2 -q`: `41 passed in 59.31s`.
- **Hypothesis explore**, `test_count_attestation.py test_fix282_count_reading.py -k property --hypothesis-profile=explore -n 2 -q`: `1 passed, 2 warnings in 6.19s`.
- **Mutants** (scratch copies of src/tests/prompts/configs/contracts; the four count test files; `-n 2 -x`):

| Mutant | Target | Result |
|---|---|---|
| M1 | `_digits_agree` `return False` → `pass` (`count_claims.py:455`) | killed (`1 failed, 540 passed`) |
| M2 | range gate `lead_kind is ClaimKind.EXACT` → `True` (`count_claims.py:740`) | killed (`1 failed, 434 passed`) |
| M3 | drop `not found[2]` in `numeral_prefix` (`count_numerals.py:1388`) | **survived** (`620 passed`); P3 above |

## not_run

- **Implementer's full runs, Ruff/mypy and mutant replays:** superseded (decision 111).
- **Full suite and CI:** the worktree rule says not to run the full suite; Ubuntu CI on push is canonical.
- **Live VLM/GPU:** out of scope; no hardware or paid-call authorization.
