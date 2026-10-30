# T-RETRIEVAL-UNTRUSTED: approved-reference retrieval when the planner ledger is untrusted

## Brief header (decision 336)

- **Goal:** with an untrusted ledger, generation still retrieves approved references (hybrid BM25 + dense) from the raw prompt and sends them; the job stays `unverified` (decision 531, S25).
- **Done check:** `gen-vn-02`-shaped job (untrusted ledger, "Một bát phở bò nóng…") in a CPU double test retrieves and sends the approved reference with cap `ledger_untrusted` and no pass; "phở không hành" retrieves no scallion reference; all test sets in the brief pass.
- **Scope:** `generation_pipeline.py` (retrieval gate 3387-3399, `_prepare_prompt` 4141-4182), `generation_pipeline_runtime.py`, `generation_retrieval.py`, a new untrusted-keyword module, `config.py` (retrieval block), committed profiles, docs. One owner per file.
- **Run limit:** CPU doubles only; no GPU, network, paid call, Git write.
- **Trivial:** no.
- **R-IDs:** R-261, R-029, R-234, R-259.

## Step 0 (written 2026-10-30, nothing edited outside this file)

### 1. What exists (code-inspected, worktree 22249623)

- Retrieval is gated twice on trust: `generation_pipeline.py:3387` skips when `not trusted`; `generation_pipeline_runtime.py:529` builds `keyword_set` only for a trusted ledger; `build_generation_keyword_set` (`generation_retrieval.py:355`) and `extract_generation_keywords` (`generation_keywords.py:657`) return `ledger_untrusted` and no keyword.
- **A second gate hides behind the first:** `_prepare_prompt` (`generation_pipeline.py:4173`) sets `send_references=False` for an untrusted ledger. Lifting only the retrieval gate would retrieve references and then drop them (the exact defect S25 names). `fallback_prompt` (`generation_pipeline_runtime.py:933`, `enhance=False`) is the existing code-owned roster path to reuse.
- Acceptance already refuses an untrusted ledger (`generation_acceptance.py:1534`, `request is None` gives `ledger_untrusted`), so the "never passes" half exists; the smoke record shows the cap and reason codes.
- Smoke 517 `job.json` has no `merged_vlm` key: merged mode was off, so no raw-prompt concept source ran.

### 2. Research answers (from code; class: source-verified unless marked)

| # | Question | Finding |
|---|---|---|
| 1 | Query from the raw prompt without the planner | The wire keyword (`knowledge_auto_bundles.py:218`) is `requirement_id` + `entity` + `positive` + `query`; it needs no ledger object, only `ledger_sha256` (an untrusted ledger has one). BM25 side: the index is `exact_folded_vi_v1` (folded letter/digit tokens), so a window "pho bo" matches "phở bò"; dense side: the same window text is embedded by the service. The raw-prompt window builder exists: `concept_mentions.word_windows_v1` (windows of 1..N words, clause cues removed, no model). It runs in the knowledge service route `concept-retrieval-v1`, composed only with `merged_vlm` (`merged_concept_source.py`). Route A (`concept_selection`) cuts sentences by keyword `source_span` and binds picks only beside the merged call (`generation_pipeline_runtime.py:635-639`), so on this path it is `off` unless merged is on. **Assumption (not verified):** the service does not check `requirement_id` against a ledger; slice 1 reads `knowledge_auto_bundles.py` ingress and the service route to confirm. |
| 2 | Negation without a trusted ledger | Today: trusted ledger negative scope + gate cue tables (`generation_keyword_gate.denial_cues`, Latin incl. Vietnamese + CJK only; other scripts are `negation_scope_unproven`). Cue tables are per-language rules, so alone they violate S27 for new coverage. Model-based option that exists: `auto_reference_negation_judge.py` (correction side): the configured VLM answers `affirmed`/`negated`/`unknown` per keyword on the whole request text, fail-closed (only `affirmed` passes; any failure emits no keyword). Its template takes the trusted ledger, so the generation version needs a new code-owned template with request text + excerpts only. Plan: keyword retrieved only if (a) the existing cue scan flags nothing in its clause AND (b) the judge says `affirmed`; either failing excludes it. The judge on the 2B VLM is unmeasured: `not_run`; the L40S gate measures it. |
| 3 | Reference verifier | `verify_generation_references` needs `ledger`, `request_text`, `bound_ledger_sha256 == bundle.ledger_sha256` (`_bind_request`, 752); an untrusted ledger's own sha satisfies it. It sends request text + `ledger.requirements` (maybe empty) + each keyword subject and returns `keep`/`drop` per reference. It attests only that a reference shows its keyword's subject; it cannot attest the generated image, so the label stays `unverified`. Check in slice 1: `verification_user_text` with an empty requirements list, and `request_binding_mismatch` when the keyword set carries the untrusted ledger digest. |
| 4 | Config keys | See "Configuration impact". |
| 5 | Scopes and pins | See section 5 below. |

