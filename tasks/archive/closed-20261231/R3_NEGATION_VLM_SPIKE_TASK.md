> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NEGATION-VLM-SPIKE: can a VLM judge negation for retrieved concepts in any language?

R-IDs: R-261 (at most one false pass, messy-input drop, cultural accuracy). Decisions 358, 359, 365, 403, 404, 406.

## User words

- "Tại user dùng nhiều thứ tiếng có phải mỗi tiếng việt hay anh đâu tui có mention này nhiều rùi ý"
- "cách rule base của bạn chỉ giải quyết 1 số case cụ thể nhưng lại làm sai case khác"
- "Tui nghĩ option A nha tốt nhất bại chạy thử với haiku xem ok ko nha. Tui cho bạn gọi tối đa 6 lần ko tính fail nha"

## Goal

A feasibility spike, not product code. Given a user prompt in any language and the list of concepts that retrieval found (id plus display name), the model returns, for each concept, `wanted`, `excluded` or `unclear`, with a short reason. Measure this on a multilingual negation set with Haiku 5.5, using at most 6 successful calls.

## Done looks like

- A labelled case set under `data/negation_vlm_spike/` (JSONL; test-only, no private images) of about 60-80 cases:
  - Languages: Vietnamese marked and unmarked or messy, English, Japanese, Chinese, Korean, Thai, French, Spanish, plus mixed-language prompts.
  - Negation forms: plain negation, slang (`đéo`, `hông`, `ko`), removal verbs, `instead of` / `thay vì` replacement, `without`, `except`, spaced or split letters, and double negation.
  - Controls without negation that look like negation: `Cho bé cầm một tô phở`, `cà chua`, `chân dung`, `bức tranh`, `không gian`, `nốt nhạc`, `not only ... but also`.
  - The Gemini `concept-src-g` F1-F3 inputs and the R3-CONCEPT-SRC-FIX reproduction inputs.
  - Gold labels are written before any call and frozen by a sha256 recorded in this file.
- A script `scripts/negation_vlm_spike.py` that:
  - uses the project Claude client (`claude_client.py`), with the model, call cap and timeouts from a profile or CLI value;
  - hard-stops after 6 successful calls (failed calls are counted and reported separately);
  - batches cases per call with a strict JSON output schema;
  - writes the raw responses and scores under `runs/negation-vlm-spike/<run-id>/`.
- A report with:
  - accuracy per language and form;
  - false wanted, meaning an excluded concept marked `wanted`. This is the false-pass risk and the key number;
  - false excluded (recall loss);
  - `unclear` counts;
  - tokens, latency and cost per call;
  - the batch-versus-one-job format caveat;
  - a recommendation for the merged VLM step prompt and for the local Qwen route.

## Progress

(implementer writes plan and report below)

## Plan (spike, head 31ccc90a)

Status: Step 1 done, **no paid call made** (0 of 6). Waiting for the PM go. Research evidence: the Claude client, escalation budget and ledger code were read in the worktree (`claude_client.py` `ClaudeStageClient.prepare/complete`, `claude_settings.py`, `claude_call_ledger.py`, `scripts/retrieval_eval/build_concept_cards.py` as the precedent for a standalone paid runner); SDK pinned 1.12.1 equals the installed one; no `ANTHROPIC_*` variable is set; `image_correction` imports from the worktree `src`.

### Files (all untracked or new; nothing committed)

| File | Purpose |
|---|---|
| `data/negation_vlm_spike/cases.jsonl` | 79 cases, gold labels, **sha256 `54b2f2c94d8c03768b6a77349ba827f8dd64bcb15f7c6a00ee20a68bb269c3cf`** (frozen; `data/` is git-ignored, decision 340) |
| `prompts/negation_vlm_spike_system.txt` | English system prompt, sha256 `0ffe7f9d6d01ae2b40e4eda8bbd2471b5761a48ec60b2e1e97fccfdfb6effaf0` |
| `scripts/negation_vlm_spike.py` | `plan`, `preflight` (offline), `dry-run` (labelled double), `run` (paid) |
| `configs/evaluation/r3-negation-vlm-spike.example.yaml` | spike profile: every value required, no source default |
| `configs/evaluation/r3-negation-vlm-spike-runtime.local.yaml` | ignored runtime profile (copy of `claude-vlm.example.yaml`), see question 1 |
| `tests/unit/test_negation_vlm_spike.py` | 47 CPU tests with the double |

