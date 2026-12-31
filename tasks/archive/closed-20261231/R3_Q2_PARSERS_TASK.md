> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-Q2-PARSERS: closed failure reasons for the other `reply_invalid` parsers

Decision 449 (user "2 cả 3 nha"); R-261 (automatic judge diagnosability). Branch `r3-q2-parsers-20261022`, base `08ee75e6`. Role: implementer (dev-large). No commit by the implementer.

## Task brief

- **Goal:** `generation_reference_verification.py` (`vlm_reply_invalid`) and `merged_vlm_equivalence.py` / `merged_vlm_edit.py` (`equivalence_reply_invalid`) record a closed reason code plus a redacted, bounded excerpt, by reusing the route-A machinery.
- **Done check:** see "Finish line".
- **Scope:** `route_a_reply_failure.py` (generalise, not copy), `generation_reference_verification.py`, `merged_vlm_equivalence.py`, `merged_vlm_edit.py`, `config.py` (two settings), the profiles that declare the blocks, `configs/README.md`, tests, docs. NOT `claude_client.py`, NOT `requirement_planner.py`, NOT `route_a_reply_capture.py` behaviour.
- **Run limit:** CPU only, no network, no paid call, no GPU, no model load.
- **Trivial:** no.

## Step 0

### Research evidence (source-verified at base `08ee75e6`)

| Question | Source | Finding |
|---|---|---|
| What does route A reuse? | `route_a_reply_failure.py` (`redact`, `build_excerpt`, `reply_failure_row`), `route_a_credential_shape.py`, `concept_selection_schema.py:153-175,262-290` | Leaf modules. `reply_failure_row` accepts only `REPLY_FAILURE_CODES` (route-A fields `keys/picks/relations`) and falls back to `response_unclassified`, so it needs an allowed-codes parameter, not a copy. |
| Does the text exist when the parser fails? | `generation_reference_verification.py:508-516` (`reply.content`), `merged_vlm_edit.py:578-584` (`second.content`) | Yes, in hand in both parsers, on the local Qwen path. No capture wrapper is needed there. |
| Is there a Haiku path to either parser? | `generation_pipeline_runtime.py:1410` (`qwen_reference_verifier(verification_context/audit_context)`, the only verifier factory); `merged_vlm_service.py:279` (`QwenMergedTransport` is the only `complete_text` transport); `configs/overlays/claude-haiku-primary-arm.example.yaml:34` (`candidate_check: structured_only`) | **No.** The reference verifier is local-Qwen only. The equivalence check runs only under `structured_then_vlm`, which no committed profile selects, and the Haiku merged call (`claude_merged_primary.py`) is the planner call, not `complete_text`. |
| Where do the failures land today? | `generation_references.py:338` `GenerationReferenceVerificationRecord` (`failure: str`, `reply_sha256s`; built by `build_generation_bundle`, so **hash-bound** into `bundle.sha256`); `ReferenceVerificationResult.evidence` (`:174`, a run-record summary dict, not hash-bound); `merged_vlm_edit.py:126` `MergedEditRewriteEvidence` (`extra="forbid"`, `reason: RegistryId`, precedent `check_calls` with `exclude_if None`) | The bundle must not change for old jobs. The excerpt goes only into non-bundle evidence. |
| Which digests contain the touched files? | `flux2_private_http.py:326`, `gemini_reference_smoke.py:237`, `images_edit_served_evidence.py:334`, `qwen21_qualification.py:439` list `merged_vlm_edit.py` and `merged_vlm_equivalence.py` | Four qualification reports go stale (see list). `generation_reference_verification.py` and `generation_references.py` are in none of those lists (grep). |

### Unknowns and failure modes

1. Which evidence object is hash-bound for `MergedEditRewriteEvidence` (read at step 1; if bound, the excerpt goes to a side record, not the model).
2. Excerpt leaks: a reply can echo the prompt, a reference `subject`/`keywords`, or a credential. The system text, the sent payload and the keys in `echo` are redacted before the byte cut, as in route A.
3. The reference-verifier prompt carries the user's request text and requirements; a reply echoing them stores user text. Redact the sent `user_text` (the payload), as route A redacts its sent payload.
4. Old records and old bundles must parse unchanged (new fields optional with `exclude_if` None; a version field on the new record).
5. `parse_verdicts` returns `None` with no reason; a code-returning variant must give the same accept/reject decision (pinned by a Hypothesis equivalence test).
6. Haiku wrapper pattern has no consumer for these two parsers (above). Building one is a new cloud call path (a ledger role, decision 316/412-style approval), outside this brief.

