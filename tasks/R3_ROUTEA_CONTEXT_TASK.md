# R3-ROUTEA-CONTEXT: route A sees the keyword's sentence and spends its cap in score order

Decisions 445 A, 446 A; R-261 (intent, cultural accuracy). Worktree `.tmp/worktrees/r3-routea-context`, branch `r3-routea-context-20261022`, base `78ff1049`. Merged only after run 439 ends.

## Task brief

- **Task name:** R3-ROUTEA-CONTEXT
- **Responsible role:** implementer (dev-large)
- **Model and effort:** Sonnet 5.5 (`claude-sonnet-5-5`); effort not set by the brief (host default).
- **Preloaded skills:** config-audit.
- **Current status:** Step 0 written; waiting for PM "go". No code changed.
- **Header (dec. 336):**
  - Goal: route A classifies each keyword with its own sentence and spends the cap on the best-scored pools; a CPU tool lists run-439 jobs with 0 references.
  - Done check: the test list below passes (CPU, no network, no paid call); the Configuration audit rows pass; the three example behaviours are reproduced by tests.
  - Scope: `generation_concept_selection.py`, `concept_selection_prompts.py`, `concept_selection_schema.py`, `generation_retrieval.py` (span on the keyword), `generation_pipeline_runtime.py` (pass the prompt texts), `config.py` (settings block), overlays, `scripts/r3_e2e/preflight_check.py` (profile view and checks), one new scripts file (rerun list), tests, docs at acceptance.
  - Run limit: CPU only; no GPU, network, paid or knowledge-service calls; run 439 untouched.
  - Trivial: no.