### Case set

- 79 cases, 175 concepts: gold 111 `wanted`, 58 `excluded`, 6 `unclear`. The false-wanted denominator is 58.
- Languages (cases): vi 16, vi_messy 13 (unmarked, slang, spaced), en 12, zh 8, ja 7, fr 5, ko 5, mixed 5, es 4, th 4.
- Forms (cases): plain 23, control 13, replace 10, slang 6, without 6, removal 5, except 5, double 3, spaced 2, unclear 6.
- Controls with no negation: `Cho bé cầm một tô phở`, `cà chua`, `Không gian phòng khách`, `nốt nhạc`, `Bức tranh sơn dầu`, `not only … but also`, `不仅有花，还有蝴蝶`, `切ない表情`, `안경 쓴 남자와 안내판`, `ไม้ดอกในสวน`, `nonchalant`, `nopal`, `knot`, `Notre-Dame`.
- Gold is what a native reader means. The 6 `unclear` golds (`vi18`, `en13`, `ja07`, `zh08`, `ko05`, `fr06`) are "either way is fine" prompts and are scored separately.
- Prompt text is what a user would type: no hints, no tags. The user message holds only `case_id`, `prompt` and the concepts (`concept_id`, English `name`); gold, language and form never leave the script (test-covered).
- **Limitation:** the original Gemini `concept-src-g` F1-F3 strings are not in the worktree (STATUS names the classes only). I rebuilt the classes: letter-spaced Vietnamese (`vm09`, `vm11`), `hong`/`deo` slang with missing diacritics (`vm03`, `vm04`, `vm14`), an unmarked negator inside a marked prompt (`vm13`), unmarked all-ASCII (`vm01`, `vm02`).

### Prompt, schema and format

- System prompt: judge intent per concept as `wanted` / `excluded` / `unclear`, any language, slang, misspelling, missing diacritics, split letters; use `unclear` only when a native reader cannot tell or the prompt never mentions the concept; read the whole sentence, never single words or letter patterns; judge each concept separately. It names no example word.
- Reply schema (strict, closed enum): `{cases:[{case_id, concepts:[{concept_id, reason, verdict}]}]}`; `reason` comes before `verdict`, so the model writes its basis first (a possible gain over a verdict-only step; reported as a caveat). The local validator refuses any missing, extra, repeated or unknown id, any verdict outside the enum, an empty reason and one longer than 160 characters (13 malformed-reply tests).
- Settings come from the runtime profile as committed: `claude-haiku-5-5`, adaptive thinking (omitted display), `max_output_tokens` 8192, `sdk_max_retries` 0, `json_schema` response format.

### Batching plan (5 calls plus 1 spare)

Cases are sorted by language and dealt round-robin, then shuffled with seed 20261016, so every call mixes the languages and no language rides on one call.

| Call | Cases | Concepts | Gold w / e / u | Languages (cases) |
|---|---|---|---|---|
| 0 | 16 | 33 | 24 / 8 / 1 | en 3, vi 3, vi_messy 3, es, fr, ja, ko, mixed, th, zh |
| 1 | 16 | 36 | 22 / 12 / 2 | en 3, vi 3, vi_messy 2, ja 2, zh 2, fr, ko, mixed, th |
| 2 | 16 | 34 | 20 / 12 / 2 | vi 4, en 2, vi_messy 2, ja 2, zh 2, es, fr, ko, mixed |
| 3 | 16 | 39 | 24 / 14 / 1 | vi 3, vi_messy 3, en 2, zh 2, es, fr, ja, ko, mixed, th |
| 4 | 15 | 33 | 21 / 12 / 0 | vi 3, vi_messy 3, en 2, es, fr, ja, ko, mixed, th, zh |
| spare | one of the above | | | only to re-run a billed-but-unusable call, or see question 3 |

