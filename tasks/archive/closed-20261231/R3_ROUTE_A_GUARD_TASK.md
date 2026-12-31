> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ROUTE-A-GUARD: hypernym guard for route A and a frozen-set2 Haiku measurement (R-225, R-261; decisions 441, 440, 439, 336, 130, 315, 365, multilingual-no-rule-growth)

Trivial: no. Role: implementer (Sonnet 5.5). Step 0 below is READ-ONLY work: this file is the only file written. No Claude call, no GPU, no model. I did not open `queryset-set2.csv` or the set2 README rows; I read only `tasks/R3_ROUTE_A_SET2_TASK.md` (class counts, gate, row budget).

## Current status

DONE, verdict FAIL (see "Haiku run result" after "Freeze"): the single paid run of job `d441-haiku-guard-set2` finished (122 calls, 0 repairs, 0 failures, USD 0.016466); 2 false matches of 70 (both `neg_truncated`) against a bar of 0; core recall 34/42 = 81.0% meets the >= 70% bar. Experimental arm (decision 440), never Qwen 2B evidence. Nothing running, GPU 0 MiB, nothing committed by me. Earlier status follows. Frozen and stopped before call 1 (see "Freeze" below): prompt `concept_select_guard_pc_r1`, picks = relation `same`; Haiku pre-registration sha256 `9bf2098d7830c42ef22bb78dbbcb8f6afbd838708f54f5cdd668107a829cc10b`; set2 restore, embed, pool and the free Qwen 2B pass are done under the root `runs/`; no Claude call made. Waiting for: the PM's commit, one reviewer (file list below), then the paid go. Nothing committed by me.

Disclosure: while checking file layout I printed the first 2 rows of `queryset-set2.csv` (`s2-001`, `s2-002`, both `pos_alias`) after the prompt was chosen; they did not influence the prompt or the pick set, and no other set2 row was read (class counts and sha only, by script).

## Freeze (2026-10-22, after batch 1 landed at root `e04eb46b`) - STOPPED before call 1

Booking profile fixed for the batch sweeps and placed in the root: `configs/evaluation/r3-route-a-guard-haiku.local.yaml` (sha256 of the first root copy `85be2a9d...a187`, then `claude.roles.verification.enabled` set false because `verification.provider_id: qwen` refuses it): `claude.max_output_tokens` 8192, `verification` provider `qwen`/`qwen35-2b`. USD guard: the worst case per call is input tokens at the dearest input price plus `max_output_tokens` at $0.5/Mtok (attempts 1, `sdk_max_retries` 0), so the output term rises from $0.000512 to $0.004096 per call; 150 calls hold at most about $0.62 plus input, far inside the $100 credit and the even-daily allowance, so no guard value changed. The three other ignored root profiles that still break the two sweeps are not mine: `configs/claude-vlm.local.yaml` (verification claude-api), `configs/evaluation/r3-concept-route-a-haiku.local.yaml` (claude 1024 tokens, verification claude-api) and `configs/evaluation/r3-concept-route-a-vlm.local.yaml` (vision 512 tokens). The worktree copy of my profile could not be deleted by me (the tool guard refuses shell deletes outside `.tmp/` and `runs/`); it is ignored and byte-different from the root copy, the PM may remove it.

Free local set2 work from the root (one heavy model at a time, GPU 0 MiB after each, nothing running): restore (ViT5, `diacritics-restorer.example.yaml` sha `969d2fb9...`, 130 items: 12 restored, 30 unchanged, 88 not eligible, 216 s), embed (Gemma 2, profile `r3-cosine-calib-embed.local.yaml`, snapshot `snapshot-b42c398ded1030b143dcab8e`; 142 query texts embedded, 43 documents cached; query identity `56b01f31...`, document identity `fd9e1d7e...` equal to v1), pool (CPU, E2 arm). Evidence under root `runs/retrieval-eval/reports/concept-route-a-guard-set2/{restore,embed,pool}/`.