### Questions (at most 5, ranked; recommendation first)

1. **Haiku path.** Neither parser can receive a Haiku reply today. Recommendation: do NOT add a Claude transport. Make the recording seam provider-neutral (`code`, `text` in, evidence out), implement and test the local-Qwen path (text in hand), and test the Claude pattern only as far as it exists: `capturing_client_factory` already yields `(code, text)` and a labelled double feeds the same seam. List "Claude transport for the reference verifier / equivalence check" as a follow-up needing your decision. OK?
2. **Where the excerpt is stored.** Recommendation: only in non-hash-bound evidence (`ReferenceVerificationResult.evidence["reply_failure"]`, and an optional `reply_failure` on `MergedEditRewriteEvidence` if step 1 shows it is not bound; otherwise a side record keyed by `reply_sha256`). The hash-bound `GenerationReferenceVerificationRecord` and review bundles keep their shape, so no bundle hash changes. OK?
3. **Cap shape.** Recommendation: one required key per role (`generation_pipeline.retrieval.reference_verification.reply_excerpt_bytes`, `merged_vlm.reply_excerpt_bytes`), 512 in every committed profile. Each block already owns its role's evidence settings and is validated alone; a shared top-level key would add a third home and a cross-block consistency rule. Cost: two keys instead of one. OK?
4. **Code vocabulary.** Recommendation: the six generic parser codes (`reply_too_large`, `not_json`, `json_too_deep`, `duplicate_key`, `non_finite_number`, `not_object`) and `response_unclassified` are shared; each role adds its own closed schema codes (reference verifier: `schema_violation:verdicts|entry|reference_id|verdict|reason|coverage`; equivalence: its existing `EquivalenceReplyCode` set). Route A's `REPLY_FAILURE_CODES` stays byte-identical. OK?
5. **Other sites** (below): implement none now; the follow-up list gives the exact change. Several are live (reference verification, count removal, SAM count route, region replan), but they differ in shape. OK?

### Where `reply_invalid` lives, and what the 8 GB and H200 flows hit

Live = enabled in the committed `dev.yaml` (8 GB) and `linux-h200.yaml` (H200); source: those two files.

| Site | Code | Same shape (text in hand, parser returns no reason)? | Live in both profiles |
|---|---|---|---|
| `generation_concept_selection.py` (route A) | `reply_invalid` + `reply_failure` | done | no (overlay only) |
| `generation_reference_verification.py:516` | `vlm_reply_invalid` | yes (`reply.content`) | **yes** (`reference_verification.mode: "on"`) |
| `merged_vlm_edit.py:584` / `merged_vlm_equivalence.py` | `equivalence_reply_invalid` | yes, and the parser already has a closed code | no (`candidate_check: structured_only` everywhere) |
| `audit_service.py:770` | `count_removal_reply_invalid` | partly: `QwenClientError.code` is closed, raw replies are already persisted redacted (`_persist_raw_responses_redacted`) | **yes** (`automatic_count_removal.enabled: true`) |
| `sam_count_route.py:484` | `sam_concept_reply_invalid` | partly: `request_validated` raises with `raw_responses`; only the digest is kept | **yes** (`source_counter: sam`) |
| `count_source_counter.py:399` | `counter_reply_invalid` | partly (same client shape) | no (`source_counter: sam`) |
| `region_replan.py:41`, `correction_gate.py:777,804` | `reply_invalid` (attempt detail) | no: the planner path (`AuditExecutionError.code`, closed already); the detail is a `Literal` | **yes** (`region_replan_max_attempts: 1`) |
| `auto_reference_negation_judge.py:214` | `vlm_reply_invalid` | yes | no (`negation_judgement.mode: word_list`) |
| `editor_placed_exterior.py:300` | `editor_placed_exterior_reply_invalid` | yes (`content` in hand) | not verified (no profile key found by grep) |

### Plan