- **What must not be repeated:** nothing here may change run 439's behaviour or bound hashes before it ends (the branch stays unmerged).
- **Ignored evidence paths:** None (run-439 `runs/` data is read by the rerun-list tool only in the PM's later use; tests use synthetic fixtures).

## Step 0

### Research evidence (source-verified, installed code at base `78ff1049`)

| Question | Source | Finding | Class |
|---|---|---|---|
| Does the planner record keyword spans? | `requirement_ledger.py:235` `RequirementSourceSpan` (`start`, `end`, `excerpt`, `excerpt_sha256`); `generation_keywords.py:183` `_located`; `auto_reference_keywords.py:326` | Yes. Every ledger requirement carries exact offsets into the prompt `raw_content`, and `excerpt == raw[start:end]` is verified. The keyword object (`GenerationKeyword`, `generation_references.py:186`) keeps only `ledger_requirement_id`, not the offsets. | source-verified |
| Is there a language-neutral sentence cut? | `prompt_segments.py:77` `segment_prompt`; `_PROSE_BOUNDARY` (`.!?;`, CJK full stops, newlines); JSON/XML/tag leaves | The planner itself fed the model these segments and `generation_negative_scope` already requires every requirement to lie inside one segment. The sentence is the segment holding the keyword's span; no per-language tokenizer. | source-verified |
| Where does the score live? | `concept_pool_contracts.py:93-185` `PoolConceptWire.score` in [-1, 1]; pool sorted descending, all >= `t`; `generation_concept_selection.py:400` copies it to `candidates[].score` | Each pool carries a cosine per concept, descending, bound by `pool_sha256`. A pool's top score is `pool[0].score`. Cosines of different query texts share one embedder but are not calibrated against each other. | source-verified; comparability across keywords is an assumption |
| How does the stage run today? | `generation_concept_selection.py:301-441` | Keywords run in planner order; the cap check (`JOB_CAP`) comes before the pool request, so a capped keyword has no pool recorded. The user text is `{task, query, restored_query, candidates}` with no sentence (`concept_selection_prompts.py:324`). | source-verified |
| Route-A evidence schema and window binding? | `concept_selection_schema.py` (`extra="forbid"`, frozen); `preflight_check.py:1167-1274` compares the record to the profile; `claude_settings.py:172` `ARM_ROLE_WINDOWS` (role 439 only); `generation_concept_selection.py:323-331` (`resumed_job` skip when the job already holds route-A ledger rows) | New record fields must be optional with defaults, or old jobs stop parsing. A rerun under the SAME job id is skipped as `resumed_job`, so reruns need new job ids. Call id stays `escalation_call_id(prefix, job_id, keyword_id)`. | source-verified |
| Is the enhanced prompt's envelope kept? | `generation_pipeline.py:746` `PlanOutcome`; `generation_pipeline_runtime.py:488-507` | No: only `enhanced_prompt_sha256` survives in the keyword set. The span must be copied onto the keyword when it is built (`_candidate_keyword` has the ledger and the matching envelope). | source-verified |
| Does the committed prompt mention a sentence? | `_HEAD` in `concept_selection_prompts.py:66` | No. A `context` field needs a registered new prompt (the old digest `f9e0d776...` stays for old evidence). A new prompt is not measured. | source-verified |

### Unknowns and failure modes

1. Cosines may not rank pools fairly across keywords of different length or specificity (assumption; no calibration data).
2. The new prompt (`concept_select_guard_pc_r2`) is not measured on the tuning set; measuring needs paid calls (not allowed here).
3. Enhanced-source keywords: offsets index the enhanced prompt, so the sentence must come from that prompt; the hash of each source text must match the keyword set's recorded hash.
4. Cutting a long sentence must not split a code point sequence (combining marks, ZWJ) or lose the keyword.
5. Old profiles, jobs and the preflight must stay verifiable; new required keys change profile digests and fixtures.
6. A rerun under an old job id is a `resumed_job` skip; window 439's ceiling (300) plus the +150 of decision 443 is a registry edit outside this task.
7. Fetching all pools first adds up to `max_keywords` pool requests per job (free, but latency inside `stage_seconds`).

### Questions (at most 5, ranked; recommendation first)

1. **Prompt for context.** Add `concept_select_guard_pc_r2` (pc_r1 plus one sentence defining `context`; pinned digest; `r1` stays registered) and ship it in the new overlay. Measure it on the pre-registered set inside the rerun (paid, PM-run). Alternative: keep pc_r1 and add an undefined `context` field (cheaper, but the model is not told what it is). Recommend r2.
2. **Overlays.** Keep `route-a-generation.example.yaml` at today's behaviour (`planner_order`, `none`, pc_r1) plus the new required keys; add `route-a-generation-context.example.yaml` with `score_desc`, `keyword_sentence`, pc_r2 for the rerun. Alternative: flip the single overlay. Recommend two, so run-439 evidence stays reproducible.
3. **Score order scope.** Global `score_desc` over all keywords as decided in 445, tie broken by planner order; or original keywords first and then by score (enhanced keywords are optional extras and could otherwise spend the cap before a mandatory original). Recommend `score_desc` as decided, with the policy a profile value so a tiered policy can be added after the rerun shows the need.
4. **No sentence available** (no offsets, hash mismatch, keyword span longer than the limit): no call, outcome `context_unavailable`, keyword on the cosine path, cap not spent. Alternative: call without the sentence (today's defect). Recommend no call (fail closed).
5. **Pool fetch concurrency.** Add profile value `pool_concurrency` (bounded gather of pool requests; today's value 1 keeps sequential). Recommend yes; the knowledge service accepting concurrent pool requests is an assumption to check.

### Plan

What exists: planner offsets, segments, pool scores, a sequential stage with a cap-before-pool check. Missing: span on the keyword, sentence cut, ranked spend, schema v2, settings, prompt r2, rerun tool.

Steps (each checkable):
1. Settings: four required keys `order_policy`, `context_mode`, `context_max_characters`, `pool_concurrency` in `GenerationConceptSelectionSettings`; every committed profile and overlay gets today's values; missing/invalid refused.
2. Keyword span: `GenerationKeyword` gains `source_start`/`source_end` (default `None`), filled in `_candidate_keyword`; `GenerationKeywordRecord` and bundle hashes unchanged (tests prove byte equality).
3. Sentence cut: pure function `keyword_context(raw, segments, start, end, limit)` in a new leaf module `route_a_context.py`; returns text, offsets, sha256 or a closed failure code. Cut only at segment edges and at code-point boundaries that do not precede a combining mark, ZWJ or variation selector.
4. Prompt r2 and `selection_user_text(..., context=None)`: the `context` key appears only when sent, so context-less payloads stay byte-identical.
5. Stage: fetch all pools first (bounded concurrency), rank (keyword, pool) pairs by `order_policy` (tie: planner order), spend the cap from the top; ranked-out pairs get `job_cap` with their pool recorded; empty/failed pools never spend a call.
6. Record schema v2: `record_version`, `order_policy`, `context_mode`, `context_max_characters`; per keyword `pool_rank`, `rank_score`, `context` (`status`, `source`, `start`, `end`, `characters`, `sha256`, `user_text_sha256`); all optional for v1, all required for v2; new outcome `context_unavailable`. The verifier recomputes the text from the prompt and offsets.
7. Preflight: profile view reads the new keys; checks the record equals the profile and that sent context hashes match the prompt (v2 only; v1 records pass as before).
8. Rerun-list tool `scripts/r3_e2e/list_zero_reference_jobs.py`: read-only over a run directory, prints job id, prompt sha, route-A outcomes and calls for jobs whose `record.retrieval.references` is 0 and which the route-A block shows as capped or unpicked. It makes no call and needs no credential. Notes that a rerun needs a new job id.
9. Docs once at acceptance: `configs/README.md`, `docs/generation-pipeline.md`, `prompts/README.md`, note in `docs/note/`, `implementation-notes.md`.

Finish line: the test list passes under the limiter (`-n 2`), `ruff format --check`, `ruff check`, `mypy` once on the changed files, the audit rows below pass, and `git diff` shows no change to run-439-bound values (the example overlay differs only by the new keys at today's values).

### Configuration impact

| Value | Schema | Profile source | Default |
|---|---|---|---|
| `order_policy` (`planner_order`, `score_desc`) | `GenerationConceptSelectionSettings` | both overlays, `configs/dev.yaml` if it declares the block | no source default; a missing value is refused |
| `context_mode` (`none`, `keyword_sentence`) | same | same | refused when missing |
| `context_max_characters` (int >= 1, no source ceiling) | same | same | refused when missing |
| `pool_concurrency` (int >= 1) | same | same | refused when missing |
| prompt id and digest `pc_r2` | `REGISTRY`, `resolve_prompt` | the new overlay | profile value; r1 stays |

Unchanged: model, window, cap `max_calls_per_job` (still a profile value, 3 today), timeouts, paths.

### Fail-closed invariant (allowlist)

A call carries a sentence only when: `context_mode` is `keyword_sentence`, the keyword has offsets, the source prompt text hashes to the keyword set's recorded hash for that source, the span lies inside one planner segment, and the cut text contains the whole keyword span within `context_max_characters`. Every other path makes no call for that keyword (`context_unavailable` with a closed detail code), leaves no pick and spends no cap. A pair is called only when its pool is ok, non-empty and within the pool limit, and the cap (profile value) and the ledger's window, job and USD guards admit it. A record that claims context carries offsets and hashes a verifier can recompute; a v1 record claims none.

### Test list (CPU, synthetic, doubles labelled)

- Cut function: Vietnamese NFC and NFD, CJK, Arabic and Latin prompts; JSON, XML and tag prompts; Hypothesis properties (derandomized `ci` profile): the result is a substring of the raw text at the stated offsets, contains the whole keyword span, never exceeds the limit, never starts before a combining mark or ZWJ, is a pure function of its inputs, and is empty-or-failure exactly when the span exceeds the limit or lies in no segment.
- Ranking: Hypothesis property: the called set is the top `cap` of the ok pools under the policy, tie by planner order, and permuting input order changes nothing but ties; `planner_order` reproduces today's order; empty and failed pools never consume the cap; ranked-out pairs record `job_cap` with their pool.
- Payload: context-less `selection_user_text` is byte-identical to today's (pinned digest); the context key appears only when sent; `user_text_sha256` matches the bytes sent to the double client.
- Prompt: r1 digest unchanged and still resolves; r2 digest pinned; unknown id or digest refused.
- Settings: each new key has an override test and a refusal test (missing, wrong type, out of range, unknown policy/mode).
- Schema: v1 fixtures from the existing tests still parse; v2 requires every new field; a context row with a wrong hash, offsets outside the prompt or a non-matching source is refused by the verifier.
- Stage and pipeline: enhanced-source keyword takes its sentence from the enhanced prompt; hash mismatch gives `context_unavailable` and no call; resumed job still skips; cap never exceeded; cancel/overrun still clears picks.
- Preflight: v1 record passes unchanged; v2 record equal to the profile passes; each tampered field fails.
- Rerun-list tool: synthetic run directory with jobs of 0, 1 and 2 references; read-only (no write, no network); output sorted and stable.
- Mutants (3-10, changed lines only, scratch copy): rank comparator direction, cap off-by-one, hash comparison, boundary of the cut, `context_mode` branch.

### Hash scopes that go stale (after merge only)

- Configuration digest of every profile that declares `generation_pipeline.retrieval.concept_selection` (four new required keys): pinned digests in tests and fixtures are re-pinned; run-439 evidence bound to the old overlay digest keeps its own value and is not recomputed.
- `tests/fixtures/r3_depth_inventory.json` and `tests/support/config_effect_allowlist.py` (new settings must be listed).
- Route-A job record: new optional fields; v1 jobs keep parsing; `rebind_evidence.py` and the preflight read both versions.
- Prompt registry: a new pinned digest for r2; r1 digest and the harness pin test unchanged (the harness script has no r2, so the r2 pin is a project-side pin, labelled).
- Route-A user text and the ledger request hash change only for calls that carry context; call ids are unchanged.
- Not stale: bundle and request-v3 hashes, `pool_sha256` (the pool is still asked with the keyword text only), `ARM_ROLE_WINDOWS`, the arm manifest.

### Three input -> result examples (illustrative; scores are made up, cap 3)

1. Prompt "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng. Cạnh ông là cô gái cầm nón lá." Keywords: áo dài, khăn đóng, đình làng, nón lá. Sentence for "khăn đóng": "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng." Pools by top score: khăn đóng 0.82, nón lá 0.79, áo dài 0.74, đình làng 0.61. Today (planner order): calls on áo dài, khăn đóng, đình làng; nón lá is `job_cap`. New: calls on khăn đóng, nón lá, áo dài; đình làng is `job_cap` (pool recorded). 3 calls either way.
2. One 400-character sentence, limit 120, keyword "nón lá" in the middle (NFD text). Sent: a 120-character window around the keyword, cut on a code-point boundary that does not split a base letter from its combining mark; `context` row holds start, end, characters, sha256. 1 call.
3. Prompt in JSON `{"scene":"cổng làng","clothing":"khăn đóng"}` plus an enhanced keyword whose prompt text hash does not match the recorded one. The JSON leaf `"khăn đóng"` is the sentence; the enhanced keyword gets `context_unavailable:source_hash_mismatch`, no call; a keyword with an empty pool also takes no call. Calls spent: 1 of 3.

## PM answers (go received)

Q1 add `concept_select_guard_pc_r2`, keep pc_r1; no separate paid measurement; label pc_r2 "unmeasured" until the 446 rerun. Q2 two overlays. Q3 global `score_desc` as a profile value; note that cross-keyword comparability is an assumption; the rerun report shows per job whether the top pools were right. **Q4 changed:** profile value `missing_context: skip | keyword_only`, committed value `keyword_only` (call goes out without sentence, row says `context_unavailable_keyword_only`); `skip` records `context_unavailable`, no call, no cap spent; tests for both and refusal. Q5 `pool_concurrency`, today 1. Rerun uses new job ids (document derivation). Window-439 ceiling out of scope. Docs only at acceptance.

Correction to Step 0 example 3: a generation prompt is always declared natural language (`generation_planning.generation_prompt_envelope`), so a JSON prompt is split by the prose segmenter (terminal punctuation, newlines), not by JSON leaves.

## Steps (progress log; resume from "Next")

1. Settings: `GenerationConceptSelectionSettings` gets `order_policy`, `context_mode`, `context_max_characters`, `missing_context`, `pool_concurrency` (required, closed vocabularies from `concept_selection_schema`, sentence only for a prompt with `context=True`); `stage_seconds` rule uses `ceil(max_keywords/pool_concurrency)` pool rounds. Overlay `route-a-generation.example.yaml` keeps run-439 values (planner_order, none, 400, keyword_only, 1); new `route-a-generation-context.example.yaml` (r2, score_desc, keyword_sentence).
2. Prompt: `concept_select_guard_pc_r2` (sha `8a687c30...0fc2`) in `CONTEXT_REGISTRY` beside the harness `REGISTRY` (harness set test unchanged); `selection_user_text(..., context=None)` adds a `context` key only when sent.
3. Schema v2 (`concept_selection_schema.py`): `record_version` 1|2, job-level policy fields, per keyword `pool_rank`, `rank_score`, `context` (`ContextRecord`: status, reason, source, start/end of the sentence, span_start/span_end of the keyword, sha256, source_sha256, user_text_sha256); v1 parses unchanged; new outcome `context_unavailable`.
4. Cut: new leaf `route_a_context.py` (`cut_context`, `segments_of`, `recompute_context`); keyword offsets copied onto `GenerationKeyword.source_span` in `generation_retrieval._candidate_keyword`; `PromptSources` passed by `generation_pipeline_runtime.select_concepts`.
5. Stage: all pools fetched first (bounded by `pool_concurrency`), ranked by policy, cap spent from the top; ranked-out rows keep their pool; skip/keyword_only handled; payload digest recorded.
6. Preflight (`scripts/r3_e2e/preflight_check.py`): `RouteAProfile` has the 5 values; v2 block equals profile; v1 passes only for planner_order+none profiles; `_check_route_a_context` (policy, source digest, limit, text recomputed from the plan prompt) and `_check_route_a_order` (ranks 1..n, policy order, top score, cap from the top).
7. Tests added/updated: `test_route_a_context.py` (cut, Hypothesis), `test_route_a_ordering.py` (stage, Hypothesis spend order), `test_r3_e2e_preflight_context.py`, plus edits in config/prompts/schema/stage/binding/preflight tests. All of these pass (last run: 61 + 129 + 117 passed).

8. Rerun-list tool `scripts/r3_e2e/list_zero_reference_jobs.py` (read-only, CPU; sanity-run against `runs/r3-gpu4/20261022-w439`: req-gen-01 `no_reference_sent` with outcomes picked_none, picked_none, reply_invalid; req-gen-08 attempts `retrieval_skipped`). `source_span` and `PromptSources` have tests. Config-effect and depth-inventory gates pass without a fixture edit.
9. Docs once: `docs/generation-pipeline.md`, `configs/README.md`, `prompts/README.md`, `docs/note/R3-route-a.md` + index, `implementation-notes.md`, `scripts/r3_e2e/README.md`, docstrings of `concept_selection_schema.py` and `GenerationConceptSelectionSettings`.

## Completion report

**Result.** Implemented as approved (PM answers Q1-Q5). Run 439's behaviour and bound hashes are unchanged: the main overlay keeps `planner_order`, `none`, 400, `keyword_only`, 1 and prompt `pc_r1`, and a test pins it. Merge only after run 439 ends.

**Checks (each run once on the final bytes).**

| Check | Result |
|---|---|
| Focused tests under the limiter (`-n 2`): route_a context/ordering/config/binding/runtime, prompts, schema, concept selection, keyword scripts, preflight (4 files), list tool | 756 passed, 1 skipped (symlink test: symbolic links unavailable on this host) |
| `test_config_effect_gates`, `test_config_effect_scan`, `test_json_depth` | 249 passed |
| `ruff format --check` (23 changed or new `.py` files) | `23 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` on the 8 changed `src` files | `Success: no issues found in 8 source files` |
| Mutation testing, 12 mutants on a scratch copy (changed lines only) | M1, M2, M4, M5, M8-M12 killed on the first run; M6 (preflight limit boundary) and M7 (cluster guard) survived, two tests added (`test_a_sentence_exactly_at_the_limit...`, `test_a_cut_without_any_whitespace...`), both killed on replay; M3 (`<=` to `<` at the whole-segment boundary) survives as an equivalent mutant (a segment of exactly the limit goes through the window path to the same text) |
| `not_run` | full suite (CI is canonical); `mypy` on `scripts/` (not in the project mypy scope); any live, GPU, network or paid call; the symlink refusal test of the list tool (host); the pc_r2 measurement (unmeasured by decision) |

**Configuration audit.**

| Value | Validated config | Example/profile | Override test | Refusal test |
|---|---|---|---|---|
| `order_policy` | `GenerationConceptSelectionSettings` (closed vocabulary from the schema) | both overlays | `test_route_a_config` (context overlay diff, ROWS) | missing and unknown value refused (ROWS) |
| `context_mode` | same; `keyword_sentence` needs a prompt with `context=True` | both overlays | context overlay test | missing, unknown, sentence with `pc_r1` refused |
| `context_max_characters` | same (StrictInt >= 1, no source ceiling) | both overlays (400) | non-default 10/60 in cut, ordering and preflight tests | missing, 0, non-int refused |
| `missing_context` | same | both overlays (`keyword_only`) | ordering tests run both values | missing, unknown refused |
| `pool_concurrency` | same (StrictInt >= 1); deadline rule uses `ceil(max_keywords/pool_concurrency)` | both overlays (1) | concurrency 1 and 3 in ordering tests; stage_seconds rounds parametrized | missing, 0 refused |
| prompt `pc_r2` id and digest | `resolve_prompt`, `CONTEXT_REGISTRY` | context overlay | prompts tests (digest pinned, `pc_r1` digest unchanged) | unknown id or digest refused |
| `order_policy`, `context_mode`, limit, `missing_context`, `pool_concurrency` in the run gate | `RouteAProfile` | n/a | `test_r3_e2e_preflight_context` (profile equality, v1 vs v2) | tampered field fails with a named code |

Retained literals in the changed path: the policy, mode, status and outcome vocabularies and `RECORD_VERSION_*` are `protocol-bound` (record schema); `NO_OFFSETS` .. `FAILURE_CODES` are `protocol-bound`; `is_continuation` (category M*, ZWJ/ZWNJ, Hangul jamo ranges) is `protocol-bound` (Unicode cluster rules); `_SHA256_PATTERN` is `protocol-bound`; `MAX_RECORD_BYTES` (16 MiB) and `MAX_JOBS` (10,000) of the list tool are `safety-bound` (bounded reads); `CONTEXT_PROMPT_ID` and its digest are `artifact-bound`; the old cap, order, sentence limit and concurrency numbers are `configurable` (profile values). No `defect` found. Stale hash scopes: only the configuration digest of the two overlays and the route-A user text of calls that carry a sentence (unchanged for `none`); bundle and request-v3 hashes, `pool_sha256`, `ARM_ROLE_WINDOWS` and the arm manifest are not stale.

**Open items for the PM.** The cross-keyword score comparability assumption and the unmeasured `pc_r2` are in the note and in `implementation-notes.md`; the rerun report must show per job whether the top-scored pools were right. The window-439 registry ceiling (+150, decision 443) stays in the PM queue. The merge waits for run 439.

## Handoff

- **Current status:** attempt 1 complete on branch `r3-routea-context-20261022`, base `78ff1049`; uncommitted (the PM commits); pending acceptance and review; hold the merge until run 439 ends.
- **What was already done:** settings, prompt `pc_r2`, record v2, sentence cut, ranked spend with all pools first, run-gate checks, list tool, tests, mutation run, docs, audit.
- **What the next agent must do:** review the delta (`git diff` plus the 8 new files); at merge re-pin nothing for run 439 (its evidence keeps its own digests); plan the 446 rerun as a new run id with `list_zero_reference_jobs.py` output; measure `pc_r2` and score order on that rerun.
- **What must not be repeated:** the research table, the mutant run (12 mutants, results above), the focused test run on the same bytes.

## Task (b): R3-ROUTEA-REPLY-INVALID (same branch; PM addendum, user-approved "Ok làm cả 4 luôn nha")

Role: implementer (dev-medium), Sonnet 5.5, effort not set by the brief. Preloaded skill: config-audit. Trivial: no; the brief says this addendum is the PM-read plan and work continues without a stop. R-IDs: R-261 (auto-judge agreement needs diagnosable failures).

### Step 0

**Problem.** Run 439 job req-gen-01, keyword "bo": route A ended `reply_invalid`; the parse reason and the reply text were not kept.

**Research evidence (source-verified, installed code).**

| Question | Source | Finding |
|---|---|---|
| Where does `reply_invalid` arise? | `generation_concept_selection.py` `_call`, `_classify` | Two sites: (1) the client raised `PlannerProviderError(RESPONSE_FAILURE)` (closed message, only `response_sha256`); (2) the strict re-parse of `completion.content` returned `None`. |
| Why is site (1) undiagnosable today? | `claude_client.py` `complete`, `_response_text` | The client drops text and cause: model mismatch, wrong stop reason, bad blocks, `max_tokens` (carries only `OUTPUT_TRUNCATED`), not JSON, not an object, validator `ValueError`. |
| Is the parser shared? | `concept_selection_prompts.py` `load_strict_reply`, `_parse_picks`, `SelectionPrompt.parse` | Route A only. `generation_reference_verification.py` (`vlm_reply_invalid`) and `merged_vlm_equivalence.py` (`equivalence_reply_invalid`) have their own parsers and codes. |
| Can a credential be in the text? | `claude_client.py` (credential check before parse) | The client refuses a reply holding the credential before any validation; text is attached to an error only after that check. |

**Decisions (conservative, reversible).** (1) Closed code set in the schema leaf; `parse` keeps its behaviour and a twin `parse_with_code` shares the same checks (a property test pins `parse is None <=> code is not None`). (2) `PlannerProviderError` gets two optional keyword attributes, `reply_failure_code` (closed set) and `reply_text`, set only on RESPONSE_FAILURE paths in `claude_client.py`; other callers are unaffected. (3) `refusal` is not a `reply_invalid` cause: a refusal stop reason is already outcome `claude_refusal`, so the set has no `refusal` code (the brief's list was an example). (4) The excerpt is stored as text in the job record with its sha256; redaction removes the system text, the sent payload, the sent sentence and credential-shaped tokens before the byte cut. (5) New required profile value `reply_excerpt_bytes` (int >= 0; 0 stores no excerpt), committed value 512 in both overlays (a PM choice; it only sizes evidence).

**Questions (ranked).** 1. Is 512 bytes the wanted committed cap? (assumed yes). 2. Is the small client change acceptable? (assumed yes; without it `not_json` and `truncated` cannot be told apart).

**Plan / finish line.** Schema (`ReplyFailureRecord`, job-level `reply_excerpt_bytes`, a v2 `reply_invalid` row must carry the block), parser twin, client attributes, leaf `route_a_reply_failure.py` (redact, cut, code mapping), stage wiring, settings and overlays, preflight profile check, tests per code plus cap and redaction. Done when focused tests, ruff and mypy (changed `src` files) pass and the audit rows pass. Run 439's values and the pinning test stay as they are apart from the one new key.

### Configuration impact

| Value | Schema | Profile | Default |
|---|---|---|---|
| `reply_excerpt_bytes` | `GenerationConceptSelectionSettings` (StrictInt >= 0, no source ceiling) | both overlays (512) | none; a missing value is refused |

Unchanged: model, window, cap, timeouts, paths.

### Steps (progress log, task b; resume from "Next")

1. Schema: `REPLY_FAILURE_CODES` (parser, provider, `response_unclassified`), `ReplyFailureRecord` (code, excerpt, bytes, sha256, cut, redactions; length and digest must match the text), `KeywordRecord.reply_failure` (only on `reply_invalid`), job-level `reply_excerpt_bytes` (v2 required; v1 forbids it; a v2 `reply_invalid` row must carry the block; excerpt never above the recorded cap).
2. Parser: `read_strict_reply` (closed code per defect), `SelectionPrompt.parse_with_code`; `parse` delegates (a Hypothesis property pins `parse is None <=> code is not None`).
3. Client: `PlannerProviderError(reply_failure_code, reply_text)`; `claude_client.py` names truncated, model mismatch, stop reason, blocks, text block, credential, unreadable HTTP 200, not-a-single-JSON-object; text only after the credential check.
4. Leaf `route_a_reply_failure.py`: redact (system text, payload, sentence, their JSON-escaped forms, credential-shaped tokens) before the UTF-8 cut; `reply_failure_row`.
5. Stage `_call`: refines the client's coarse `not_json` with the strict parser's code on the same text (`duplicate_key`, `not_object`, `json_too_deep`, ...); `_provider_code` order: client code, dispatcher parser code, `truncated` from the error, else unclassified.
6. Settings `reply_excerpt_bytes` (StrictInt >= 0) in both overlays (512); preflight `RouteAProfile.reply_excerpt_bytes` compared with the v2 block.
7. Tests: `test_route_a_reply_failure.py` (68 tests: a case per parser code, per provider code through the real client, cap, zero cap, redaction, credential after JSON decoding, schema tampering, v1 compatibility); fixtures of 8 existing files take the new key; `r3_depth_inventory.json` renames `load_strict_reply` to `read_strict_reply`.
8. Checks (final bytes): wide sweep 1799 passed, 1 skipped (+ depth inventory fix, then 249 passed); `ruff format --check` 16 files already formatted; `ruff check` all passed; `mypy` 7 `src` files no issues.

9. Mutants (10, changed lines, scratch copy, focused tests): code priority, cut boundary, JSON-escaped redaction, `not_json` refinement, unknown-id check, cap boundary, text kept on credential, invented code, zero cap, duplicate picks: all 10 killed. `not_run`: full suite (CI), mypy on `scripts/`, any live or paid call.
10. Docs once: `docs/generation-pipeline.md`, `configs/README.md`, `docs/note/R3-route-a.md`, `scripts/r3_e2e/README.md`, `implementation-notes.md`.

**Configuration audit (task b).** `reply_excerpt_bytes`: validated in `GenerationConceptSelectionSettings` (StrictInt >= 0); both overlays (512); override test: caps 1, 7, 16, 33, 200 and 64 in `test_route_a_config` ROWS; refusal test: missing, -1, 1.5, "512", True, None; also a zero-cap test. Retained literals: the code vocabularies and `REDACTED` are `protocol-bound`; the credential-shape regex is `protocol-bound`; the 512 cap is `configurable`. No `defect`.

**Follow-up list (not done, by scope).** `generation_reference_verification.py` (`vlm_reply_invalid`) and `merged_vlm_equivalence.py` (`equivalence_reply_invalid`) keep their own parsers; `concept_selection_schema.py` was the route-A schema and is covered.

**Process note.** Several edits to tracked files were made with short Python scripts under `.tmp/` instead of the Edit tool (client, stage, preflight, redaction, one test file, `r3_depth_inventory.json` was Edit); the results were checked by the test sweep, but this breaks footer rule 15. Line endings were verified LF.

## Fix round 1 (tasks a+b; decisions 445, 446, 112, 130; R-261)

### Step 0

Role: implementer (dev-large), Sonnet 5.5. The brief is the PM-read plan; work continued without a stop. Unknowns: none blocking. Finish line: the seven findings fixed by bug class, focused tests, ruff and mypy once, 4-8 mutants on the fixed lines, `claude_client.py` and `requirement_planner.py` byte-identical to base `78ff1049`.

Plan by finding: (1) window snap to the farthest word edge, width carried to the right edge, mark-safe character cut when no whitespace; (2) settle loops skip whitespace and continuation marks at both edges; (3) enhanced sentence recomputed from a plan `enhanced_prompt` or refused `context_enhanced_unverifiable`; (4) reply capture moved to a route-A client-factory wrapper; (5) redaction: one case-insensitive pass over spans, escaped forms, exact-key check in every form; (6) v1 forbids `reply_failure`, credential-shaped excerpt refused by the schema; (7) the sentence is always in `echo`, spans merged so the marker cannot be corrupted.

### Result (each check run once on the final bytes)

| Finding | Fix | Evidence |
|---|---|---|
| 1 window collapse | `_snap_start`/`_snap_end` take the whitespace farthest from the keyword; what the left snap gave up goes to the right edge; no whitespace gives a mark-safe character cut | probe (360-character sentence, "nón lá", limit 120): NFC and NFD windows are within `limit - longest word - 1 .. limit` (test `test_a_sentence_far_over_the_limit...`); Hypothesis `test_property_a_cut_window_is_at_least_the_limit_minus_the_longest_word` |
| 2 combining mark | after a snap, start skips whitespace and continuation marks, end retreats while the next character is a continuation | explicit F2 input `"aaaa ́a"` span (6,7) limit 3 gives `"a"`; the existing mark property and the new width property cover NFD |
| 3 forged enhanced context | gate reads plan case `enhanced_prompt` (hash must equal the job's enhanced digest) and recomputes; no text: `context_enhanced_unverifiable` | 5 new preflight tests (held, not held, three forgeries, foreign text) |
| 4 hash scopes | see below | `test_evidence_hash_scopes.py` 5+ closure tests pass |
| 5 redaction | `route_a_credential_shape.py` (decode `\uXXXX`/`\xXX` rounds, NFKC, casefold, drop zero-width and spaces) and `route_a_reply_failure.redact` | Hypothesis: no spelling (literal, lower/upper hex escape, case swap, zero-width/space noise) of the configured key reaches the evidence; no spelling of a key shape survives `redact`; fixed forms parametrized |
| 6 v1 excerpt | version-1 records carry no `reply_failure`; any excerpt that is credential-shaped is refused by `ReplyFailureRecord` | 2 tests + a property that every built excerpt satisfies the schema |
| 7 echo | `echo` always holds the sentence; `redact` merges spans first | stage test (sentence equal to the query), marker-corruption test |

Checks: focused tests 119 (reply failure + context) and 817 passed, 1 skipped (route-A ordering/config/binding/runtime, schema, prompts, stage, keyword scripts, three preflight files, list tool, hash scopes; 18 failures in that run were 3 fixture bugs of mine and the closure test below, all fixed and re-run: 118 passed for hash scopes + preflight context); `ruff format --check` and `ruff check` on 31 changed files: `31 files already formatted`, `All checks passed!`; `mypy` on the 15 changed `src` files: `Success: no issues found in 15 source files`. Mutants (9, scratch copy, focused tests): M1 left-scan direction, M2 right-scan direction, M3 width carry-over, M4 continuation skip, M5 key forms, M6 echo guard, M7 enhanced-unverifiable raise, M8 v1 reply_failure, all killed first run; M9 (fail-closed fallback in `redact`) survived, test `test_a_split_key_shape_the_patterns_miss_redacts_the_whole_text` added, killed on replay. `not_run`: full suite (CI), mypy on `scripts/`, any live, GPU, network or paid call.

### Finding 4: hash scopes (PM decision, with a correction to the premise)

`claude_client.py` and `requirement_planner.py` are byte-identical to base (sha256 equal to `git show 78ff1049:...`). The reply capture is `route_a_reply_capture.py`: `generation_pipeline_runtime.concept_selection_stage_from_settings` passes `capturing_client_factory(official_claude_client, claude.model_id)` as the controller's existing `client_factory`; the wrapper reads `messages.create`'s raw message (inside a per-task `ContextVar` capture), so concurrent calls never mix. `classify_message` repeats `_response_text`; a Hypothesis property pins the two (the wrapper names a code exactly when the client refuses).

**Stale scopes are not none.** The premise that those two files were the only scoped changes does not hold: with them reverted, `scopes.py` (scratch, deleted) lists `config.py`, `generation_references.py` and `concept_selection_prompts.py` in the implementation digests of **all five** scopes (gemini-reference, flux-http, qwen-http, served, capacity-one), all of them from attempt 1 (settings block, `source_span`, prompt `pc_r2`); `config.py` cannot move (the settings are validated there). A merge therefore stales the FLUX http, served, capacity-one, Qwen21 http and Gemini-reference reports regardless of the two files. It does not affect the requalification now running on the main checkout (this worktree is unmerged). Additional change: the closure test `test_top_scope_equals_full_project_import_closure` failed (it had failed since attempt 1: `config.py` imports `concept_selection_schema.py`), so `concept_selection_schema.py` and `route_a_credential_shape.py` were added to the four scope lists (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`). Those four files are themselves scoped, so they are more stale bytes. `MANIFEST.json` already pins older bytes than base (`config.py` 97130 vs 648223 bytes), so it is not made stale by this change. PM choices: merge after the requalification reports are renewed, or keep (a)+(b) unmerged until the next scheduled requalification.

### Enhanced-source rows in a real run

Zero. Every committed profile declares `keyword_source: original`, so no `caller_enhanced` keyword exists; the arm plan holds no `enhanced_prompt`; the job record keeps only the enhanced digest and length. If such a row ever appears, the gate outcome is `context_enhanced_unverifiable` (refusal) unless a plan case holds the text. The gate also cannot compare the keyword span with the ledger's offsets: the ledger lives in the job store, not in a file the gate reads; the span is copied from the ledger by `_candidate_keyword` (code-derived), recorded, and the gate checks it only through the recomputed cut. This is a documented limit, not closed.

### Configuration audit (round 1)

No new user or deployment value. Retained literals: `_DECODE_ROUNDS` (4), the key and bearer patterns and the 8/24/16-character shape thresholds in `route_a_credential_shape.py`/`route_a_reply_failure.py` are `protocol-bound` (credential shapes); the provider code strings are `protocol-bound`; the snap uses no number. Overlay digests: no overlay or config value changed, so no overlay digest fixture is re-pinned. No `defect`.

### Handoff (round 1)

- **Current status:** fixes done and checked on the worktree, uncommitted; pending PM acceptance and the stale-scope decision above.
- **What was already done:** items 1-7, tests, mutants, docs once (`docs/generation-pipeline.md`, `scripts/r3_e2e/README.md`, `docs/note/R3-route-a.md`, `implementation-notes.md`).
- **What the next agent must do:** review the delta only; decide the merge timing against the five stale reports; commit.
- **What must not be repeated:** the mutant run, the focused test run, the scope scan on these bytes.

## P3 hardening (decisions 445, 446; user "Ok làm cả 4 luôn nha"; R-261)

### Step 0

- **Unknowns:** `evaluation_cases.py:98` is `RequirementExpectation`, an evaluation-case type. The `plan.json` the gate reads has strict generation case keys (`run_generation_e2e._CASE_KEYS`: `case_id, prompt, n, generator_id, seed, allow_cloud, aspect_ratio, size`): no requirements, no `source_span` (which is a text there, not offsets). The brief's premise "plan cases carry it" does not hold for real plans. Conservative choice: the gate reads an optional `requirements[].source_span` text on the plan case whose prompt hash equals the original digest; absent or different means refusal (`context_span_unverified`). The driver's plan grammar is untouched. PM decision pending user review: extend the plan case with the requirement spans, otherwise every sent-sentence row is refused by the gate.
- **Plan (each fail-closed, each with a test):** (1) `_CapturingMessages` keeps no key attribute (a closure over the key); (2) the success-path `note_failure` stores text only when the capture wrapper vouched for that exact text (`seen.text`), and records `credential_in_reply` when the wrapper saw the key; (3) `ReplyCapture.text` is `field(repr=False)`; (4) a test that kills "remove the reset at the start of `create`"; (5) the span check above, only in `_check_route_a_context` for `source == "original"` and `status == sent`.
- **Run-439 invariance:** the gate returns early for v1 rows and `continue`s for any row whose status is not `sent` (run 439 is `context_mode: none`, so `not_requested`); item 5 never runs on it. `claude_client.py` and `requirement_planner.py` stay byte-identical to `78ff1049`; the hash-scope test runs once.
- **Finish line:** focused tests, Ruff and mypy once; 3-6 mutants on changed lines.

### Configuration impact

No new user or deployment value. `context_span_unverified` is a `protocol-bound` gate code; the capture and guard changes add no literal.

### Result (each check run once on the final bytes)

- **Changes:** `route_a_reply_capture.py` (key only in a closure; `ReplyCapture.text` `repr=False`; `CREDENTIAL_IN_REPLY` constant, pinned to `REPLY_PROVIDER_CODES`); `generation_concept_selection.py` (`note_failure` stores text only when `seen.text` equals it, and records `credential_in_reply` with no text when the wrapper saw the key; the key stays in the wrapper, so the stage needs no key); `preflight_check.py` (`_plan_original_case`, `_plan_requirement_spans`, the `context_span_unverified` check with reasons `plan_has_no_span` and `span_not_in_plan`; exact equality with a plan requirement text, bounds checked).
- **Item 5 premise:** `plan.json` cases carry no requirements (the generation driver refuses extra case keys), so with real plans every `sent` original-source row is refused until the plan case carries `requirements[].source_span`. Only `v2` rows with status `sent` and source `original` are affected; v1 rows, `not_requested` (run 439), `context_unavailable_keyword_only` and enhanced-source rows are not (tests: `test_rows_that_sent_no_sentence_need_no_plan_span`, `test_the_span_check_binds_the_original_prompt_only`). The record schema already refuses a span inconsistent with its offsets; the bounds guard is redundant with the non-empty filter for a slice past the end.
- **Tests:** 7 new capture/stage tests, 12 new gate cases; wider focused set (route_a_*, preflight route_a/fallback/context, concept selection schema/prompts/stage, hash scopes, generation runtime) 813 passed once; after the typing/format edit the four key files were rerun: 247 passed. `claude_client.py` and `requirement_planner.py` diff to `78ff1049` is empty; `test_evidence_hash_scopes.py` passes.
- **Ruff/mypy:** `ruff format --check` on the six changed Python files: `6 files already formatted`; `ruff check`: `All checks passed!`; project `mypy` (401 files): `Success: no issues found`. mypy found one `no-untyped-call` on the new lambda; fixed with a typed attribute.
- **Mutants (scratch copy, all killed):** M1 remove capture reset (2 fail), M2 text back in repr (1), M3 success path stores unvouched text (1), M4 success path ignores the wrapper's key verdict (2), M5 span check inverted (9), M6 wrapper keeps `_api_key` (1), M7 empty plan span list skips the check (2). Equivalent/not run: bounds guard variants (equivalent, see above).

### Configuration audit (P3)

No new user or deployment value; no overlay or config changed, so no overlay digest is re-pinned. Retained literals in the changed path: `CREDENTIAL_IN_REPLY` and `context_span_unverified` with its two reason strings are `protocol-bound`; the plan field names `requirements` and `source_span` are `protocol-bound` (the evaluation-case vocabulary). No `defect`.

### Handoff (P3)

- **Current status:** done and checked on the worktree, uncommitted; the branch still merges only after run 439 and the next requalification.
- **What was already done:** items 1-5, tests, mutants, Ruff/mypy; docs not updated (docs once, at acceptance).
- **What the next agent must do:** decide whether the plan case carries `requirements[].source_span` (driver `_CASE_KEYS` change, separate task) before any `keyword_sentence` requalification, else the gate refuses every sent sentence; document the new code in `scripts/r3_e2e/README.md` at acceptance; commit.
- **What must not be repeated:** the mutant run, the focused and wider test runs, Ruff and mypy on these bytes.

### Item 5 reverted (PM decision, decisions 445/446)

Pre-registered `plan.json` cases cannot carry spans (the planner derives them at run time), so item 5 would refuse every `keyword_sentence` row and block the 446 rerun. Removed: the `context_span_unverified` gate code, `_plan_original_case`, `_plan_requirement_spans`, the optional plan-span reading, their 12 gate cases and the M5 and M7 mutants (the gate is back to `_plan_original_text` as at `1fafbf6b`; `preflight_check.py` has no diff). Items 1-4 are unchanged (M1-M4, M6 stand). **Limit, stated once:** the keyword span is self-declared; the gate recomputes the sentence from the plan's prompt text, the span and the limit, and the span can be checked only against the job-store ledger. That check is a follow-up for a gate that can read the ledger. The Result, Configuration impact and Handoff (P3) lines above that name item 5, `context_span_unverified` or its tests are superseded by this section.