Estimated size: input about 3k tokens per call (the client's conservative upper bound is 5.7k to 6.3k), output about 1k to 2k. At the profile prices (input 0.1, output 0.5 USD per Mtok) one call costs well under 0.01 USD (reservation worst case about 0.005); six calls stay under 0.05 USD. These are estimates; the real tokens and cost are recorded per call after the run.

### Run rules (`scripts/negation_vlm_spike.py run`)

- Needs `--run-id` and `--confirm-paid-calls 6` (equal to the profile cap), refuses otherwise before any client is built.
- Billed call = the ledger settles it `succeeded` (any returned HTTP 200). It counts toward the cap of 6 even if the reply is unusable, and is not retried inside the run.
- A call with no response or an API error is a failure: not counted, retried on the same batch; 3 failures in a row stop the run. All failures are reported in `attempts.jsonl`.
- Two caps hold: the script cap (6) and the dedicated spike ledger (`max_calls_per_day: 6`, `max_calls_per_job: 1`, USD guard on).
- The run refuses to start if the run log and the ledger disagree on billed calls.
- Output under `runs/negation-vlm-spike/<run-id>/`: `responses/` (raw reply text per batch), `attempts.jsonl` (tokens, seconds, USD, request id), `scores.json`.

### Dry run (labelled double, no network, real frozen case set)

| Scenario | Result |
|---|---|
| oracle | 5 calls, 5 billed, 175/175 scored, accuracy 1.0, false wanted 0/58 |
| wrong (every excluded answered wanted) | false wanted 58/58, accuracy 0.657 (111/169) |
| flaky (2 failures, then ok) | 7 attempts, 5 billed, 2 failures not counted, all 5 batches scored |
| outage | stops after 3 consecutive failures, 0 billed, 175 concepts missing |
| unusable (HTTP 200, one case missing) | counted as billed (5), batch 0 left unscored (33 missing), not retried |
| overcap (8 batches, cap 6) | 6 billed, stops with "billed-call cap reached", 41 concepts missing |

`preflight` (offline, no credential read) loaded the runtime profile and the client's own `prepare` accepted all 5 requests (input upper bounds 5902, 6103, 5921, 6284, 5730 tokens). The live adapter (`build_live_caller`) has therefore run only up to `prepare`; its `complete` path is exercised for the first time by the paid run.

### Questions for the PM (at most 5)

1. **Role and label.** There is no negation role. I use the existing escalation role `verification` with label `per_request`, a spike-only ledger (`runs/negation-vlm-spike/call-ledger.sqlite3`) and the ignored local runtime profile, so no source change. A new role would be a source change outside a spike. Recommend: as is.
2. **Cap meaning.** A returned HTTP 200 counts toward the 6 even if the reply is unusable; no-response and API errors do not count and are retried. This is the conservative reading of "failed calls are not counted". OK?
3. **The spare sixth call.** If all five calls are usable, may I re-run the batch with the most false-wanted answers once (same cases, same order), to measure answer stability? Recommend yes; otherwise it stays unused.
4. **Credential.** The runtime profile points to `./.secrets/claude.api-key` under the worktree root. I did not touch `.secrets/`, so I cannot say whether it resolves there. Please confirm it does (or give the path to use). The spike ledger is separate from the 8 GB host's 15-per-day share, but the 6 calls still count against the key's 25-per-day cap (decision 312c). OK?
PM go received (answers: 1 as is; 2 HTTP 200 is billed; 3 spare = stability re-run of the worst batch; 4 key is in the main root's `.secrets/`; 5 track the set at integration, add the 13 strings).

### Re-freeze before the first call (supersedes the hash and counts above)

- Added 13 cases `vf01`-`vf13` (the Gemini F1-F3 strings and the R3-CONCEPT-SRC-FIX reproduction strings, verbatim). Gold by native reading: `vf03` (`cha có khăn đóng`: `chả`/`chưa` typo or "father"), `vf07` (`b ớ t hành`: "less onion", not none) and `vf10` (`chua hành`: sour or "not yet") have gold `unclear` for the ambiguous concept, scored separately.
- **New `cases.jsonl` sha256 `27eb700740e0d4d44c10d2cb15aef299e95ac681d98cfc2a66475f418143af86`** (92 cases, 202 concepts: 127 wanted, 66 excluded, 9 unclear). Prompt sha256 unchanged (`0ffe7f9d…faf0`). The profile carries the new hash.
- Batches (still 5 + 1 spare): 19/19/18/18/18 cases, 40/44/38/39/41 concepts, excluded 10/15/13/13/15. Offline preflight: the client accepts all 5 (input upper bounds 6603, 6935, 6354, 6483, 6551).
- 49 CPU tests pass (added fatal-stop and compare tests).
- Credential (answer 4): the loader (`secrets.py:119`) refuses absolute paths and requires `.secrets/<name>` under its root, so a main-root absolute path in the profile cannot work. I did not need the cwd fallback: `claude_stage_client_from_settings` already takes a `secret_loader`, and the script builds `SecretLoader(ProjectPaths(<main root>))` from `--credential-root`. Profiles, ledger, outputs and imports stay in the worktree. The key is read only by the project loader at call time; a load failure is a fatal stop before any spend.

5. **Case set storage.** `data/` is ignored, so the case set is not tracked; the sha256 above is the freeze and the unit tests use a synthetic set. Track it with `git add -f` at integration, or keep it local? Also, if you hold the original Gemini F1-F3 strings, send them now: replacing cases changes the hash, which I would re-freeze before the go.

## Report (live run, Haiku 5.5, 2026-10-16)

### Result

Haiku 5.5 judged all 193 determinate concepts correctly, with **no false `wanted` on an excluded concept (0 of 66)**. On this set the approach is feasible. The set is a feasibility check, not a pass of R-261 (see caveats).

| Metric | Value |
|---|---|
| **False `wanted` on an excluded concept (key number)** | **0 / 66** (95% Wilson upper bound 5.5%) |
| False `excluded` on a wanted concept (recall loss) | 0 / 127 |
| `unclear` on a determinate concept | 0 / 193 |
| Accuracy on determinate concepts (gold wanted/excluded) | 193 / 193 |
| Gold `unclear` (9, scored separately) | 8 answered `unclear`, 1 answered `wanted` (`vf03` `cha có khăn đóng`: the model read "has a turban", my gold said ambiguous typo) |
| Stability (spare call: batch 1 re-run, same cases and order) | 44 / 44 identical verdicts, including its 3 gold-`unclear` concepts |

By language (determinate concepts correct / excluded concepts, false `wanted` always 0): vi 41/41 (12), vi_messy 42/42 (19), en 26/26 (8), zh 17/17 (5), ja 14/14 (5), fr 11/11 (3), ko 11/11 (3), mixed 12/12 (5), es 10/10 (3), th 9/9 (3).
By form: plain 61/61 (25), control 31/31 (0 excluded), replace 25/25 (11), slang 18/18 (9), without 14/14 (6), except 11/11 (5), removal 11/11 (6), spaced 8/8 (4), double 4/4, unclear-form cases 10/10 determinate concepts.
All Gemini F1-F3 and R3-CONCEPT-SRC-FIX strings that have a determinate gold were judged correctly: `chua có nón lá` and `chưa có`-style typo (excluded), `cho kèm` (wanted), `hong`/`deo`/`đ é o`/`đéo`/`bo hành` (excluded), `l o a i  b o  chó` (spaced removal, excluded), `thay vì hành thì thêm rau mùi` (onion excluded, cilantro wanted), `Chùa Một Cột, tranh tượng Phật` (control, both wanted). For `chua hành` and `b ớ t hành` the model chose `unclear` with a correct reason (sour or `chừa`; "less, not none").

### Calls (decision 406)

6 billed calls (5 main + 1 spare), **0 failed attempts**, no stop. Model `claude-haiku-5-5`, `response_identity_verified` true on the receipts, adaptive thinking (omitted display), `max_output_tokens` 8192, no SDK retries. Month-to-date spend before 0.000000 USD, after 0.013093 USD (ledger).

| Call | Batch (cases / concepts) | Input tok | Output tok (thinking included) | Latency | Cost (USD, settled) | Billed / usable |
|---|---|---|---|---|---|---|
| 1 | 0 (19 / 40) | 3160 | 3879 | 18.6 s | 0.002256 | yes / yes |
| 2 | 1 (19 / 44) | 3290 | 4028 | 15.4 s | 0.002343 | yes / yes |
| 3 | 2 (18 / 38) | 3036 | 3464 | 13.0 s | 0.002036 | yes / yes |
| 4 | 3 (18 / 39) | 3114 | 3438 | 12.3 s | 0.002030 | yes / yes |
| 5 | 4 (18 / 41) | 3109 | 3652 | 13.8 s | 0.002137 | yes / yes |
| 6 (spare) | 1 again | 3290 | 3926 | 15.6 s | 0.002292 | yes / yes |

Totals: 5 main calls 15709 input, 18461 output, 0.010802 USD; with the spare 19000 input, 22387 output, 0.013093 USD. Latency is wall-clock per call, about 0.3 to 0.4 s per concept at 38 to 44 concepts per call. Raw replies, attempts log, scores and verdicts: `runs/negation-vlm-spike/neg-spike-20261016-a/` (calls 1-5) and `-b/` (spare); ledger and receipts in `runs/negation-vlm-spike/{call-ledger.sqlite3,evidence/}`. The `dry-*` directories there are test-double runs and are not evidence.

### Caveats

- **The set is at ceiling and easy.** 0/66 has a 95% upper bound of 5.5%, and R-261 allows at most one false pass overall. This run cannot show that bound; it shows no weakness on 92 natural prompts across 10 language groups.
- **I wrote the gold**, not a panel of native readers. An LLM and its prompt author can share blind spots; a native-reader audit of the 9 `unclear` and of the Thai, Korean and Japanese cases is the cheapest next check.
- **No distractors.** Every candidate concept is mentioned in its prompt. The real merged step also sees retrieved concepts that the prompt never names (a false retrieval); the prompt tells the model to answer `unclear` there, which this run did not test. No adversarial prompts (negation scope across clauses, "no X but Y" nested, quoted text, jailbreak-style) were included.
- **Batch versus one job.** The 5 calls each held 18-19 prompts and 38-44 concepts; the merged VLM step judges one prompt, usually with 1-4 concepts. Batching can help (shared context, contrast between cases) or hurt (cross-talk); the spare call shows the answers are stable across a repeat, not that they are format-independent. Not measured: a single-job call.
- **Reason before verdict and thinking.** The schema makes the model write a reason first, and adaptive thinking was on; output was 3.4k to 4.0k tokens per call, mostly thinking plus about 40 reasons. A verdict-only reply without thinking is cheaper and faster and may be less accurate. Not measured.
- **Latency does not transfer.** 12 to 19 s per 40-concept call includes thinking and output of 40 reasons. A single-job call with 3 concepts would be shorter; R-261 allows a 40 s H200 full-flow budget, so the cloud route is a test aid (decision 404), not the product path.
- **Gold `unclear` is a judgement.** `vf03` is the only miss in that slice and is a typo whose reading differs between native readers.
- One run per batch (the spare repeats one batch once); no variance estimate beyond that.

### Recommendation

1. **Merged VLM step (decisions 358, 359, 406).** Judge negation per retrieved concept in the merged step with this contract: a closed `wanted` / `excluded` / `unclear` verdict per concept id, an English one-sentence reason, a system prompt that names no word list, and the strict local validator. Keep the frozen rule cue tables as the fail-closed safety net: a concept is dropped when the rules or the VLM say `excluded`, and `unclear` follows the existing unverifiable-never-passes rule. Do not add per-language rules.
2. **Local Qwen3.5-2B route.** Nothing here measures it. Run the same frozen set, the same prompt, schema and validator on the 8 GB GPU through a local caller (`Caller` in the script is the seam: only `build_live_caller` is Claude specific), and decide from false `wanted` and the `unclear` rate. Expect the weakest results on Vietnamese messy text, Thai and spaced letters. Until then no claim for Qwen.
3. **Before relying on the number.** (a) Add a second frozen set: unmentioned retrieved concepts, adversarial scope cases, longer real prompts, and gold from a native-reader audit; (b) test the single-job format with and without thinking; (c) only then set a gate threshold. A task for the PM to schedule, not started.

### Checks and audit

- CPU tests: `tests/unit/test_negation_vlm_spike.py` 49 passed (cap, caller-side failure stop, consecutive-failure reset, billed-unusable, fatal stop, 13 malformed-reply refusals, scoring, batching, hidden gold, case parser, profile missing/invalid values, paid-command refusal, dry-run files, compare). Run through the slot limiter, one worker.
- Lint, run once on the two files: `ruff check` "All checks passed!"; `ruff format --check` "2 files already formatted" (after one `ruff format` rewrite and removing a stale `noqa`); `flake8 --max-line-length=100` no output; `mypy` (strict, `MYPYPATH` = worktree `src`) on the script "Success: no issues found in 1 source file". mypy on the test file: `not_run` (tests are outside the project mypy scope).
- Mutation testing (decision 110): `not_run`, spike script; the cap, stop and refusal tests above are the guard.
- `image_correction` import origin: the worktree `src`. No `ANTHROPIC_*` variable was set. `.secrets/` was never opened, listed or hashed by me; the project `SecretLoader` read the key from the main root at call time.

Configuration audit (one row per value; the script has no default for any):

| Value | Source of truth | Override test | Refusal test | Literal class |
|---|---|---|---|---|
| model id, role, trigger | spike profile + runtime profile | profile accepts other values (`test_a_profile_refuses_any_missing…`) | missing key refused; model mismatch with runtime profile refused in `build_live_caller` (`not_run`: live path) | configurable |
| billed-call cap 6, failure limit 3 | profile `max_billed_calls`, `max_consecutive_failures`; ledger `max_calls_per_day: 6` | cap 6 with 8 batches and with 5 already billed; limit 3 and 5 tests | `0`, string, missing refused | configurable |
| batch count, shuffle seed | profile | batch count 2 and 5 tests, seed 11 vs 12 | `0` and over-count refused | configurable |
| call deadline, reason bound | profile | `max_reason_characters=40` tests | `0.0` refused | configurable |
| case set, prompt, hashes | profile + sha256 | hash-mismatch test | changed file refused | artifact-bound |
| paths (runtime profile, output) | profile | tmp project test | escape from root refused; output must be under `runs/` | configurable |
| credential root | CLI `--credential-root` (default project root) | used in the live run | loader containment rules unchanged; load failure is fatal before spend (`not_run` as a unit test) | configurable |
| `VERDICTS`, `PROFILE_SCHEMA`, `PAID_CONFIRMATION` word, id regexes, `_Z95` | script | n/a | schema-enum test | protocol-bound |
| `DRY_SCENARIOS`, `OracleDouble` | script | n/a | n/a | test-only |

### Handoff labels

- **Current status:** feasibility spike complete. 6 of 6 allowed billed calls used (0 failed), 0.013093 USD. Result is positive on a self-labelled 92-case set. Nothing committed.
- **What was already done:** frozen case set (sha256 `27eb7007…af86`, 92 cases, 202 concepts), prompt, strict schema and validator, spike script with cap and failure stop, profiles, 49 CPU tests, lint, live run `neg-spike-20261016-a` and the stability call `-b`, scores and this report.
- **What the next agent must do:** the PM integrates (`git add -f` the untracked case set, add the files, update docs and the STATUS line, decide on the second-set and Qwen tasks in Recommendation 2 and 3). A new paid call needs a new user go: the dedicated ledger already holds 6 calls in its 24 h window and refuses more.
- **What must not be repeated:** do not re-run the same set against Haiku expecting new information (one call per batch plus the stability repeat is done); do not read the 0/66 as a pass of the R-261 false-pass gate; do not add per-language rules on this evidence; do not use the `dry-*` directories as evidence.
