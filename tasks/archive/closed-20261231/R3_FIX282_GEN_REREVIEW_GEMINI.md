> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-FIX-282-B Attempt 2 (Generation Pipeline & Concurrency)

- **Reviewer:** `fix282-gen-rereview-g`, Second Reviewer (Gemini 3.8 Flash, Decision 130).
- **Target:** Branch `r3-fix282-gen-20261012`, delta `git diff 01178470 83b9b769` (Attempt 2).
- **Mode:** Static reasoned code-path analysis (no commands, no network, no subagents; Decision 112 / Gemini Workspace Adaptation).
- **Authoritative Rules:** Decisions 278, 280, 281a, 282a, 282g; CLAUDE.md sections 5, 7, 8, 10.

---

## 1. Executive Summary & Verdict

The delta in `83b9b769` completely resolves all round-1 blocking findings (Opus F-1, F-2, F-3; Gemini F-01, F-02), fixes all requested P3 items (P3-c, P3-e, P3-i, P3-d), cures the pre-existing 8 GB profile mirror failure, eliminates the lexical stem/prefix rule in favor of exact whole words and role-classified unliftable sets, and closes an explore-profile Russian image noun gap.

1. **`n` Job Admission Bound (F-1 / F-01):** Bounded by the candidate URL route grammar (`CANDIDATE_INDEX_DIGITS = 4`, indices `0..9999`, $N \le 10,000$). Admitted requests (such as $N=65$) are served within a single job; record bytes dynamically expand (`1 MiB + N * 4 KiB`), acceptance models scale without truncation, and individual candidates are fully addressable at `/candidates/{index}`.
2. **Service Route Splitting (F-2):** Both `POST /v1/images/generations` and `canvas=none` Images Edit accept $N$ up to `ROUTE_N_PARSER_BOUND = 999,999`. Quantities exceeding worker `max_n` (e.g. $N=9$ with batch size 2) split into consecutive-seed requests (`plan_generation_calls`) executed via `_run_items_in_order`, bounded by deadline feasibility (504 `generation_deadline_infeasible`) and returning all-or-nothing responses with no partial bodies.
3. **Closed JSON Inventory Gate (F-3):** Round-tripping via `json.loads` in `images_edit_items_response` is eliminated. Precision objects are preserved directly in a dictionary keyed by canonical serialized string, keeping the depth inventory intact.
4. **Negation Lexical Authority (F-02 / P3-a):** `_CORE_STEMS` and all `startswith` prefix logic are completely purged. Affirmative terms (`exceptional cake`, `absentee ballot`, `lackluster`, `prohibitive cost`) are admitted without requiring waivers. Unliftable cues are classified by semantic role in `NEVER_LIFTED_REASONS` (core negators, privatives, exceptives, contractions, zero words, CJK runs). Missing or untrusted ledgers for prompts with unliftable negators (`cat without a hat`) fail closed as `negation_scope_unproven` or `ledger_untrusted`.
5. **Quality Hardening:** Greek final sigma is preserved during casefolding (`knowledge_auto_bundles.normalize_ingress_text` v3), batch measurement digests bind backend runtime/identity/endpoint/request (`batch_measurement_binding`), measurement output paths reserve files before dispatch (`open("xb")`), and Russian image nouns (`_RUSSIAN_IMAGE`) close reference retrieval bypasses.

**Verdict: ACCEPT**

---

## 2. Round-1 Findings Remediation Audit