1. **Generalise the redaction row.** `reply_failure_row(code, text, cap, forbidden, *, allowed=REPLY_FAILURE_CODES)` (default keeps route A byte-identical); a role-neutral pydantic `RoleReplyFailure` (schema version 1, closed `code` checked against the role's set, same excerpt/digest/credential-shape validators as `ReplyFailureRecord`, which is imported or subclassed, not copied). Route A tests stay green unchanged.
2. **Reference verifier.** `parse_verdicts_with_code(content, ids) -> (verdicts, code)`; `parse_verdicts` becomes a wrapper (same accept set). `_Verification.ask` keeps `failure="vlm_reply_invalid"` (the hash-bound string is unchanged) and stores `reply_failure` (role, code, excerpt) on the run, surfaced in `ReferenceVerificationResult.evidence`. Redact the sent `user_text`, `system_text` and the reference `subject`/`keywords`.
3. **Equivalence check.** `EquivalenceReplyError.code` already closed; add `schema_violation` detail only where the code is coarse (`pair_ids` stays mapped to `equivalence_pairing_invalid`). The `_judge` result carries `(reason, reply_failure)`; `MergedEditRewriteEvidence.reply_failure` optional, omitted when None (or side record per Q2).
4. **Config.** The two required keys, `ge=0`, in the settings classes, the committed profiles, `configs/README.md`, the config-effect allowlist and the depth inventory fixture.
5. **Tests** (below), then docs once at acceptance, then Configuration audit, mutants (3-10), self-review.

### Finish line (all checkable)

- Route-A tests unchanged and green; new tests green; `ruff format --check`, `ruff check`, `mypy` on changed `src` files clean (quoted).
- A `vlm_reply_invalid` job record shows `reply_failure.code` and an excerpt of at most the profile cap; the old string and old bundle bytes/hash are identical (golden hash test).
- An old (no `reply_failure`) evidence record still parses; a record with a credential-shaped excerpt is refused.
- Every new key is in all committed profiles, with an override test and a refusal test (missing key, negative value).
- Follow-up list for the sites above is in the completion report with the exact change per site.

### Configuration impact

| Value | Schema | Profile source | Note |
|---|---|---|---|
| `generation_pipeline.retrieval.reference_verification.reply_excerpt_bytes` | `GenerationReferenceVerificationSettings`, `StrictInt ge=0`, required (the class refuses a missing field) | `dev.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `evaluation/r3-gen-8gb*.example.yaml`: 512 | 0 keeps code and digest, no excerpt |
| `merged_vlm.reply_excerpt_bytes` | the merged-VLM settings class (`ge=0`, required) | every profile with a `merged_vlm` block (about 25 files; 512) | inert while `candidate_check: structured_only`, still required (no hidden default) |
| Model, provider, endpoint, device, dtype, workers, batch, retries, deadlines, paths, lifecycle | unchanged | unchanged | no call, no new process, no new path |

Retained literals to classify at handoff: the JSON/escape caps are `protocol-bound`; the code vocabularies `protocol-bound`; `REDACTED` `protocol-bound`; `_MAX_RESPONSE_CHARACTERS` (65 536) `safety-bound` (bounded parse); template ids/digests `artifact-bound`.

### Fail-closed invariant

- No credential is stored. Allowlist: an excerpt exists only when the text passed `redact` and `credential_shaped` is false on the result; otherwise the whole excerpt is `[redacted]`; the schema refuses a credential-shaped excerpt on read and write.
- The code set is closed per role. A code outside it becomes `response_unclassified`, never an invented string. The record schema refuses an unknown code.
- No excerpt without a cap above 0; the excerpt never exceeds the recorded cap (checked on write and read); the full-reply digest stays the existing `reply_sha256`.
- Sent prompt text, payload, reference subjects/keywords are redacted before the byte cut.
- A local reply in hand needs no capture wrapper; a Claude reply is used only when `capturing()` vouched for it (no key form), as in route A.

### Test list (CPU, doubles labelled)

- Hypothesis (explore profile for hunting; derandomised `ci`): (a) `redact` never returns a string for which `contains_key` or `credential_shaped` is true, over generated keys with random case, `\uXXXX`/`\/` escapes, zero-width and space splits, and doubled escapes; (b) a forbidden fragment never survives, also JSON-escaped; (c) `build_excerpt` is at most the cap in UTF-8 bytes and valid UTF-8 at any cap; (d) `parse_verdicts_with_code` accepts exactly the same inputs as the old `parse_verdicts` (kept as a reference oracle in the test); (e) every code returned is in the role's closed set.
- One test per reference-verifier code and per equivalence code (input -> code); the unchanged `failure` string and the golden bundle hash; old-record parse; credential-shaped excerpt refused; cap override (0, 64, 512) and refusal (missing, negative, non-int) for both keys; prompt echo (system text, user payload, reference subject) redacted at the cut edge; v1 reply excerpt absent.
- Haiku seam: labelled double SDK client through `capturing_client_factory` -> `(code, text)` -> the same row builder (text dropped when it holds the key). No live call.
- Local Qwen path: a labelled `ReferenceVerifyCallable` double and a `complete_text` double return invalid content.
- Profile test: every committed profile that declares either block carries the key (loads and validates).
- Targeted mutants (3-10, scratch copy): drop redaction of `user_text`; allow unknown code; cap off by one; wrapper accept-set drift; `failure` string changed; credential check removed.

### Stale reports and hash scopes (after merge only)

- `merged_vlm_edit.py` and `merged_vlm_equivalence.py` are implementation-digest members of the `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification` reports: those four reports need requalification; pinned digests in their tests move.
- Configuration digest of every profile that gains a key (about 25 files for `merged_vlm`, 6 for `reference_verification`); run-439 evidence keeps its own value.
- `tests/fixtures/r3_depth_inventory.json`, `tests/support/config_effect_allowlist.py`.
- Not stale (by design): the generation bundle hash and `GenerationReferenceVerificationRecord`, review-bundle hashes, route-A record versions, `ARM_ROLE_WINDOWS`, the arm manifest.

### Follow-up list (exact change, not in this task; PM answer Q5)

Order: how often the site fires per job is not measured here (no run counts were read); the order below is by position in the flow (every job first, conditional last) and is an assumption. The run-439 job records would give real counts per code once route-A evidence exists.

| # | Site (live in 8 GB + H200) | Exact change |
|---|---|---|
| 1 | `correction_gate.py:777,804` + `region_replan.py:41` (planner/audit reply, every correction job; re-plan only after an out-of-region result; `region_replan_max_attempts: 1`) | Today `detail` is the `Literal` `reply_invalid` and the `AuditExecutionError.code` is already closed. Widen `AttemptDetail` with the closed `MALFORMED_AUDIT_CODES` (new versioned `RegionReplanEvidence`), no excerpt (the text is the planner's reasoning and the raw artifacts are already persisted redacted by `audit_service`). |
| 2 | `audit_service.py:770` `count_removal_reply_invalid` (`review.automatic_count_removal.enabled: true`) | The branch already persists redacted raw responses (`_persist_raw_responses_redacted`). Add `reply_failure_row(error.code, error.raw_responses[-1].content, cap, (prompt texts), allowed=<count-removal codes>)` to the refusal record and a `reply_excerpt_bytes` key to `automatic_count_removal`; new versioned record, old records still parse. |
| 3 | `sam_count_route.py:484` `sam_concept_reply_invalid` (`source_counter: sam`) | Same call with `replies[-1].content` and `parse_concept_reply`'s code (a code-returning variant, as `parse_verdicts_with_code`); keep the digest; add the key to the SAM count route block. |
| 4 | `count_source_counter.py:399`, `auto_reference_negation_judge.py:214`, `editor_placed_exterior.py:300` (not live in the committed profiles) | Same shape as the reference verifier: code-returning parser variant + `role_reply_failure` with a new role subclass; one cap key per block. |
| 5 | Claude transport for the reference verifier / equivalence check (decision 236 route) | Needs a decision (new cloud call path, ledger role, budget). The seam already takes a `ReplyCapture` (`ReferenceVerifierError.capture`; `role_reply_failure(capture=)`); the equivalence `_judge` would pass the capture the same way. No parser change. |
| 6 | `qwen_reference_verifier` client-level failures (`vlm_<client code>`) | The `QwenClientError.raw_responses` text is in hand; pass the last one as `capture`-like to give those failures an excerpt too (not a `reply_invalid` path, so left out here). |

## PM answers (go received)

- **Q1 yes** (decision 450: every VLM feature is provider-neutral; Haiku is only a model name). Seam + local-Qwen path built; the Claude path is proven through the seam with labelled doubles; no Claude transport added; the seam also serves a future Claude verifier route (decision 236) with no parser change.
- **Q2 yes** (excerpt only in non-bundle evidence). **Q3 yes** (one required key per role; 512 in base profiles; 16384 in the R3 run overlays, decision 452 measurement mode; one-line note in each). **Q4 yes** (`allowed=`; route A's set byte-identical). **Q5 yes** (no other site now; follow-up rows below).
- **Run overlays that carry 16384 (decision 452):** `configs/overlays/route-a-generation.example.yaml` (reference_verification and, raised from 512, concept_selection), `configs/overlays/route-a-generation-context.example.yaml` (same two), `configs/overlays/claude-haiku-primary-arm.example.yaml` (`merged_vlm`, inert while `candidate_check: structured_only`). Choice of these three is mine (PM named "the R3 run overlays"); raising route A's own key in the two route-A overlays follows 452's "store the whole redacted reply" and is flagged for the PM.
- Deviation from Q4's wording: the equivalence role records the generic JSON codes (`reply_too_large`, `duplicate_key`, ...) instead of a bare `not_json`/`response_too_large`; `EquivalenceReplyError.code` (the contract code) is unchanged, a new `failure_code` carries the finer one.

## Steps (progress log; resume from "Next")

1. Leaf `reply_failure_evidence.py` (per-role closed code sets, versioned `RoleReplyFailure` over route A's `ReplyFailureRecord`, `role_reply_failure`, `vouched` seam). Route-A edits: `reply_failure_row(allowed=)`, `ReplyFailureRecord.allowed_codes` ClassVar, `read_strict_reply(max_bytes=)` (and `surrogatepass` on the size check, so a lone-surrogate reply is measured instead of raising).
2. Reference verifier: `parse_verdicts_with_code` (same accept set, pinned by a Hypothesis oracle test), `ReferenceVerifierError.capture`, `ReferenceVerificationResult.reply_failure`, evidence key `reply_failure`; `failure` string and bundle bytes unchanged.
3. Equivalence: `EquivalenceReplyError.failure_code`, `MergedEditRewriteEvidence.reply_failure` (omitted when None), `MergedVlmService.reply_excerpt_bytes`.
4. Config: `reply_excerpt_bytes` (required, `ge=0`) in `GenerationReferenceVerificationSettings` and `MergedVlmSettings`; 512 in 6 + 24 committed profiles (30 inserts), 16384 in the three overlays; fixtures and the nine profile-digest pins updated.
5. Tests: `test_reply_failure_evidence.py`, `test_reference_verify_reply_failure.py`, `test_equivalence_reply_failure.py`, `test_reply_excerpt_profiles.py` (all passing); docs: N085, `configs/README.md`, `docs/generation-pipeline.md`.

Disclosure: the bulk edits (YAML inserts, digest re-pins, first source edits) were applied with scratch Python scripts under `.tmp/q2/`, not with Edit/Write (footer rule 15 says Edit/Write for tracked files); `ruff format` / `ruff check --fix` also rewrote tracked files. Contents were checked by `git diff` afterwards.

6. Review fixes: the depth inventory fixture lost the `parse_verdicts` row (the reader is now `read_strict_reply`); the four evidence-scope lists gained `reply_failure_evidence.py` and `route_a_reply_failure.py` (closure test); a record that cannot be built (`ValueError`) never changes the refusal (two tests).
7. Docs once: N085, `docs/note/README.md`, `configs/README.md`, `docs/generation-pipeline.md`, `prompts/vlm/merged-vlm-equivalence.md`, `implementation-notes.md`.

## Fix round 1 (review `sonnet-q2-parsers-rev/001`; decisions 449, 450, 452, 112)

Bug class: a credential split by a gap leaves its tail behind, because the span patterns need an unbroken token and `credential_shaped` needs a prefix. Plan:
1. `route_a_credential_shape.fold`: escaped `\n \r \t` count as gaps; every dash variant (category Pd, U+2212) and `/` fold to `-` (so `sk\/ant\/` and U+2011 are one shape). `credential_shaped` also tests a gap-split bearer token (digit required).
2. `route_a_reply_failure.redact`: when the original holds a key or bearer shape once gaps are removed AND a run of 6 or more token characters directly follows a marker (gaps removed), the whole text is redacted. A run under 6 is not a recoverable key tail (the property's own threshold); a short word after a redacted key is kept, as the existing tests require.
3. Reference verifier: the reference `subject` and keyword queries of the sent group join the forbidden fragments.
4. Tests: gap-form x split-position Hypothesis property (no 6-run of the body survives), sibling cases, lone-surrogate test, subject/keyword echo test; `configs/README.md` route-A overlay value 16384.

Result (steps 1-4 done; `claude_client.py` and `requirement_planner.py` untouched, `git diff --stat` empty for both; route A's code set and call behaviour unchanged):
- Checks: 810 passed (ci profile: the earlier focused set plus `test_generation_concept_selection`, `test_evidence_hash_scopes`) before the last test-only edit; 399 passed (`--hypothesis-profile=explore`, the reply tests, profiles, hash scopes) on the final bytes. `ruff format --check`: `5 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on the 3 changed src files: `Success: no issues found in 3 source files`.
- Mutants (9, scratch copy, `-x`, 3 reply test files): M1 tail check dropped, M2 run length 13, M3 run length 1, M4 dash folding off, M6 bearer split off in `credential_shaped`, M7 bearer tail check off, M8 subject/keyword echo dropped, M9 `surrogatepass` dropped: all KILLED. M5 (escaped `\n` not a gap) SURVIVED first; a `fold` test plus a 5-character-remainder case now kills it (re-run: KILLED).
- Tail rule limit: a remainder under 6 characters after a redacted split key stays (the property's threshold, and `key after` keeps its word); a bearer needs a digit for the whitespace-stripped shape in `credential_shaped`.
- Subject and keyword queries are now redacted as whole fragments anywhere in the excerpt (no length floor); a one- or two-character subject would blank those letters.
- `route_a_credential_shape.py` changed (already in the four evidence-scope lists, so the same four reports stay stale; pins pass). Escaped `\uXXXX` gaps are body characters of the unbroken token, so the context is kept there (no leak).
- Disclosure: the Edit tool turned `\u` escapes into literal characters once; replaced by `\N{...}` names. Scratch `.tmp/q2fix` removed.

## Fix round 2 (delta review `sonnet-q2p-delta/001`; decisions 449 ii, 450, 452, 130)

Bug class: a credential split by an invisible character or a short/digit-free first token leaves its tail. Changes (`route_a_credential_shape.py`, `route_a_reply_failure.py`, `test_route_a_reply_failure.py` only):
1. `fold`: gaps are decided by category (`Cc Cf Cs Co Cn Mn Me Mc`, which covers every variation selector and U+034F) plus the named fillers U+115F, U+1160, U+3164, U+FFA0, U+2800 (U+034F also named); `isspace` (all Zs, Zl, Zp, whitespace controls) is a gap unless `keep_space`. NFKD (twice around `casefold`) replaces NFKC, so a combining mark cannot compose into a letter the key shape misses. Addition beyond the brief: `Cc` (a NUL or ESC inside a token is the same class).
2. `_tail_left_behind`: for a key the anchor is the marker or the `sk-ant-` prefix itself, so a first token too short for the patterns (no marker) blanks the whole text when `key_split_shaped(original)` holds and 6+ token characters follow the anchor with gaps removed (no digit needed, any first-token length). Bearer keeps the marker anchor only: a digit-free `Bearer <words>` is indistinguishable from prose (`Bearer of bad news and more words`).
3. Tests: `GAP_FORMS` +24 forms (marks, selectors, fillers, Zs/Zl/Zp, controls, lone surrogate, Co, Cn, noncharacter); property bodies 8-60 characters with or without a digit and the independent `squashed` oracle widened; new `test_a_short_or_digit_free_split_key_redacts_the_whole_text` (8 cases), `test_prose_around_the_key_prefix_is_kept`, fold test for every gap.

Trade-off for the PM: a key prefix followed by 8+ token characters of plain words is now blanked (`sk\/ant\/ and a path`, stripped body `andapath`). The old test pinned that text as kept; it now uses `sk\/ant\/ and a pa` (body 7). Prose with punctuation within the first 8 characters, `key after`, hyphenated words, URLs, `Bearer of bad news`, a bare prefix and remainders under 6 are unchanged.

## PM acceptance (2026-10-22, decision 130 after two review rounds)

- **Fix round 2 was not re-reviewed.** Two review rounds were used (the first review plus delta 1). The PM replayed the delta reviewer's leak probes on the final bytes using a one-off PM probe script, deleted after use (decision 109). It ran `redact` on the reviewer's exact inputs:
  - 12 invisible-gap forms and 4 short or digit-free split keys: 0 leaks.
  - 4 prose controls: all kept.
- **Residual, accepted as fail-closed:** a `sk-ant-` prefix followed by 8 or more characters of plain words blanks the whole excerpt. No stricter prose discriminator is added, because over-redaction loses only diagnostic text and never leaks.
- **PM confirmations:**
  - Route A's cap is 16384 in both route-A overlays (decision 452).
  - The "run overlays" are the three named in this file.

Checks (limiter, `-n 2`, CPU): `ci` profile on the final bytes 483 passed (4 reply test files, `test_generation_concept_selection`, `test_evidence_hash_scopes`); the one `ruff format` after it only wrapped one line. `explore` on the property tests: 9 passed. `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on the 2 src files: `Success: no issues found in 2 source files`. Mutants (7, scratch copy, `-x`, `test_route_a_reply_failure.py`): Mn gap off, fillers off, key-prefix anchor off, NFKC, Cn off, space gap ignores `keep_space`, Cs off: all KILLED. `claude_client.py`, `requirement_planner.py` and the route-A code set unchanged. Not run: full suite, live/GPU/network. Scratch `.tmp/q2fix2` removed.

## Completion report

**Result.** Both parsers record a closed reason and a redacted, capped excerpt through one shared, provider-neutral seam; old records and every bundle hash are unchanged.

**Checks (each run once on the final bytes unless noted; limiter, `-n 2`, CPU only, doubles labelled).**
- Final focused run: 603 passed (new reply tests 4 files, `test_edit_model_check`, `test_merged_vlm_equivalence`, `test_auto_reference_off_golden`, `test_generation_reference_verification`, `test_json_depth`, `test_route_a_reply_failure`).
- Regression batches (before the last two small edits, which the final run covers): batch 1 = route-A, concept-selection, preflight, config, generation retrieval/pipeline/reference, merged-VLM and profile tests: 2310 passed, 37 skipped, 1 failed (`test_json_depth::test_closed_capability_inventory`, fixed, passes in the final run); batch 2 = the four qualification modules, capacity-one, merged-VLM hardening/cap/re-plan/authority, resume, config-effect gates: 663 passed, 3 skipped; `test_evidence_hash_scopes.py`: 15 failed before the scope-list edit, 93 passed after.
- `ruff format --check` on the 22 changed `.py` files: `22 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on 13 changed `src` files: `Success: no issues found in 13 source files`.
- Hypothesis (default `ci` profile): redaction (no key shape survives, forbidden fragment never survives incl. JSON-escaped, cap and UTF-8 validity, revalidation), seam (never returns unvouched text), parser accept-set equal to the old parser (oracle), every refused equivalence reply names a recordable code. `--hypothesis-profile=explore`: `not_run`.
- Mutants (12, scratch copy, focused tests, `-x`): all KILLED at first run: user_text not redacted; any route-A code accepted; cap off by one; capture credential code ignored; unvouched text kept; coarse equivalence code; JSON defect always `not_json`; evidence key dropped; duplicate id accepted; equivalence prompt not redacted; byte instead of character ceiling; `pair_ids` failure not recorded.
- `not_run`: full suite (CI), live/GPU/network/paid calls, Windows+Ubuntu CI dispatch, `--hypothesis-profile=explore`, the `wp8`/correction suites not touched by this change.

**Configuration audit.**

| Value | Validated path | Validation | Profile / example | Override test; refusal test | Class |
|---|---|---|---|---|---|
| `generation_pipeline.retrieval.reference_verification.reply_excerpt_bytes` | `GenerationReferenceVerificationSettings`, `StrictInt ge=0`, required | float, bool, negative, missing refused | 512 in 6 profiles; 16384 in `route-a-generation(-context).example.yaml` | `test_a_non_default_reference_verification_cap_reaches_the_settings`, `test_the_excerpt_follows_the_profile_cap_and_never_the_bundle` (0, 8, 64, 512, 16384), `test_every_reference_verification_field_flows_through_with_non_default_values`; `test_reference_verification_refuses_invalid_values`, `test_reference_verification_declares_every_setting`, `test_a_profile_without_a_cap_is_refused_not_defaulted` | configurable |
| `merged_vlm.reply_excerpt_bytes` | `MergedVlmSettings`, `StrictInt ge=0`, required (even while the check is off) | same | 512 in 24 profiles; 16384 in `claude-haiku-primary-arm.example.yaml` | `test_a_non_default_value_is_stored_and_the_rest_stay[reply_excerpt_bytes]` (16384), `test_the_excerpt_holds_the_redacted_reply_up_to_the_profile_cap` (20, 0, 16384), `test_the_merged_service_exposes_the_cap_the_edit_check_reads`; `test_an_invalid_value_is_refused`, `test_a_missing_key_is_refused` | configurable |
| Role code vocabularies, `REFERENCE_SCHEMA_FIELDS`, `EQUIVALENCE_CONTRACT_CODES`, `GENERIC_PARSER_CODES`, `CREDENTIAL_IN_REPLY`, `REPLY_FAILURE_RECORD_VERSION` | n/a | pinned by tests against route A / the capture wrapper / `EquivalenceReplyCode` | n/a | `test_the_generic_codes_are_route_as_...`, `test_the_equivalence_contract_codes_are_exactly_...` | protocol-bound |
| `4 * _MAX_RESPONSE_CHARACTERS` size ceiling in `parse_verdicts_with_code` (max UTF-8 bytes per character); `_MAX_RESPONSE_CHARACTERS` 65 536 (existing) | n/a | `test_the_size_ceiling_is_65536_characters_not_bytes` | n/a | boundary test | protocol-bound / safety-bound (existing) |
| Test fixture literals (512, 16384, caps in tests) | n/a | n/a | n/a | n/a | test-only |

No `defect`. Nothing else operational changed: no model, provider, endpoint, device, concurrency, retry, deadline, path or lifecycle value, no call, process or file outside the evidence record.

**Stale reports / hash scopes (after merge).** (1) `merged_vlm_edit.py`, `merged_vlm_equivalence.py` and the four scope-list owners `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` changed: the four qualification reports (inside the decision-448 A requalification set). (2) Configuration digests: the nine pinned profiles (re-pinned in `test_auto_reference_off_golden.py`; pre-change prefixes in its comment), the six reference-verification profiles, the 24 merged-VLM profiles and the three overlays; run-439 evidence keeps its own values. (3) `tests/fixtures/r3_depth_inventory.json` (row removed). (4) Not stale: generation bundle hash and `GenerationReferenceVerificationRecord`, review-bundle bytes, route-A record versions, `claude_client.py`, `requirement_planner.py`, `route_a_reply_capture.py`.

**Problems, risks, remaining work.**
- Needs PM confirmation: raising route A's own cap 512 to 16384 in the two route-A overlays (452 read broadly); which overlays are "the run overlays" (three named above).
- `read_strict_reply` size check uses `surrogatepass` (route-A behaviour change on a malformed input only).
- Deviation from Q4: finer JSON codes for the equivalence role (contract `code` unchanged).
- A 16 KiB excerpt per refused reply enlarges job records until the cap is chosen from observed lengths.
- Disclosure: bulk edits were applied by scratch Python scripts and `ruff --fix/format`, not only Edit/Write (footer rule 15).
- Follow-up rows: see the table above (live sites first by flow position, an assumption).

## Handoff

- **Current status:** implemented, self-reviewed, checks above; not committed (PM merges after run 439 with the 448 A requalification).
- **What was already done:** steps 1-7, 12 mutants, docs once, task file; scratch `.tmp/q2` removed.
- **What the next agent must do:** review the delta (reviewer: Gemini first per decision 377; this is not high-risk by the footer list, but the redaction/credential path is security-relevant, so two reviewers are the PM's call), merge, re-pin the digests of the merged profiles, requalify the four reports, then choose the cap from the observed excerpt lengths (decision 452) and lower the overlay values.
- **What must not be repeated:** the route-A redaction/capture work; the 12 mutants (replay only for changed lines); the regression batches on unchanged bytes.