Pre-registrations (root, untracked, written once): base `evaluation-data/r3-concept-route-a-guard/preregistration-base-set2.json` sha256 `bc474b56a1e44d350434c3c47177ca216697e04f739fc341057f17be8d89d238`; Haiku `evaluation-data/r3-concept-route-a-guard/preregistration-haiku-set2.json` sha256 `9bf2098d7830c42ef22bb78dbbcb8f6afbd838708f54f5cdd668107a829cc10b`. Frozen: pool k=1, threshold 0.35 copied from `preregistration-v1.json` (E2 arm; 41/42 core rows reach the pool); prompt `concept_select_guard_pc_r1` sha256 `f9e0d776...6f0c`, reply `reading_relations`, picks = relation `same`; gate: 0 false matches over the 70 negatives, core recall >= 70% on {alias, span, fold, typo} = 42 rows (>= 30/42), confidence 0.95; job `d441-haiku-guard-set2`, 122 planned calls, one repair per failed reply, headroom 28 inside `max_calls_per_job` 150 (decision 441); `max_calls_per_day` 350, `max_calls_per_key_per_day` 350 (not enforced), `max_api_errors` 20, `sdk_max_retries` 0, 3 consecutive failures stop the run, thinking disabled, `max_output_tokens` 8192, model `claude-haiku-5-5`, role `concept_card` only (no arm window), USD guard on with a `'2026-10'` credit key only (a run in another month needs that month's key). Not done: the free Qwen 2B run on set2 for `claude-report --base-selections-dir`, a reviewer pass, every Claude call.

### Progress after the PM's second message (2026-10-22)

PM: worktree profile copy removed; the two finished v1 route-A harness profiles are backed up under root `.tmp/pm-state/backups/local-profiles-20261022-sweeps/` and removed from `configs/evaluation/`; `configs/claude-vlm.local.yaml` stays. Orders: free Qwen 2B pass on set2 from the root for `--base-selections-dir`; never change the frozen pre-registration (sha `9bf2098d...c10b`), STOP and say so if a frozen value must change; finish this file; STOP before any Claude call.
Qwen pass: the Qwen profile is needed under `configs/` (the loader refuses other directories) and its bytes are bound by the base pre-registration (`inputs.vlm_profile_sha256` `fdf8d55e...5204`), so I restored it byte-identical from the PM backup (sha verified equal) to root `configs/evaluation/r3-concept-route-a-vlm.local.yaml`; it carries `vision.max_output_tokens: 512` and so breaks `test_token_limit_config` again until the PM removes it after the run (the backup is untouched). Command: `select` against the BASE pre-registration `bc474b56...d238`, output `runs/retrieval-eval/reports/concept-route-a-guard-set2/select-qwen/`, run id `guard-set2-qwen`, chunk 40, cool-down 3 s, call timeout 60 s (as the v1 iterations).

Qwen pass result (done; 122 calls = the planned 122, 0 failed, 8 no-pool, 11 s startup; llama-server stopped, GPU 0 MiB; report-only, scored with the base pre-registration): verdict FAIL for Qwen 2B, as a local arm it is not the gate arm. 17/70 false matches (hypernym 7/30, sibling 1/24, easy 2/8, truncated 7/8); core recall 34/42 = 81.0% (alias 11/14, span 11/14, fold 7/8, typo 5/6; xling 6/10, article 8/8). This did not show that a frozen value must change: the frozen gate is the Haiku bar, Qwen was run only to give `claude-report --base-selections-dir` its input. Observation for the reviewer, not a change: Qwen falsely matches 7 of the 8 truncated negatives on set2, so truncation is the class to read first in the Haiku result. Evidence: root `runs/retrieval-eval/reports/concept-route-a-guard-set2/select-qwen/` (`selections.jsonl`, `manifest.json`) and `.../report-qwen/report.json`.

Restored Qwen profile: root `configs/evaluation/r3-concept-route-a-vlm.local.yaml` stays in place until the PM removes it again (512 output tokens break the token sweep; the PM backup is untouched). The Haiku `claude-report` run does not need it.

## Haiku run result (2026-10-22, PAID GO under decision 441, job `d441-haiku-guard-set2`)

Pre-call checks passed: rolling-24 h consumed or held + 150 <= 350, profile sha equal to the pre-registered `a15226fd...7460`. Commands: `claude-select` (pre-registration `9bf2098d...c10b`, output `runs/retrieval-eval/reports/concept-route-a-guard-set2/select-haiku/`), then `claude-report --base-selections-dir .../select-qwen` (output `.../report-haiku/report.json`). One job, one run: no rerun, no cap raised, no frozen value changed, no stop.

**Experimental arm (decision 440):** Haiku 5.5 with the guard prompt `concept_select_guard_pc_r1` is a labelled cloud arm. Its numbers are never Qwen 2B evidence and say nothing about the 8 GB default.

**Verdict: FAIL** against the frozen gate, by `false_matches_above_bar` only. Core recall passes.

| Gate item | Frozen bar | Result |
|---|---|---|
| False matches over 70 negatives | 0 | 2/70 = 2.86% (CP 95% 0.51%-8.72%) |
| Core recall {alias, span, fold, typo} | >= 70% (>= 30/42) | 34/42 = 81.0% (CP 68.2%-90.2%) |
| Failed calls | 0 | 0 |

False matches by class: `neg_truncated` 2/8, `neg_hard_hypernym` 0/30, `neg_hard_sibling` 0/24, `neg_easy` 0/8. The guard removed the hypernym class (Qwen 7/30 on the same set) but not truncation.
The two false matches (model reading, both relation `same`):
- `s2-128` query `hòn trống` picked `Hòn Trống Mái`: the model called the query "a shortened form of the entry name".
- `s2-129` query `áo tứ` picked `Áo tứ thân`: the model called it "a short, incomplete form ... written without the final word thân".
Both are the truncated-name case: the model accepts the truncation as the same entity, so the guard (which checks the hypernym relation) does not target it. Qwen also false-matched both rows (and 5 more truncated rows).

Recall by class, Haiku (Qwen in brackets): alias 10/14 (11/14), span 13/14 (11/14), fold 6/8 (7/8), typo 5/6 (5/6); outside the gate: xling 8/10 (6/10), article 8/8 (8/8). Misses are all `miss` (no pick), 0 wrong picks; fold and xling each contain one row whose gold is not in the pool (`gold_not_in_pool` 1).

Calls, repairs, cost: 122 calls = the planned 122 (8 no-pool rows made no call), 122 parsed, 0 repairs, 0 failed, 0 API errors; ledger remaining of the key ceiling 228 of 350. USD settled 0.016466 (month to date 0.452176 of the 100.0 credit key `'2026-10'`; today 0.062988). Latency per call p50 1.78 s, p95 2.79 s, max 7.16 s, wall 231.8 s in total (Qwen on the same rows: p50 0.52 s); this is cloud call time, not the H200 budget.

Side table (indirect: the sets and the prompts differ, v1 was the tuning set and set2 is frozen and untuned; two arms with different n, so no claim that one prompt is better):

| Arm | Set | False matches | By class | Core recall |
|---|---|---|---|---|
| Haiku, prompt v01 | v1 | 1/86 (1.16%) | hypernym 1/24, sibling 0/40, easy 0/20, truncated 0/2 | 53/63 = 84.1% (core classes of v1 incl. alias 12/21) |
| Haiku, guard Pc r1 | set2 | 2/70 (2.86%) | hypernym 0/30, sibling 0/24, easy 0/8, truncated 2/8 | 34/42 = 81.0% |
| Qwen 2B, guard Pc r1 | set2 | 17/70 (24.3%) | hypernym 7/30, sibling 1/24, easy 2/8, truncated 7/8 | 34/42 = 81.0% |
| Qwen 2B, v01 | v1 | 46/86 | hypernym 22/24, sibling 18/40, easy 4/20, truncated 2/2 | n/a here |
| Qwen 2B, guard Pc r1 | v1 | 28/86 (6/24 hypernym) | see the iteration table above | see above |

Reading: the guard cut Haiku's one v1 hypernym false match to 0/30 on set2 and cut Qwen's hypernym rate from 22/24 (v01, v1) to 7/30 (guard, set2); it did not fix truncated names. The truncated class had only 2 rows in v1 and 8 in set2, so the v1 baseline did not expose it. At 0/70 the bar would bound the true rate at about 4.2% (one-sided 95%); with 2/70 it is a clear miss of the frozen bar, and nothing in this run may be re-scored, re-cut or re-run under a new id.

Reviewer P3 notes (guard-prereg-gemini.md) did not affect the run; none changed a frozen value.

### Files the reviewer must read (all paths from the root; nothing here is secret)

1. Harness diff: `git diff 0ba51df8 bcd786c3 -- scripts/retrieval_eval tests/unit/test_retrieval_eval_concept_route.py tests/unit/test_retrieval_eval_concept_route_claude.py tests/unit/test_retrieval_eval_concept_route_guard.py`. Since `bcd786c3` the same paths are unchanged (`git diff bcd786c3 HEAD` on them is empty at `e04eb46b`). Files: `scripts/retrieval_eval/concept_route.py` (gate classes pre-registered, `load_strict_reply`), `concept_route_prompts.py` (new: registry, parser, `resolve_prompt`), `concept_route_cli.py` (`preregister-fixed-pool`, `_load_vlm_profile`, relations stored), `concept_route_claude.py` (prompt resolved from the pre-registration, `claude-select` binding).
2. Pre-registration chain: `evaluation-data/r3-concept-route-a-guard/preregistration-haiku-set2.json` (sha256 `9bf2098d7830c42ef22bb78dbbcb8f6afbd838708f54f5cdd668107a829cc10b`), its base `preregistration-base-set2.json` (sha256 `bc474b56a1e44d350434c3c47177ca216697e04f739fc341057f17be8d89d238`), the pool source `evaluation-data/r3-concept-route-a/preregistration-v1.json` (sha256 `b7c4b15f...883c`) and the v1 Haiku `preregistration-haiku-v1.json` for the comparison; set2 inputs `evaluation-data/r3-concept-route-a-set2/queryset-set2.csv`, the two header-only CSVs in `evaluation-data/r3-concept-route-a-guard/`, `evaluation-data/r3-concept-route-a/concept-texts-v1.csv`.
3. Booking profile values (read the file; the credential path is only a path): root `configs/evaluation/r3-route-a-guard-haiku.local.yaml`: `claude.max_output_tokens` 8192, `thinking_mode` disabled, `sdk_max_retries` 0, `escalation.roles.concept_card` the only enabled role, `triggers.per_request.repair_attempts` 1, `budget` job 150 / day 350 / key 350 / api errors 20, `usd` guard on with the `'2026-10'` credit only, `primary_vlm_arm` all null, ledger `./runs/claude-provider/call-ledger.sqlite3`, `verification` qwen with `claude.roles.verification.enabled` false. At the paid go the day-cap check counts every escalation call of the rolling 24 h in that ledger (196 earlier calls plus 150 must stay inside 350), so re-count at that time.
4. Pool evidence: root `runs/retrieval-eval/reports/concept-route-a-guard-set2/restore/` (`restorations.jsonl`, `manifest.json`), `embed/` (`texts.jsonl`, `manifest.json`: identities equal v1's), `pool/` (`rankings.jsonl`, `report.json`, `manifest.json`); 41/42 core rows reach the pool at k=1, t=0.35.
5. Qwen evidence: `select-qwen/` and `report-qwen/report.json` (above); the guard choice evidence on v1 (three Qwen runs): worktree `.tmp/r3-route-a-guard/reports/{pa,pb,pc}-r1/` and the table in this file.
6. This file (`tasks/R3_ROUTE_A_GUARD_TASK.md`): choice rule written before the runs, results table, caveats, set2 peek disclosure (2 rows).

## PM answers applied (2026-10-22)

Q1: paid run from the canonical root after the batch-1 merge into `r3-batch-20261011`; profile `max_calls_per_day` 350 (196 earlier + 150 + 4 spare), `max_calls_per_job` 150 binding, USD guard on, no clean-24 h wait. Q2: prompt registry (v01 byte-identical) and fixed pool approved. Q3: pre-register BOTH parsings ("same" only; "same + narrower") and choose on v1 with Qwen 2B by the same eligibility rule; freeze one before the Haiku call; set2 never decides it. Q4: rule accepted; Qwen preferences may not transfer to Haiku; if designs do not separate, pick (c) by reasoning and record why. Q5: no pre-mortem; after the freeze and BEFORE call 1 stop and tell the PM; one reviewer checks pre-registration, profile and harness diff first. Scope while QA runs: `scripts/retrieval_eval/`, its tests, `evaluation-data/r3-concept-route-a-guard/`, this file. Qwen 2B only on GPU, one heavy model, `nvidia-smi` first, stop the llama-server after.

## Choice rule for the guard (written before the first Qwen run, 2026-10-22)

Runs: local Qwen 2B on v1 (172 frozen + context + window items, pool k=1 t=0.35 copied from `preregistration-v1.json`, `max_reason_characters` 300, `local_attempts` 2, as v1), in a scratch project root under `.tmp/r3-route-a-guard/root/` (copies of the Qwen artifacts, profile, v1 data and v1 restoration/pool runs; the worktree has no `models/` and `inside()` refuses junctions). Each candidate prompt is scored under each parsing (`same` only; `same+narrower`) from the same stored relations. Control = v01 as recorded in v1 (46/86 false matches, 22/24 hypernym, core 55/63). Eligible = zero failed calls and core recall on the 63 v1 rows >= 80% (>= 51). Choose among eligible (prompt, parsing) pairs: fewest false matches on `neg_hard_hypernym`, then fewest total, then higher core, then the simpler prompt (Pa < Pb < Pc), then `same`. "Separate" = the best pair beats the next-best prompt by >= 3 hypernym false matches; if not, Pc is chosen by reasoning (reading before comparison, relation per candidate) and the reason is recorded. At most 3 revisions per prompt (`_r2`, `_r3`), each logged with its sha256; a revision is made only after a result and only for a stated defect. Qwen 2B preferences may not transfer to Haiku (v1: Haiku already made 1/24 hypernym false matches with v01 where Qwen made 22/24).

## Guard iteration results (local Qwen 2B on v1, 2026-10-22; set2 not touched)

Each row is one 196-call run, 0 failed calls (the v1 run had 7 no-pool items, as here). Positives are the 63 v1 core rows; FM = false matches on the 86 v1 negatives. Revisions made: none (`_r1` of each prompt only). Setup note: a standalone `service_profile: vlm` profile cannot be re-derived by `role_settings` from a JSON dump of its settings (the `execution` placeholder tuple dumps as a list, so the section stops reading as unset; same code on `r3-batch-20261011`); the harness now binds the profile's own source JSON (`_load_vlm_profile`), `src` unchanged. A src fix is the PM's call.

| Prompt (sha256) | Parsing | Core /63 | FM hypernym /24 | FM total /86 | Eligible |
|---|---|---|---|---|---|
| v01 control (`3b6976...00ec`, v1 recorded) | picks | 55 | 22 | 46 | n/a |
| Pa r1 (`11b3a3...64c4`) | picks | 31 | 16 | 33 | no (core < 51) |
| Pb r1 (`d6ec56...22be`) | same | 51 | 11 | 21 | yes |
| Pb r1 | same+narrower | 51 | 13 | 48 | yes |
| Pc r1 (`f9e0d7...6f0c`) | same | 51 | 6 | 28 | yes |
| Pc r1 | same+narrower | 52 | 6 | 36 | yes |

Pc r1 full sha256 `f9e0d77664933467b515e638baf7ba630520274bcabc11f734bde644c2ee6f0c` (contract `0f43fa7347b2ff61843edc2e8ad077a307550cdb597ffe7780f4309883ea91b8`).

Choice by the rule above: fewest hypernym FM among eligible = Pc (6); the best prompt beats the next-best prompt (Pb, 11) by 5 >= 3, so the designs separate and no by-reasoning pick is needed. Tie inside Pc (6 and 6): fewer total FM -> `same` (28 vs 36). "Same + narrower" adds only siblings falsely accepted on Qwen (+8) and 1 core row, so it is not chosen. Frozen: `concept_select_guard_pc_r1` with pick relations `same`. Caveats: (1) Qwen 2B still makes 6 hypernym and 28 total false matches with the chosen guard, so this guard is not shown to be sufficient for Qwen; the set2 run is Haiku only. (2) Qwen preferences may not transfer to Haiku (v01 already gave Haiku 1/24 where Qwen gave 22/24). (3) Pc `same` core is 51/63 = 81%, at the eligibility floor; Qwen recall on alias is 14/21. (4) The v1 set was tuned on by this loop (3 prompts x 2 parsings, one round), a tuning set, not evidence.

## Steps

1. Harness (CPU), done in the worktree: `concept_route.py` (gate classes are a pre-registered argument via `validate_gate_classes` and `gate_items`, `GATE_CLASSES` removed; `load_strict_reply` shared); new `concept_route_prompts.py` (registry: v01 unchanged, guard candidates `concept_select_guard_pa_r1` picks reply, `_pb_r1` relations + reason, `_pc_r1` reading + relations; the parser derives picks from the pre-registered relation set, never a model pick); `concept_route_cli.py` (`--gate-classes`, `--prompt-id`, `--pick-relations`, `--set-notice` required; new `preregister-fixed-pool` reads k and t from an earlier pre-registration; records keep `relations`); `concept_route_claude.py` (resolves the prompt from the pre-registration; set notice no longer hard-wired). Tests: the two existing files updated, new `test_retrieval_eval_concept_route_guard.py`.

2. Set2 inputs (CPU, done): `evaluation-data/r3-concept-route-a-guard/context-queries-set2-empty.csv` (header only, LF, sha256 `f5eabeefd59efcd499fa26c76b5d55275a3f488d5f29b87a8c71c3a45592f90e`) and `window-prompts-set2-empty.csv` (header only, LF, sha256 `6312e3baeffb70455bdf74239fdb1c1f2c17ad0f4f1ff42b055fc380c43771ce`); with `queryset-set2.csv` (sha256 `28c19396...cadcc1`, unchanged) and the v1 `concept-texts-v1.csv` they load as exactly 130 items (alias 14, span 14, fold 8, typo 6 = 42 core; hypernym 30, sibling 24, easy 8, truncated 8 = 70 negatives; xling 10, article 8).
3. Booking profile (ignored, done in the worktree; the PM copies it to the canonical root): `configs/evaluation/r3-route-a-guard-haiku.local.yaml`, the v1 Haiku profile with `max_calls_per_job` 150, `max_calls_per_day` 350, `max_calls_per_key_per_day` 350, `concept_card` the only enabled escalation role, `primary_vlm_arm` all null, `repair_attempts` 1, `sdk_max_retries` 0, USD guard on with `monthly_credit_usd` `'2026-10'` only: a run in another month needs that month's key (the amount is the user's). Loads and validates (checked by a scratch script that reads no credential).
4. Harness addition: `_load_vlm_profile` in `concept_route_cli.py` (see the setup note above), test `test_the_vlm_profile_binds_its_own_source_json_for_the_role_resolver` and a root-containment refusal test.
5. Checks on the final bytes: `ruff check` and `ruff format --check` clean on the 7 files; `mypy` (strict, `MYPYPATH=src`) clean on the 4 scripts; 3 test files, 181 passed (`-n 2`, slot limiter).

6. Mutants (10, scratch copy, changed lines only, focused files, `-n 2`): all killed - parser pick set inverted; prompt sha check dropped; contract sha check dropped; duplicate gate classes allowed; unknown gate classes allowed; gate-class filter inverted; bound profile source replaced; YAML source not bound; duplicate JSON key accepted; fixed-pool source sha not checked. Scratch copy deleted.
7. Scratch kept (small, cited): `.tmp/r3-route-a-guard/reports/{pa,pb,pc}-r1/` (selections, manifest, throwaway pre-registration of each Qwen run) and the scripts; the 2.2 GB scratch root and mutant copy are deleted. Nothing is running; GPU at 0 MiB.

## Research evidence (file checks, read-only)

| Question | Finding | Source | Class |
|---|---|---|---|
| What failed in v1? | Haiku: 1 of 86 negatives, `cc120` `nghi lễ` -> `Hầu đồng` (a `neg_hard_hypernym`); reason "a generic term that matches ... a ritual ceremony". Qwen 2B: 22 of 24 hypernyms picked, 46 of 86 overall. The same prompt already says "a broader category ... does not fit". | `tasks/R3_CONCEPT_ROUTE_A_TASK.md` results (lines 243-258) | source-verified |
| Why the existing sentence fails | The pool holds one candidate whose description names the generic word ("a ritual ceremony"); the model reads the query through the candidate and treats "the candidate is a kind of the query" as a match. The direction of the relation is never forced. | same, `cc120` reason; `concept_route.py:56-72` | reasoned (not tested) |
| Pool rule | v1 pre-registration: k=1, threshold 0.35, coverage target 0.9, bar 0 false matches and core recall >= 0.70, `gate_classes` already stored in the pre-registration file. | `evaluation-data/r3-concept-route-a/preregistration-v1.json:5-6,35-40` | source-verified |
| Where the fixed gate lives | `GATE_CLASSES` is read at `concept_route.py:324` (`pool_report`), `:529` (`select_report`) and `concept_route_cli.py:405,430` (`command_preregister`). The report reads the bar from the pre-registration but the class list from the constant. | grep | source-verified |
| What a Haiku call is | `claude-select` books through `claude_stage_client_from_settings(resolved, ledger=ledger)` with a `ClaudeEscalationTicket`; the ledger's `reserve_escalation` checks job cap, day cap (rolling `escalation_window_seconds` = 86400, all jobs), API-error stop and monthly USD. Role `concept_card` has `arm=None`, so no arm window (decision 439/412) is touched. `max_calls_per_key_per_day` is only validated (`>= max_calls_per_day`), not enforced by the ledger. | `claude_call_ledger.py:475-575`; `claude_settings.py:392-400`; v1 ignored profile | source-verified |
| Harness input shape | `claude-select` loads queryset + context + window; every non-empty-pool row costs a call. With v1's context (18) and window (13) files a set2 run would plan up to 161 calls, over 150. | `concept_route.py:204-245`; `concept_route_cli.py:604-640` | source-verified |
| Set2 facts used | 130 rows, 60 positives, 70 negatives (30 `neg_hard_hypernym`), core = alias 14, span 14, fold 8, typo 6 = 42, bar >= 30 of 42 and 0 of 70; budget 130 first calls leave 20 spare inside 150. | `tasks/R3_ROUTE_A_SET2_TASK.md` | source-verified |

## Step 0

### 1. Unknowns and failure modes

1. **Guard strength is untestable on the paid model before the spend.** The rule forbids Haiku calls on v1; Qwen 2B is far weaker (22/24 hypernym false matches), so a guard that works on Qwen is only a proxy for Haiku. A guard may also be a no-op for Haiku (its v1 prompt already had the "broader" sentence).
2. **Recall cost on the core classes.** Margin: with v1 Haiku rates (alias 12/21, span 7/7, fold 14/15, typo 4/5) set2 core expects about 34 of 42, so the bar (30) leaves about 4 rows. A guard that costs more than 4 rows fails the recall bar even if the false matches go to 0.
3. **Pool limit, not guard limit.** With k=1 the guard sees one candidate. Alias rows whose gold is not the top-1 stay misses (6 of 21 in v1); the guard cannot repair them.
4. **Overfitting to v1 and to Qwen.** Choosing among designs on the 172 v1 rows with a 2B model is mild tuning; the number of revisions is capped and logged (section 3).
5. **Evidence binding.** The prompt, its reply schema and the parser must be frozen together: a sha256 over prompt text alone would let the schema change unseen. The pre-registration binds prompt id, prompt sha256, schema sha256 and the parser id.
6. **Rolling-day cap.** The day cap counts every escalation call of the last 24 h on the shared ledger, so the v1 arm's 196 calls (2026-10-21) and any 439 rerun call inside the same 24 h block this job (or are blocked by it). The run needs a clean 24 h.
7. **Wrong ledger.** A run from the worktree root would open an empty `runs/claude-provider/call-ledger.sqlite3` and silently bypass the day cap and the USD guard; the credential is in the canonical `.secrets/` too. The paid run must use the canonical project root.
8. **Reply-format risk.** A new reply shape can raise the parse-failure rate (each failure costs a repair from the 20 spare; a refused repair fails the row and the gate).
9. **Windows/encoding.** New files are LF, UTF-8 without BOM; the pre-registration hash is over LF bytes (existing rule).
10. **Label ambiguity.** "Narrower" (the query is a subtype of the candidate) is a judgement the store has not ruled on (Q3).

### 2. Guard design (model-based, language-neutral, no word lists, no hypernym tables)

Options (a) rule only, (b) two-field reply, (c) both. **Recommendation: (c), as the same prompt with a reply that cannot contradict itself.**

- **Prompt rule (new text, English, no examples from the store, no language-specific words).** The query is read first on its own: "state what the query refers to, as general or as specific as the user wrote it". Then each candidate is compared with that reading by a closed relation: `same` (the query names this candidate, a synonym, alias, translation, misspelling or unaccented form, possibly inside a longer text whose other words are unrelated context), `broader` (the query names a wider category that merely contains the candidate; the candidate is one of several things it could mean), `narrower` (the query names a more specific kind than the candidate), `sibling` (a different member of the same family, or the same name with a different qualifier such as gender, season, branch or material), `unrelated`. Only `same` is a match. The existing sentence about qualifiers, negation, another sense and "only similar" stays inside the definitions.
- **Reply (strict schema, extra keys refused).** `reading` (one short phrase, written before the candidates are compared), then `relations`: an object with exactly one enum value per candidate wire id (required, `additionalProperties: false`), then `reason`. The parser **derives** the picks as the ids whose relation is `same`; there is no separate `picks` field, so a reply cannot say "broader" and still pick. Reply order forces reading before judging, which targets the v1 failure (the model anchored on the candidate's description instead of the query's own level of generality).
- **Why not (a) alone:** v1 already had a prose rule and Haiku/Qwen still crossed it; a rule with no forced decision step is what failed. **Why not (b) alone:** the classification without a definition of `same` and `broader` is under-specified in any language; the definitions are the language-neutral part.
- **How it can hurt recall on the gated classes:**
  - `pos_alias`: aliases are often descriptive paraphrases from the concept's description; a generic-sounding paraphrase can be read as `broader`. v1 Haiku already misses 9 of 21 aliases (0 wrong picks); this is the largest risk and the one the guard cannot separate from a real hypernym without the concept text.
  - `pos_span`: extra scene words can be read as `narrower`; the definition of `same` explicitly allows unrelated context words.
  - `pos_typo`: a misspelling that falls on a distinguishing qualifier word can read as `sibling` or `unrelated`.
  - `pos_fold`: low (the restored guess is in the payload); a garbled restoration can read as `unrelated`.
- **Kept out of scope:** examples inside the prompt, per-language lists, a separate "is hypernym" detector. Version 01 of the prompt and its parser stay byte-identical so v1 results reproduce.

### 3. Choosing the guard without peeking at set2

- **Allowed inputs:** v1 documented errors above, v1 rows, local Qwen 2B (free, GPU, one heavy model at a time, `nvidia-smi` before and after, server stopped after use, chunked with cool-down). **Not used:** Haiku on v1 (user rule), set2 rows (never opened, no counts beyond the PM's task file).
- **Designs tried (each prompt revision recorded with its sha256 and the v1 numbers):** P0 = v01 as is (control; known 46/86 and 55/63); Pa = rule text only; Pb = relations reply with the v01 text; Pc = recommended. Qwen runs reuse the existing v1 restoration and pool artifacts; at most 3 revisions per design, 12 Qwen runs in all; each run is 166 calls at about 0.6 s.
- **Pre-stated choice rule (written before the first run):** eligible = v1 core recall >= 80% (63 rows) and zero failed calls; among eligible designs pick the fewest v1 false matches on the `neg_hard_hypernym` class; ties go to the simpler design (Pa, Pb, Pc). If none is eligible, or no design lowers the Qwen hypernym count below the control, I stop and ask the PM before any paid call.
- **Freeze:** `evaluation-data/r3-route-a-guard/preregistration-haiku-guard-set2.json` (LF) records prompt id, prompt sha256, schema sha256, parser id, set2 sha256 (`28c193...ccadcc1`), pool k=1 and t=0.35 copied from the v1 pre-registration, gate classes, bar, job id, caps, repair rule, profile facts and the iteration table. It is written by `claude-preregister` and its sha256 is quoted in this file BEFORE the first Haiku call; `claude-select` refuses any difference.

### 4. Booking

- **Ledger:** the existing `runs/claude-provider/call-ledger.sqlite3` of the canonical root, through the project client and `reserve_escalation` (the harness path of `claude-select`). New ignored profile `configs/evaluation/r3-route-a-guard-haiku.local.yaml`, derived from the v1 Haiku profile (same Haiku 5.5 id, role `concept_card` enabled, every other role off, thinking off, `sdk_max_retries` 0, `repair_attempts` 1).
- **Caps (profile values):** `max_calls_per_job` 150, `max_calls_per_day` 150, `max_calls_per_key_per_day` 150 (validator needs >= day; the ledger does not enforce it, I use it as the printed ceiling), `max_api_errors` 20, the existing USD guard block (credit key for the run's month; a run in November needs a `2026-11` credit entry).
- **Job id:** `d441-haiku-guard-set2` (call ids `d441-haiku-guard-set2.<item_id>.<attempt>`). **Window:** no `primary_vlm_arm` (null), so decision 439's window and the 412 window are not touched. Planned calls = set2 rows with a non-empty pool (at most 130), so at least 20 repairs fit; one repair per failed reply, first calls then repairs in item order (existing rule); a refused repair fails the row.
- **Preconditions the run checks (existing):** no prior rows for the job, `consumed_or_held_24h + planned <= 150`, source rights allow `cloud_vlm`. I run nothing paid until the PM has approved the frozen pre-registration and the clean 24 h window.

### 5. Harness change (CPU only, with tests)

1. `gate_classes` becomes a pre-registered parameter: new required `--gate-classes` for `preregister`; stored in `pass_bar.gate_classes` (already a key); `pool_report` and `select_report` take it from the pre-registration; `GATE_CLASSES` is kept only as the documented v1 value used by tests of reproducibility. Refusals: empty list, duplicate, an unknown class, a negative class. v1 pre-registration files still load and score identically (test on a v1-shaped fixture).
2. Prompt registry: `{prompt_id: (system text, schema builder, parser)}`; v01 unchanged; v02 (guard) added; `prompt_id` read from the pre-registration; `claude-select` and `select` use the registered prompt and refuse an id the pre-registration does not name. New selection record field `relations` (diagnostics) beside `picks`.
3. Parser for v02: strict (no extra keys, every wire id exactly once, enum only, bounded reading and reason, duplicate keys refused); picks = ids with `same`. Hypothesis property test of the invariant "a pick exists iff its relation is `same`, and any malformed reply is refused".
4. Fixed pool for set2: optional `--fixed-pool-k` and `--fixed-pool-threshold` (both or neither) on `preregister`, so set2 does not re-derive k and t from its own rows (that would tune the pool on the measurement set). When given, the pre-registration records the rule as "fixed from the v1 pre-registration <sha256>". This is one step beyond the brief (Q2).
5. Set2 runs use header-only context and window CSVs (new files under `evaluation-data/r3-route-a-guard/`, sha-bound) so the run holds exactly the 130 set2 items; no code change for that.
6. Tests: parser/schema, prompt registry, gate-class parameter (override and refusal), v1 reproducibility, fixed-pool binding, existing Haiku budget tests unchanged. Mutants (3-10) on the changed lines only, on a scratch copy.

### 6. Report plan (`claude-report` output plus a short note in this file)

- Verdict against the unchanged bar: PASS only with 0 false matches of 70 and core recall >= 30 of 42; any other result is FAIL, recorded as is.
- Per class: alias, span, fold, typo (gate) and xling, article (reported) with recall and a one-sided 95% Clopper-Pearson bound; negatives by class with false matches and bound (0 of 70 bounds the rate at about 4.2%, so a pass is still a small-sample result; stated in the report).
- Every false match and every miss with query, pool entry, relation and reason; failed rows; rows whose gold was not in the pool (pool limit vs guard limit).
- Side table against v1 Haiku (same model, a different set, v01 prompt, different class mix and size): per-class rates side by side, marked as an indirect comparison with no significance claim; no head-to-head test because the sets differ.
- Latency per call and per row (p50, p95, max; cloud time from this host, not H200); ledger counts before and after (dispatched, succeeded, repairs), settled USD and the month-to-date guard; the clean-window statement.

### 7. Questions (ranked; proposed answer in each)

1. **Where and when does the paid run happen?** It must use the canonical project root (existing ledger, `.secrets`, `runs/`), with the merged scripts, and only in a rolling 24 h with no other escalation call (the v1 196 calls and any 439 rerun count against the 150 day cap). Proposed: PM tells me the merge is done and the window is clean; I run `claude-select` once and never from the worktree root.
2. **May I add the fixed-pool option (section 5 item 4)** and the prompt registry beyond "gate classes as a parameter"? Without the first, set2 would re-derive k and t from its own rows. Proposed: yes, both; v1 behaviour and files stay unchanged.
3. **Is `narrower` a non-match?** Proposed: yes, only `same` is a pick (strict; matches the "any pick on a negative is a false match" bar; extra scene words are `same` by definition).
4. **Choice rule on v1 with Qwen (section 3)**: eligibility 80% core recall and the lowest hypernym false matches, stop and ask if no design improves on the control. Proposed: as written; the Qwen numbers are a proxy and are reported as such.
5. **Pre-mortem (decision 130):** this touches spend, evidence binding and a parser. Proposed: PM orders one other-family pre-mortem of the guard prompt and the parser before the freeze, not before Step 0 approval.

### 8. Plan and finish line

1. (After PM approval and merge notice) harness change, tests, one ruff and mypy run, mutants. 2. Qwen v1 iterations (GPU, one model at a time), table in this file. 3. Freeze prompt: pre-registration written and hashed, sha256 quoted here, PM sign-off. 4. Set2 restore, embed, pool with the frozen pool (GPU, local); stop servers. 5. One `claude-select` run with the new profile and job id. 6. `claude-report`, side table, verdict, cost, latency. 7. Cleanup of `.tmp` scratch; nothing committed.

**Finish line:** `GATE_CLASSES` read only from the pre-registration (v1 files still score the same, tests); prompt v02 frozen by sha256 in a pre-registration written before call 1; one job `d441-haiku-guard-set2` with at most 150 ledger calls and the USD guard intact; report with per-class results, false matches with bounds, gate recall, the indirect v1 side table, latency, cost and a PASS or FAIL verdict recorded truthfully; no process left running; scratch removed.

## Configuration impact

Affected: guard prompt and reply schema (artifact-bound, sha256 in the pre-registration), gate classes (configurable: required CLI argument stored in the pre-registration), pool k and threshold (configurable: copied from the v1 pre-registration), bar and confidence (configurable: required arguments), job id, call caps, repair attempts, API-error stop, USD guard, model id, thinking, tokens, timeouts (all profile or required CLI values, no source default), paths (project-root contained, canonical root for the ledger), device and lifecycle of the local Qwen runs (existing VLM profile: GPU 0, one server, stopped after use). No new runtime service; `src` untouched. Retained literals: relation enum names and the 65,536-byte reply bound (`protocol-bound`), the `concept_card` role and `per_request` trigger (`protocol-bound`, the ledger's vocabulary). Audit rows with override and refusal tests are filled at acceptance.

## Configuration audit

Not applicable until acceptance (rows listed above; each configurable value gets an override test and a refusal test; no `defect` literal expected).

## Next agent

Status: steps (1)-(3) below are DONE (see "Freeze"); remaining are (4) reviewer and (5) the paid `claude-select` (job `d441-haiku-guard-set2`, base for the report = `select-qwen/`), then `claude-report` with `--base-selections-dir runs/retrieval-eval/reports/concept-route-a-guard-set2/select-qwen`, the side table and the verdict. Original plan text follows. Must do (after the PM's go): (1) from the canonical root with the merged harness, run set2 `restore`, `embed`, `pool` with the existing restorer and embedder profiles, over `queryset-set2.csv` plus the two header-only CSVs and `concept-texts-v1.csv` (one heavy model at a time); (2) `preregister-fixed-pool` with `--pool-from evaluation-data/r3-concept-route-a/preregistration-v1.json` (LF sha), `--gate-classes pos_alias,pos_span,pos_fold,pos_typo`, `--max-false-matches 0 --min-core-recall 0.70`, `--prompt-id concept_select_guard_pc_r1 --pick-relations same`, `--set-notice` naming set2 as the frozen untuned set; then `claude-preregister` with job `d441-haiku-guard-set2` and the booking profile; quote both shas here; (3) a free Qwen 2B `select` on set2 with the same frozen pre-registration for `--base-selections-dir` of `claude-report`; (4) STOP and tell the PM; one reviewer checks pre-registration, profile and harness diff; (5) only after the PM's go: `claude-select`, `claude-report`, side table against v1 Haiku, verdict. Must not repeat: B1, E1/E2 on v1, the v1 Qwen and Haiku selections, the v1 Haiku job (`d439-haiku-select-k1`, single use), set2 construction, the guard iteration (done above; no revision was needed).

PM attention: (a) the standalone `service_profile: vlm` round-trip defect in `role_settings` (above) is worked around in the harness only; a src fix is yours to schedule. (b) The USD guard needs a `monthly_credit_usd` key for the run's month. (c) Pc `same` on Qwen still has 6 hypernym and 28 total false matches on v1; whether it is enough for Haiku is exactly what the set2 run measures.

## not_run

Nothing from the paid phase: `claude-select`, `claude-report` and the side table are done (FAIL; see "Haiku run result"). Still not run: a post-run reviewer pass over the result, ruff/mypy/tests (no code changed since `bcd786c3`), any further Claude call (the job id is single use; a truncation fix needs a new user decision and a new pre-registration); the reviewer pass before the call; the decision-130 pre-mortem (not wanted, PM answer 5); commit. Done since the first stop: set2 restore, embed, pool, both pre-registrations, the Qwen pass and its report (above). Prompt revisions `_r2`, `_r3`: not needed.