### 3. Unknowns and failure modes

1. Service ingress may reject synthetic requirement ids or require ledger-bound ids (research row 1).
2. Window keywords over-retrieve: every 1..N-word window is a candidate; the service's raw-cosine floor and the reference verifier are the only precision filters here, and the planner's entity typing is absent. Cap by `max_keywords`; measure on L40S.
3. Negation judge on a 2B VLM may answer `unknown` on most prompts (then nothing is retrieved: safe but S25 unmet). Not measurable on CPU.
4. Resume: the stored plan/bundle path (`_store_plan`) must restore the untrusted keyword set; a stored untrusted bundle must not be read as a trusted one.
5. `check_unreferenced_identity_finding` and `denied_texts` (`original_denied_texts`) call into the ledger; with an untrusted ledger they must stay fail-closed (negative scope unproven gives `None`).
6. Windows/Linux: no OS-specific code; the module is pure text + one VLM call.
7. Hooks/CI reading files: `test_config_key_effect` (new key must be read), `test_evidence_hash_scopes` (import closures), digest pins.

### 4. Questions for the user (product meaning only)

1. **Which reference does a window-keyword send when one concept is found by several overlapping windows?** Proposed: one concept, once (dedupe by approved record), counted against the existing `per_keyword_max_references`/`total_reference_limit`.
2. **If the negation judge cannot decide (`unknown`/failure), retrieve nothing (proposed, fail-closed) or retrieve and let the reference verifier decide?** Proposed: retrieve nothing, cap `negation_scope_unproven`; a negated concept in a generated image is worse than a missing reference.