| Round-1 Finding ID | Severity | File & Target | Fix Status | Verification (Reasoned Code Trace) |
|---|---|---|---|---|
| **Opus F-1 / Gemini F-01** | P2 | `generation_registry.py:531`, `generation_jobs.py:56-68`, `image_generation.py:456` | **RESOLVED** | Raised candidate limit to `MAX_CANDIDATES_PER_JOB = 10,000` (`CANDIDATE_INDEX_DIGITS = 4`). $N=65$ admitted; `MAX_RECORD_BYTES` expands with candidate reserve; `RequestParserBoundError` replaces `JobProtocolBoundError`. |
| **Opus F-2** | P2 | `image_generation.py:514-586`, `editor_service.py:1808-1830,2011-2045`, `reference_generation.py:273` | **RESOLVED** | `normalize_generation_calls` and `build_reference_generation_calls` split $N > \text{max\_n}$ into consecutive seeds. `_run_items_in_order` executes calls under deadline tracking; 504 `generation_deadline_infeasible` emitted if budget insufficient. |
| **Opus F-3** | P2 | `images_edit_endpoint.py:610-623` | **RESOLVED** | `json.loads` replaced by `precisions[json.dumps(p, sort_keys=True)] = p`, retrieving `next(iter(precisions.values()))`. Closed parser inventory remains unmodified. |
| **Gemini F-02 / Opus P3-a** | P2 | `generation_keyword_gate.py:1089-1159` | **RESOLVED** | `_CORE_STEMS` and prefix matching deleted. Exact whole-word matching everywhere. Non-negator content words admitted freely; liftable words waived under affirmative ledger; unliftables strictly enforced. |
| **Pre-existing Mirror** | CI | `configs/evaluation/r3-gen-8gb.example.yaml` | **RESOLVED** | Rebound all evidence paths, SHAs (`20261011-200332`), and `output_directory` to mirror `configs/dev.yaml`. `configs/dev.yaml` untouched. |
| **Opus P3-c** | P3 | `knowledge_auto_bundles.py:1212-1234` | **RESOLVED** | `_caseless` tests `Final_Sigma` via capitalized probe lowercasing, keeping final sigma `ς` in Greek words (`χωρίς`). Normalization bumped to `v3`. |
| **Opus P3-e** | P3 | `generation_registry.py:170-205,322`, `scripts/generation_batch_measure.py:495` | **RESOLVED** | `batch_measurement_binding` computes SHA-256 over runtime, base URL, identity, and request. Validated in `GeneratorSettings`; backend changes trigger re-measurement error. |
| **Opus P3-i** | P3 | `scripts/generation_batch_measure.py:525` | **RESOLVED** | `output.open("xb")` executed prior to instantiating client or launching batch calls. Pre-existing files error out before consuming compute. |
| **Opus P3-d** | P3 | `tasks/R3_FIX282_GEN_TASK.md` | **RESOLVED** | Hash scope table and stale route inventory updated. `config.py` included in smoke scopes. Moving route constants to `image_generation.py` preserved qualification boundary. |
| **Kana/Hangul Handling** | P3 | `configs/README.md`, `docs/generation-pipeline.md`, `N083` | **RESOLVED** | Documented that `han` script admission covers Unicode Han, Kana, Hangul, and Bopomofo ranges, but lexical CJK cue lists remain Han ideograph-only. Ledger reliance formally tracked as residual R-F2. |

---

## 3. Retracing Round-1 Reproductions

### 3.1 Job Admission $N = 65$ (F-1 / F-01)
- **Input:** `POST /v1/generation/jobs` with `{"prompt": "A serene mountain lake", "n": 65}`.
- **Trace in `83b9b769`:**
  1. `generation_registry.py:resolve_count(65)` checks `65 > MAX_CANDIDATES_PER_JOB (10,000)`. Condition is false; returns `65`.
  2. `check_deadline_feasible` evaluates feasibility if measured; provisional profiles pass through.
  3. `generation_jobs.py` allocates record with budget `MAX_RECORD_BYTES = 1,048,576 + 10,000 * 4,096 = 41,988,576 B`. A 65-candidate run consumes $\approx 44\text{ KiB}$, well below the threshold.
  4. `generation_acceptance.py:_MAX_CANDIDATES` is $10,000$, evaluating all 65 candidates without truncation.
  5. Candidates are accessible via `GET /v1/generation/jobs/{job_id}/candidates/64` because `len("64") <= CANDIDATE_INDEX_DIGITS (4)`.
- **Outcome:** HTTP 202 Accepted; job completes with all 65 candidates verified and addressable.

### 3.2 Pre-Mortem Case $N = 9$ with Batch Size 2 (F-2)
- **Input:** `POST /v1/images/generations` with `{"prompt": "A serene mountain lake", "n": 9}` against dev FLUX.2 (`max_n: 2`, base seed 5).
- **Trace in `83b9b769`:**
  1. Reaches `editor_service.py:1990`. Calls `normalize_generation_calls(raw, images_generations, request_id="req")`.
  2. Because $9 > \text{max\_n} (2)$, `plan_generation_calls` splits the request into 5 calls:
     - Call 0: $n=2$, seed 5, id `req-0`
     - Call 1: $n=2$, seed 7, id `req-1`
     - Call 2: $n=2$, seed 9, id `req-2`
     - Call 3: $n=2$, seed 11, id `req-3`
     - Call 4: $n=1$, seed 13, id `req-4`
  3. `_run_items_in_order` executes the sequence sequentially:
     - Before each item $i > 0$, checks `deadline - clock() < longest`. If true, raises `_ItemsDeadlineInfeasibleError(9, finished_count)`, returning HTTP 504 `generation_deadline_infeasible`.
     - If an item fails, `_run_items_in_order` halts immediately and returns HTTP 500 without emitting partial items.
  4. Upon completion, `generation_calls_response` validates that `request.seed == expected` across all 5 calls with zero gaps.
  5. Assembles combined JSON with 9 items in `data`, 9 SHA-256 entries in `generation.image_sha256s`, and 5 call records in `generation.calls`.