(No more questions are the user's; all other choices below are PM-reviewable.)

### 5. Plan (slices; each ends with focused tests, two task-file lines)

- **S1 Verify assumptions (read-only):** service ingress/route for synthetic ids; `_prepare_prompt(enhance=False)` trust dependence; `verification_user_text` with empty requirements; the mention-window setting names in `config.py`. Output: Research evidence table rows.
- **S2 Settings:** `generation_pipeline.retrieval.untrusted_ledger` block, nullable and omitted from dumps while null (precedent `concept_selection`, `config.py:8630`, so profiles that keep it null keep their digest); `mode on` refused unless `retrieval.mode auto`, a negation judge VLM stage is named, and its stage deadline fits the job deadlines (as `concept_selection_fits_in_job`).
- **S3 Keywords:** new module `generation_untrusted_keywords.py`: windows from the existing mention builder on the raw prompt, cue scan, judge call, ranked `GenerationKeyword` list (`source="original"`, `ledger_requirement_id` synthetic, `query` through the existing gate, facets empty), `ledger_sha256` = untrusted ledger sha. Fail-closed allowlist, no per-language rule added.
- **S4 Judge template:** code-owned `generation_negation_judge` template (digest recorded), strict reply parser reusing the correction judge's wire checks; exact request-digest echo.
- **S5 Pipeline:** `runtime.plan` builds the untrusted keyword set when the block is on; pipeline gate 3387 retrieves (route A skipped, record `route_a: skipped_untrusted_ledger`); `_prepare_prompt` untrusted branch uses the `enhance=False` roster path and may send references; `ledger_untrusted` cap and the plain prompt stay; record key `retrieval.ledger_mode: "untrusted_prompt_windows"`.
- **S6 Profiles and docs:** every tracked profile declares the key (today's value: `null` in dev/8 GB/example profiles unless the PM sets `on`; `on` in `linux-h200.yaml` and `vast-route-a-local.yaml` only with PM go), repin digests, README/docs/prompts contract, implementation-notes entry, note under `docs/note/`.
- **Finish line (checkable):** (a) double test: untrusted ledger + approved reference gives `status: references`, `send_references: true`, cap `ledger_untrusted`, no automatic pass; (b) negation tests below pass; (c) config tests: override, refusal, key-effect; (d) listed suites green via the slot limiter; (e) ruff format/check and mypy once; (f) targeted mutants 3-10 on changed lines.

**Test sets to run (named):** `rg -l "configs/" tests` sweep; `test_config_key_effect`; `test_evidence_hash_scopes`; `test_json_depth`; digest pins `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`; retrieval/route-A: `test_generation_retrieval*`, `test_generation_references`, `test_route_a_*`, `test_generation_concept_selection`, `test_gemini_route_a_*`, `test_concept_*`, `test_merged_concept_source`; reference verifier: `test_generation_reference_verification*`, `test_claude_reference_verifier`, `test_reference_verifier_provider`, `test_reference_verify_reply_failure`; pipeline: `test_generation_pipeline*`; plus every test importing a changed module (compute with an import grep in S6).

**Evidence scopes and pins that move (prediction, confirm in S6):** `test_evidence_hash_scopes` closures for entry roots whose closure contains `generation_pipeline`, `generation_pipeline_runtime`, `generation_retrieval` or `config` (new module joins them; `config.py` must not import it, as for the negation judge); FLUX/Qwen requalification manifests that hash those modules; config digest pins only for profiles that set the block non-null (`test_auto_reference_off_golden` for `dev`/`linux-h200`, `test_vlm_provider_neutral` for overlays touched).

### 6. Fail-closed invariant (allowlist)

A reference is sent on the untrusted path only if ALL hold: `retrieval.untrusted_ledger.mode` is `on`; the keyword's window passes the cue scan; the negation judge returned a strictly valid, digest-bound `affirmed` for it; the service returned an approved record with its rights grant frozen in the bundle; the reference verifier kept it (or verification is `off` by profile). Anything else: no reference, a recorded closed reason. The job always carries cap `ledger_untrusted`; acceptance never produces a pass; the enhancer does not run; route A does not run.

### 7. Bug-class catalogue for the pre-mortem reviewer (fresh other-family agent)

| Class | Attacks to turn into attempt-1 tests |
|---|---|
| Negation / quantity | "phở không hành", "phở, không có hành", "no scallions", "without onion", "hành thì không", postposed/contrastive ("hành? bỏ"), "phở nhưng không bò", double negation, "zero bowls", count words ("hai bát", "2 bowls"), negation in a different clause than the concept, negation in a script with no cue table (Thai, Arabic): judge `unknown` retrieves nothing |
| Unicode / diacritics | "pho" vs "phở", NFC vs NFD, ZWSP inside "kh<ZWSP>ông", fullwidth/homoglyph cues, combining marks, `khong` vs `không` vs `khổng` (homograph), unaccented prompt with Vietnamese-only syllables |
| Identity / binding | synthetic `requirement_id` collisions, keyword/ledger sha mismatch, stored untrusted bundle replayed as trusted, judge reply for the wrong digest/id, reference from another job, rights grant missing or conflicting |
| Multilingual | CJK without spaces, mixed Vietnamese/English, RTL text, windows crossing script boundaries, prompt over the window limit (`window_limit_exceeded` refuses, never truncates) |
| Concurrency / lifecycle | judge call cancelled mid-flight, stage overrun leaves no half record, resume after judge, VLM stage released on drain |
| Protocol / platform | request version v1 only, no v3 pick, JSON depth bound on the judge reply (`test_json_depth`), CRLF prompts, Windows paths none |
| Failure paths | knowledge service down (capped `retrieval_unavailable`), judge down (nothing retrieved), empty result (text-only, not capped), reference verifier unavailable (all dropped) |
| Property tests (Hypothesis) | "a keyword whose clause holds any cue or whose judge verdict is not `affirmed` is never requested"; "no output keyword text is a substring of a negated span" |

## Configuration impact (complete before any runtime edit; proposed, PM to approve)

| Value | Schema + profile source | Today's value | Tests |
|---|---|---|---|
| `retrieval.untrusted_ledger` (nullable block; null = path off) | `GenerationRetrievalSettings` in `config.py`; every tracked profile declares it | `null` everywhere except profiles the PM turns on | omit-when-null digest test; refusal: block without a required field |
| `mode: off\|on` | same block | `on` only where PM says | override + refusal (unknown literal) |
| `max_keywords` (own cap, `>=1`, `<= retrieval.max_keywords` not forced) | same block | profile's `retrieval.max_keywords` | override, refusal (0, missing) |
| window parameters (words per window, negation scope, uncovered-script policy, unaccented-cue policy, window limit) | same block; names mirror the existing mention-window settings (read in S1) | the values of the knowledge profile | override + refusal each |
| `negation_judge`: `vlm_stage`, `timeout_seconds`, `unknown_policy` (`exclude` proposed; second literal needed so it is a real choice, see Question 2) | same block; stage must exist in the profile's VLM stages | `exclude` | override, refusal (missing stage, non-positive timeout) |
| `route_a: off\|on` on this path | same block | `off` | `on` refused unless merged mode is on |
| device, dtype, workers, endpoint, secrets of the judge VLM | inherited from the named VLM stage; no new key | n/a | covered by existing stage tests |
| Deadlines | the judge shares `deadlines.retrieval_seconds` or its own `timeout_seconds` (fit check against job deadline) | profile | validator test |
| Literals kept | reason codes and record keys (protocol-bound), judge template id/digest (artifact-bound), reply wire schema (protocol-bound) | n/a | classified in the audit rows |

## Task brief (template fields)

- **Responsible role / model:** implementer (this session, Sonnet 5.5, Step 0 only so far).
- **Preloaded skills:** config-audit (Configuration impact above).
- **Current status:** Step 0 written; waiting for PM approval. No source edit made.
- **Constraints:** no Git write, no GPU/network/paid calls, `ANTHROPIC_BASE_URL` unset, never touch `.secrets/`.
- **What must not be repeated:** do not lift only the retrieval gate (the `_prepare_prompt` gate would drop the references); do not add per-language cue words (S27); do not let any route set a pass.
- **Ignored evidence paths:** `runs/r3-smoke517-gen2/smoke517-gen2/gen-vn-02/` (read-only, Git-ignored): `job.json` caps and `lineage.skipped`.

### Research required before code

Answered above in section 2 (source-verified from this worktree). Open for S1: service ingress for synthetic ids; `_prepare_prompt(enhance=False)` with an untrusted plan; empty `requirements` in the verifier payload; mention-window setting names.

## Steps

(none yet)

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| (filled in S1 and later slices; section 2 holds the Step 0 answers) | | | | |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| (filled at completion) | | | | | |

## Handoff

- **Current status:** Step 0 only.
- **What was already done:** code inspection and this plan.
- **What the next agent must do:** S1 to S6 after PM approval.
- **What must not be repeated:** the inspection in section 1-2; re-read only the cited lines.