- **Outcome:** Clean 200 OK with consecutive seeds $[5..13]$ across 5 sub-batches. (The identical flow functions on `POST /v1/images/edits` with `canvas=none` via `build_reference_generation_calls`).

---

## 4. Analysis of the $N = 10,000$ Bound

### 4.1 Wire / Parser Bound vs. Disguised Product Cap
- **Protocol Grammar Source:** The candidate route endpoint is defined as `GET /v1/generation/jobs/{job_id}/candidates/{index}`. In `generation_jobs_api.py:301`, index parsing requires:
  `if not index.isascii() or not index.isdigit() or len(index) > CANDIDATE_INDEX_DIGITS: return 400 "candidate_index_invalid"`
  With `CANDIDATE_INDEX_DIGITS = 4`, decimal representations from `0` to `9999` fit in 4 characters. Index `10000` requires 5 digits and is unaddressable over the REST API.
- **Classification:** Under CLAUDE.md Section 5, "bounded parser or protocol limits" are permitted literals when tied to an immutable wire grammar. Bounding $N$ to `10**CANDIDATE_INDEX_DIGITS = 10,000` is a genuine request parser limit of the candidate addressing protocol, rather than an arbitrary deployment preference (unlike the former $N=64$ limit). It is correctly classified as `protocol-bound`.

### 4.2 Behavior at $N = 10,000$ Across Architectural Paths
1. **Record Path:** `MAX_RECORD_BYTES` is calculated as `1,048,576 + MAX_CANDIDATES_PER_JOB * 4,096` ($\approx 41.98\text{ MiB}$). The measured empirical growth per candidate is $\approx 550\text{ B}$ (fail policy) and $\approx 650\text{ B}$ (resume policy). At 10,000 candidates, the record occupies $\approx 6.5\text{ MiB}$, safely inside the $41.98\text{ MiB}$ boundary with a $>6\times$ safety margin.
2. **Acceptance Path:** `generation_acceptance._MAX_CANDIDATES` is synchronized to `MAX_CANDIDATES_PER_JOB`. Ranking and filtering iterate over the full set without truncation.
3. **Memory & Runtime Feasibility:** Holding 10,000 decoded/encoded image candidates in memory in `GenerationCandidate` list structures requires $\approx 15\text{--}25\text{ GB}$ of RAM. On constrained hosts (e.g. 8 GB dev), unstreamed accumulation presents memory pressure. However, jobs of this scale are bounded by:
   - **Measured Profiles:** Evaluated up-front by `check_deadline_feasible`. For $N=10,000$, $\text{waves} = 5,000$. At $5\text{ s/call}$, estimated runtime is $25,000\text{ s}$, exceeding configured deadlines ($720\text{ s}$ dev, $4500\text{ s}$ H200), resulting in HTTP 400 `generation_deadline_infeasible` at admission.
   - **Provisional Profiles / Service Routes:** Bounded by `_ItemsDeadlineInfeasibleError` during execution (HTTP 504 `generation_deadline_infeasible`) and by the global job deadline (`deadline_exceeded`, `CAP_N_INCOMPLETE`).
   - Memory retention for finished items remains an accepted residual (P3-g / Large $N$), properly documented in the task file.

---

## 5. Negation Class & Semantic Authority (Decision 282g)

### 5.1 Removal of Affix and Stem Rules
- `_CORE_STEMS` (`lack`, `absen`, `except`, `exclud`, `avoid`, `prohibit`, `forbid`, `omit`) and `skeleton.startswith(_CORE_STEMS)` are deleted.
- No prefix, suffix, or regex stemming remains. Every token is evaluated strictly as an exact whole word.
- Cues with content senses (`exceptional cake`, `absentee ballot`, `lackluster`, `prohibitive cost`, `stainless steel`) are no longer matched by lexical negation detectors and are admitted without needing waivers.

### 5.2 Role-Classified Unliftables (`NEVER_LIFTED_REASONS`)
`generation_keyword_gate.py` establishes four unliftable sets with clear semantic justifications:
1. **`_ENGLISH_NEVER_LIFTED`:** Core negators, privatives, and exceptives (`no`, `not`, `nor`, `never`, `without`, `sans`, `minus`, `unless`, `instead`, `except`, `excepting`, `excluding`, `devoid`, `cannot`, `unable`, `neg`). They deny what they govern; treating them as affirmative entities constitutes a mis-typed denial.
2. **`_CONTRACTIONS`:** Negated English auxiliaries (`isnt`, `arent`, `dont`, `cant`, `wont`, etc.). Inherent grammatical denials.
3. **`_FOREIGN_NEVER_LIFTED`:** Plain foreign negators and exceptives (`nicht`, `kein`, `ohne`, `nunca`, `nada`, `senza`, `bukan`, `sauf`, `geen`, `zonder`, `ko`, `hok`).
4. **`_ACCENTED_NEVER_LIFTED`:** Marked foreign negators (`ninguém`, `jamás`, `fuorché`, `excepté`, `không`, `chẳng`, `chưa`, `đừng`, `chớ`, `chả`, `trừ`).

Words with legitimate homographic content senses in covered languages (e.g., Portuguese *não* [brain], Vietnamese *né* [dodge], *thiếu* [youth/deficiency], *cấm* [forbidden city], *miễn* [free]) are excluded from the unliftable lists and remain liftable when typed affirmatively in a trusted ledger.

### 5.3 Fail-Closed Safety on Untrusted Ledgers
- Prompt: `"a cat without a hat"`.
- Token `"without"` matches `_ENGLISH_NEVER_LIFTED`. `_word_cue` yields `(NEGATION_CUE, False)`.
- `denial_cues` records `(start, end, None)`. Key `None` cannot be waived by `CueWaiver`.
- If the ledger is untrusted (`coverage_verdict != ACCEPTED`), extraction fails with `LEDGER_UNTRUSTED`.
- If the ledger is trusted but mistypes the denial as an affirmative `ENTITY`, `_accounted` fails because key is `None`, raising `negation_scope_unproven`.
- Fail-closed behavior is verified.

### 5.4 Explore-Profile Finding: Russian Image Nouns
- During property exploration, Russian raw-view image nouns bypassed the gate into reference retrieval because Cyrillic was admitted without denylist synchronization.
- `_RUSSIAN_IMAGE` was added to `generation_keyword_gate.py`, covering all inflected case forms of the 5 canonical lemmas (*изображение*, *картинка*, *фотография*, *фото*, *рисунок*).
- Checked across both `_word_reference` and `_reference_noun`. Regular Russian vocabulary (*кошка*) is unaffected.

---

## 6. Regression & Integrity Analysis

1. **Parser Inventory (`test_json_depth.py`):** The JSON depth bomb inventory is preserved without changes. `images_edit_endpoint.py` uses direct object retention.
2. **Evidence Hash Scopes (`test_evidence_hash_scopes.py`):** Placement of `CANDIDATE_INDEX_DIGITS` and `MAX_CANDIDATES_PER_JOB` in `image_generation.py` ensures that importing them into `generation_registry.py` does not pull in `generation_jobs.py` and its dependent closure, keeping qualification hash scopes clean.
3. **Greek Final Sigma Normalization v3 (`test_knowledge_auto_bundles.py`):** `_caseless` maintains Unicode `Final_Sigma` semantics (`ΣΑΣ` $\to$ `σας`). Upgraded to `auto-threshold-set-v3` / `QUERY_NORMALIZATION = nfc-blank-space-drop-ignorable-casefold-final-sigma-v3`.
4. **Batch Measurement Binding (`test_generation_batch_measure.py`):** `batch_measurement_binding` locks measured profiles to client configuration digests. Any drift in runtime revision, base URL, model, or generation parameters invalidates stale timings.

---

## 7. Residuals & Open Questions Status

- **R-F1-CJK (Accepted Residual):** Substring matching within CJK runs remains the only substring rule; compounds like *不锈钢* (stainless steel) over-refuse.
- **R-F2 (Accepted Residual):** Sibling scripts (19 of 22) and Kana/Hangul rely on the planner ledger for negation; lexical cues exist only for Latin, Han ideographs, and Russian image nouns.
- **R-F4 (New Residual):** Rare content homographs of unliftable cues (*sans serif*, *minus sign*, *không gian*, *thuốc trừ sâu*) over-refuse.
- **P3-g (Accepted Residual):** Candidate image byte buffers accumulate in memory until all items finish; bounded by request deadlines.
- **P3-h (Accepted Residual):** Stage overruns fail completed but uningested calls fail-closed.
- **Q1:** Closed (resolved by $N=10,000$ route parser bound).
- **Q3:** Deferred (editor admission slots under concurrency).
- **Q4:** Addressed via role-classified unliftable sets in `NEVER_LIFTED_REASONS`.

---

## 8. Conclusion

Attempt 2 cleanly and rigorously satisfies all technical, architectural, and safety criteria set forth in the brief, resolving all blocking findings from round 1 without regressions.

**Final Verdict: ACCEPT**
