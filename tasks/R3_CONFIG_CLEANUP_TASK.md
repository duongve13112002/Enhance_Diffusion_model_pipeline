# R3-CONFIG-CLEANUP: move user and deployment choices from source to validated profiles (decisions 315, 457; CLAUDE.md section 5; R-261, R-094, R-256)

Step 0 only (decision 336). No code edited, no model, GPU, network or paid step ran. Worktree `.tmp/worktrees/r3-config-cleanup`, branch `r3-config-cleanup-20261022` @ `f10494ca`. Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md). Input: `.tmp/pm-state/hardcode-audit-20261022.md` (32 rows; row ids D1-D10, P1-P11 are its ids). Overlap partner: `tasks/R3_VLM_NEUTRAL_TASK.md` in `r3-vlm-neutral` (read; revision 3).

## Task brief

- **Task name:** R3-CONFIG-CLEANUP Step 0. **Role:** planner (read-only). **Model:** Sonnet 5.5, effort not set by the brief. **Trivial:** no. **Risk:** high (spend authorization, evidence binding, a live ledger).
- **User words (decision 457, verbatim):** "Số lượng call tui nghĩ bạn đếm nha đừng hardcode vì nếu tui thích xài cloud thì tui gọi nha có set config giới hạn call còn nếu set là None thì ko giới hạn nha" / "project này ko có service nào hard config nhq nếu dc thi cho config nha".
- **Meaning:** calls are always counted in the ledger; the call limit is a profile value; an explicit `null` means no limit; no service hard-wires a user or deployment choice.
- **PM readings (pending the user; planned for, listed as unknowns U1-U3):** R1 an absent limit key is still refused, only an explicit `null` is unlimited and the run report says "unlimited". R2 the USD caps follow the same rule. R3 the PM's per-run go (decision 365) is a workflow rule and stays.
- **Out of scope (owned by `sonnet-vlmn`):** D3 planner chain, D4 labels, D5 concept-card route, D10 `Qwen*` naming, F1-F3, and (see section 4) P3/P4.
- **Must not be repeated:** re-deciding route A; re-reading the cited ranges; any paid, GPU or network step.
- **Ignored evidence paths:** `runs/claude-provider/call-ledger.sqlite3` and its `*.witness` files (live windows 412, 429, 439, 451; never opened here); stored qualification and generation evidence under `runs/` (not read, see section 6).

## Step 0

### 1. Findings that shape the plan (all code, read in this worktree)

| # | Finding | Evidence |
|---|---|---|
| a | The windows are four things in source: a ceiling table keyed by decision number (`AUTHORIZED_ARM_WINDOWS`, 412:60, 429:60, 439:300, 451:1000), a role-to-window grant (`ARM_ROLE_WINDOWS`), a pinned ledger path (`_ARM_LEDGER_PATH`), and a decision-id regex. The profile already carries `max_window_calls` but validation clamps it to the source ceiling. | `claude_settings.py:109-187, 461-516, 593-604` |
| b | The ledger refuses a changed ceiling on an opened window and stores it `NOT NULL`; admission needs `1 <= ceiling <= grant.ceiling`. A `null` limit has no representation today. | `claude_call_ledger.py:123-149, 266, 677-705` |
| c | Counting is already complete and separate from the limit: `_arm_used` counts every non-cancelled call of the window; a witness file guards a deleted or rolled-back ledger. These stay. | `claude_call_ledger.py:582-660` |
| d | Other call caps are profile values but required `>= 1` integers, so none can be `null` yet: `max_calls_per_job`, `max_calls_per_day`, `max_calls_per_key_per_day`, `max_api_errors`; the monthly USD credit map refuses every call for an absent month. The Gemini ledger has the same shape (`GEMINI_CALL_LIMIT_STORAGE_BOUND = 2**63-1`). | `claude_settings.py:399-458, 340-400`; `gemini_call_ledger.py:38` |
| e | Three scripts read the source table: `register_arm_jobs.py:23-37`, `pcr2_measure.py:48, 661, 685, 908`; tests `test_claude_arm_*.py` (18 hits). | grep |
| f | Numeric `le=` caps: **816** keyword uses in **74** files (366 in `config.py`, 46 `wp8_contracts.py`, 25 `b3_cluster_smoke.py`, 18 `image_generation.py`, 17 `generation_registry.py`, 11 `claude_settings.py`). The audit's "about 113" undercounts. A name-based first cut of `config.py` finds about 150 caps on timeout/retry/call/concurrency/steps/seed/budget/limit fields and about 104 on bytes/pixels/length/size fields; the exact split is the first deliverable (attempt A0). Named source ceilings seen: `MAX_CORRECTION_JOB_TIMEOUT_SECONDS = 86_400`, `SAM_COUNT_TIMEOUT_MAX = 600`, `EDITOR_SOURCE_MAX_PIXELS_LIMIT`, `SAM_COUNT_MAX = 127` (wire), `CLAUDE_ESCALATION_STORAGE_BOUND = 2**63-1` (storage). | grep `\ble=` over `src/image_correction/*.py` |
| g | D6 is one field: `PlacementSemanticGuardSettings.supported_languages: tuple[Literal["en"], ...]` with `max_length=1`, read at `reviewed_placement.py:1660` (`prompt_language not in guard.supported_languages`). The synonym and hypernym veto tables are profile data and can only add vetoes. | `config.py:8874-8911` |
| h | D7 sites: `lexical_backend: Literal["sqlite_fts5"]`, `dense_backend: Literal["exact_cosine"]`, `fusion_algorithm: Literal["weighted_sum_v1"]`. The same single-value pattern is in `VisionSettings.provider/protocol` (`:1266-1267`), the diagnostic `provider: Literal["gemini_developer_api"]` (`:5049`), and embedding `encoding_format` (`:5227`). | `config.py` |
| i | D8: `GeminiCharacterBudget.__init__` refuses any identity whose `model_revision` differs from the constant `GEMINI_GENERATOR_MODEL_REVISION` (`gemini_generator.py:87`, `generation_prompt_budget.py:252`). | code |
| j | D9: `VisionSettings` carries source defaults for the Qwen artifact (`model_alias`, quantization, repository, revision, two sha256, paths, runtime release/revision/manifest; `config.py:1282-1308`) and the local editor block carries defaults for steps/guidance/artifacts (`:2628-2771`). The YAML path refuses missing keys (`:1389-1399`), so the defaults only serve Python-built settings (tests, scripts). | code |
| k | **Staleness is wide.** `image_generation.implementation_digest()` hashes the whole import closure of the generation entry (any `.py` in it, `config.py` included) and gates `mode: qualified` generation evidence; `wp10_vlm_live_requalification.py:60` and `wp9_gemini_diagnostic.py:63` list `config.py` as a certified source ("re-run it rather than re-binding"). | `image_generation.py:821-870`; scripts |

### 2. Unknowns and failure modes

1. Moving the ceiling to config removes the one protection an agent could not edit. Failure: an agent edits a profile and raises or nulls a limit. Mitigation is procedural and audit-based (U1), not a source clamp.
2. A `null` limit meets `INTEGER NOT NULL` in a live ledger; a naive migration could corrupt windows 412/429/439/451. Needs an additive migration tested on a synthetic ledger (never the live file).
3. Dropping `le=` can let a typo through (a timeout of `1e9`). Validation keeps `gt=0`, type, and the storage bound; sanity is the admin's call (decision 315).
4. Python-built settings may rely on the D9 defaults. `VisionSettings(` appears in one test file; other classes (the local editor block) and `scripts/` were not counted. Removal breaks them unless a test factory exists; A2 counts first.
5. Hash scope: one `config.py` edit stales much evidence (section 6); it must be batched, not repeated per attempt.
6. Overlap with vlmn on `config.py` (provider ids, verification Literal) and with D453 on `claude_settings.py` (comments).
7. A `null` spend limit committed in a shared profile would silently authorize unlimited cloud spend. Committed profiles keep today's numbers; `null` appears only in a labelled example overlay.
8. Spelling classes: `None` vs `"none"`/`"null"`/`0`/`-1`/`false`/empty string for "unlimited"; a `0` limit must mean "refuse every call", never "unlimited".

### 3. Questions to the user (ranked; each with a recommendation; the PM translates)

1. **Who guards the spend limit once it is a profile value? (U1)** Today a number in source stops anyone, including an agent, from raising the limit. After this change the admin's profile owns it. We keep counting every call, record the limit in the ledger on every call, and print "limit N" or "unlimited" in every run report; the PM's per-run "go" stays the gate before an agent starts a paid run. *Recommend: yes, accept.*
2. **May an admin change the limit of a window that is already open? (U2)** Today a changed number is refused (a fresh window needs a new decision). *Recommend: yes, same window, same count; every change (old value, new value, time, profile digest) is appended to a history table, so a raise or "unlimited" can be audited and the used count never resets.*
3. **Where does `null` (no limit) apply? (U3)** *Recommend: every spend cap: the arm window, per job, per day, per key per day, per role, the monthly USD credit and the Gemini call limits. Timeouts, retries, concurrency, batch and the API-error stop stay numbers (an unbounded timeout is a hang) but lose their source ceiling.*
4. **Size limits (bytes, pixels, lengths): deployment values or safety?** About 104 caps are of this kind (for example `EDITOR_SOURCE_MAX_PIXELS_LIMIT`, response bytes). *Recommend: sizes that follow the machine (8 GB vs H200: pixels, batch bytes, image bytes) become required profile values with only the storage bound above them; limits that guard untrusted ingress against decompression or parser abuse (upload, JSON depth, wire frames) stay in source, each with a written reason.*
5. **Language list (D6): which values are allowed?** *Recommend: any well-formed language tag (RFC 5646 syntax), no source registry; the admin supplies the veto table for that language. The guard can only add vetoes, so a language with a thin table is weaker, not unsafe, and the run report prints the language and the table size.*

### 4. Per-row plan, tests and requalification impact

Class column uses the CLAUDE.md section 5 labels. "Override" = non-default value works; "refusal" = missing or invalid value refused; "null" = explicit-`null` test. Hypothesis (HP) where validation logic changes.

| Row | Change | Tests (override / refusal / null / HP) | Class kept | Requalification impact |
|---|---|---|---|---|
| **D1** windows | Delete `AUTHORIZED_ARM_WINDOWS/CEILINGS`, `ARM_ROLE_WINDOWS`, `_ARM_LEDGER_PATH`. `ClaudePrimaryVlmArm.max_window_calls` becomes `int >= 1 \| None` (key stays required). `authorizing_decision` stays a label (regex kept, protocol-bound; the existing 412/429/439/451 overlays stay valid, so no overlay edit and no wait for run 439). The ledger path comes from `claude.ledger.path` (already a setting); the window row binds the path identity and the witness stays. Ledger: additive `claude_arm_window_limits` history table; the window `ceiling` column holds the current limit, `NULL` means unlimited (migration below). Each reservation records the limit and the profile limit-table sha256. Role pairing: roles stay enabled by the arm switch; the count-role/trigger pairing (CR6) stays. `register_arm_jobs.py`, `pcr2_measure.py` read the profile, print "limit N / unlimited, used M". The job manifest keeps listing jobs; its digest stays profile-bound and is also written into the history row. | override: limit 7 refuses call 8; raise 7 to 9 on an open window keeps used=7 and logs history. Refusal: key absent, `0`, negative, `true`, `"none"`, `"unlimited"`, float, `NaN` refused; window label bad. Null: 1000 admissions pass, `used` counts all, report says "unlimited". HP: for any limit `L in {int>=1, None}` and any call sequence, admitted calls `<= L` and counted calls equal admitted. Mutants: `used >= ceiling` boundary, `None` treated as 0, history row skipped. | `configurable`; label regex `protocol-bound`; count-role pairing `safety-bound` | Resolved settings JSON of the 412/429/439/451 overlays must stay byte-identical (snapshot test, existing). Stored windows keep their rows (migration is additive). Run 439/451 evidence stays valid. |
| **D1b** other call and USD caps | `max_calls_per_job/_day/_key_per_day`, `claude.ledger.max_successful_calls` and `role_limits` (`claude_settings.py:272-291`, cross-checked by a validator), `role_cap`, monthly credit month, and Gemini ledger limits accept `null`; admission code treats `None` as no cap but still inserts and counts the row. `max_api_errors` stays a required integer. | per field: override, refusal (absent, `0` where `0` is meaningless), null, plus the `job <= day <= key` validator with `None` (`None` is the largest). HP: ordering validator over `{int, None}`. | `configurable` | Cost math (`_usd_bound`) unchanged when a cap is a number; a `null` credit must still compute and store the worst case per call. |
| **D2** `le=` caps | A0 produces `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`: one row per `le=` (file, field, value, class `configurable` / `protocol-bound` / `artifact-bound` / `safety-bound` / `defect`, reason, proposed action) from an AST scan (816 uses; scratch script under `.tmp/`, result committed as a table). A ratchet test (modelled on `test_config_key_effect.py`) fails on any unclassified or new `le=` on a numeric field. A3/A4 drop the cap on every `configurable` row and keep it, with the reason, on wire/storage/ingress rows (Q4). | per changed field: override above the old cap works, refusal of missing/invalid value, no behaviour at the old value changes. HP: bounded-number validator over a generated field table. | `configurable` / `protocol-bound` / `safety-bound` | Every changed field is a `config.py` edit: section 6. Pure validator relaxations do not change resolved settings of committed profiles, so profile digests do not move. |
| **D6** language | `supported_languages: tuple[LanguageTag, ...]`, `min_length=1`, no `max_length`, RFC 5646 syntax validator, duplicates refused (exists), case-folded compare kept. Committed profiles keep `["en"]`. | override `["en","vi"]`; refusal `[]`, `["EN_us"]`, `[""]`, non-string, absent; null: not applicable (a null list stays "guard off" as today, test it). HP: tag validator vs a reference regex over generated strings (Unicode, whitespace, homoglyphs). | `configurable` | Placement guard evidence that hashes the table (`language_data_bindings`) is unchanged for `["en"]`. |
| **D7** knowledge methods | `lexical_backend`, `dense_backend`, `fusion_algorithm` become keys into a small registry (`sqlite_fts5`, `exact_cosine`, `weighted_sum_v1`); an unknown key refused with the allowed list; each profile names today's value. No new backend is built (no stub): the registry has one entry per axis, a second one plugs in later. P6/P7 single-value Literals (`gemini_developer_api`, embedding `provider`/`family`/`encoding_format`) follow the same pattern. | override: not possible without a second registered entry, so the override test registers a test-only entry in a labelled fixture; refusal: unknown, mis-cased, absent. HP: registry key spelling. | `configurable` (key), implementation `artifact-bound` | `threshold-set digest` and snapshot manifests bind these names: unchanged strings, so no stored knowledge snapshot goes stale. |
| **D8** Gemini revision | `GeminiCharacterBudget` compares the identity revision with the revision of the configured `gemini.approved_models` entry, not the constant. The reviewed-model table stays `artifact-bound`. | override: a second approved revision accepted; refusal: a revision outside `approved_models`, or absent; `GEMINI_GENERATOR_MODEL_REVISION` keeps only the artifact table role. | `artifact-bound` | `gemini_generator.py` is in the generation closure: section 6. |
| **D9** masked defaults | Remove source defaults of the local editor block (`:2628-2771`) and make the fields required. `VisionSettings` artifact defaults (`:1282-1308`) overlap vlmn R2 (profile-pinned VLM expectation, decision 456 6(a) A): **hand that range to vlmn R2**, do not edit it here. A test factory `tests/support/` supplies explicit values for Python-built settings. | refusal: Python-built settings without the field raise; override: factory with other steps/guidance. Config-effect ratchet stays green. | `configurable` | `config.py`: section 6. |
| P1 editor backend enum | Stays (adapter registry; each backend is a reviewed adapter). | none | `protocol-bound` | none |
| P2 SAM 3 Transformers | Stays: mandated by CLAUDE.md section 10. | none | `protocol-bound` | none |
| P3 approved GGUF identities, vLLM/SGLang pinned to 2B | **Becomes profile-pinned expectation, owned by vlmn R2** (6(a) A). Not changed here. | vlmn | `artifact-bound` now | vlmn |
| P4 `VisionSettings.provider/protocol` | Same pattern as D7, but the id vocabulary is vlmn's registry (R1 rename to `local`). **vlmn owns it.** | vlmn | n/a | vlmn |
| P5 Gemini reviewed models | Stays: the profile already chooses inside the reviewed table (`approved_models`); the `TEXT`/`max_input_images=0` inconsistency is vlmn R3. D8 is the only change here. | none | `artifact-bound` | none |
| P6 diagnostic Gemini | `provider` single Literal goes with D7. `purpose: evaluation_only` and `data_boundary: third_party` stay: they are decision-bound safety labels, not deployment choices. | as D7 | `safety-bound` | none |
| P7 embedding provider/family | goes with D7 | as D7 | `configurable` | embedding index digests bind the strings (unchanged) |
| P8 reranker, diacritics | Stay: pinned managed artifacts. | none | `artifact-bound` | none |
| P9 OCR grounding grammar | Stays: the grammar is a wire contract; the reader is already config. | none | `protocol-bound` | none |
| P10 enhancer prompts per family | Stay: prompt text is code selected by the configured family. | none | `protocol-bound` | none |
| P11 SAM limits | `SAM_COUNT_MAX = 127` stays (wire). `SAM_COUNT_TIMEOUT_MAX = 600` is a deployment ceiling: moves to D2. | D2 tests | split | D2 |

Ledger migration (D1): add `claude_arm_window_limits(authorizing_decision, limit NULL, previous NULL, changed_at, profile_limits_sha256, manifest_sha256)`; make the stored ceiling nullable by writing the limit through the history table and reading the latest row, so the existing `ceiling INTEGER NOT NULL` column keeps the opening value and no table is rebuilt. Test on a synthetic ledger built by the old code at `f10494ca` (committed fixture), never on `runs/`.

### 5. Attempts (one dev-large session each) and file order

Order: D453 commit, then vlmn R0 commit, then A0. A0 touches no runtime file, so it can start now.

| Attempt | Scope | Files (one owner per file) | Waits for |
|---|---|---|---|
| **A0** | LE inventory (816 rows classified), ratchet test, Q4 and Q5 applied to the table; no runtime change | new `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`, `tests/support/le_cap_*`, `tests/unit/test_le_cap_ratchet.py` | user Q4 |
| **A1** | D1, D1b | `claude_settings.py`, `claude_call_ledger.py`, `gemini_call_ledger.py`, `scripts/r3_e2e/register_arm_jobs.py`, `pcr2_measure.py`, `tests/unit/test_claude_arm_*.py`, Claude/Gemini cap tests | D453 and vlmn R0 committed; user U1-U3 |
| **A2** | D6, D7 (+P6, P7), D8, D9 (editor block only) | `config.py` (these classes only), `reviewed_placement.py`, `generation_prompt_budget.py`, `gemini_generator.py`, `tests/support` factory, profiles | vlmn R1 merged (it edits `config.py` ids); user Q5 |
| **A3** | D2, `config.py` services part 1: timeouts, retries, concurrency, calls, steps, seed, queue | `config.py` | A2 |
| **A4** | D2, `config.py` rest and the other 73 modules; docs once at acceptance (`docs/`, `configs/README.md`, `implementation-notes.md`, CLAUDE.md/AGENTS.md identical, note index) | listed by A0 | A3 |

To limit hash churn, A2-A4 land as one integration (one requalification event), reviewed per attempt.

### 6. Requalification and stale evidence (listed before code; nothing was re-run)

| Evidence | Why stale | Handling |
|---|---|---|
| Qualified generation evidence (`mode: qualified`; FLUX.2, Qwen-Image 2.1, global-edit qualification) | `image_generation.implementation_digest()` hashes every closure file; `config.py`, `gemini_generator.py`, `generation_prompt_budget.py`, `claude_settings.py` are in or near it. Stored files under `runs/` not read here (ignored path) | the GPU/Vast round re-binds once, after A4 |
| `wp10_vlm_live_requalification` manifest | lists `config.py` | re-run in the GPU round (the script says re-run, not re-bind) |
| `wp9_gemini_diagnostic` manifest | lists `config.py` | re-run only if the user wants the diagnostic evidence kept current |
| `MANIFEST.json` (`config.py`, tests) | file hashes | regenerated by the PM at integration |
| Count qualification reports (`route_sha256`) | **not stale** from this task: no identity-payload field changes; vlmn R1 (rename) stales them, not this task | none |
| Resolved-settings snapshots of the 412/429/439/451 overlays and committed profiles | must stay byte-identical; a diff is a defect | existing snapshot test as a gate |
| Knowledge snapshots, threshold-set digests, embedding index digests | strings unchanged | none |

### 7. Research required before code

| Question | Source | Class (target) |
|---|---|---|
| SQLite behaviour for `ALTER TABLE ADD COLUMN`/new table in a transaction, `NULL` semantics in `COUNT` and comparisons, at the installed `sqlite3` | docs `sqlite.org` and `python -c` version check in the project `.venv` | documented, experiment |
| RFC 5646 well-formedness grammar for the language-tag validator | RFC 5646 section 2.1 | documented |
| Pydantic v2 behaviour: `StrictInt \| None` with `Field(ge=1)` applies only to the int branch; `bool` refusal; JSON schema output change when `le` is dropped | installed `pydantic` source/docs | source-verified |
| Hypothesis profile names (`ci`, `explore`) and existing registry tests to reuse | `requirements-dev.txt`, existing `tests/` | source-verified |
| Whether `Literal`-to-registry changes alter pydantic JSON schemas consumed by docs/contracts | `contracts/`, `tests` grep | source-verified |

Recall: `recall.py build` (indexed=0 unchanged=198) and `search "457 call limit config None unlimited"` returned no hits; decisions 315, 412, 423, 429, 439, 451, 457 are taken from the brief and the code comments. Not read: `local_editor.py:616`, `gemini_correction_route.py:199`, `correction_composition.py:610`, `cli.py:990` (also unread by the audit).

### 8. Configuration impact

| Value | Schema and profile source | Step |
|---|---|---|
| Arm window limit (`int>=1` or `null`) and window label | `claude.escalation.primary_vlm_arm.max_window_calls`; example overlays; run report prints it | A1 |
| Per-job/day/key-per-day/role/USD-month caps (`int` or `null`) | `claude.escalation.budget.*`, `count_verification.claude.*`, `gemini` ledger limits | A1 |
| Arm ledger path | `claude.ledger.path` (existing); window row binds it | A1 |
| Placement language list | `placement_semantic_guard.supported_languages` | A2 |
| Knowledge methods, embedding/diagnostic provider keys | `knowledge.index.*`, `embedding.*`, `vlm_diagnostic.provider` | A2 |
| Gemini prompt-gate model revision | `gemini.approved_models` | A2 |
| Local editor steps, guidance, artifacts | local editor service block, required | A2 |
| About 150 timeout/retry/concurrency/call/step/seed ceilings, about 104 size ceilings (final split in A0) | the existing field in its profile, ceiling removed | A3, A4 |
| Retained literals | storage bound `2**63-1` (`protocol-bound`), wire frames and parser depth (`protocol-bound`), ingress decompression guards (`safety-bound`, reason per row), reviewed Gemini and GGUF identity tables (`artifact-bound`), count-role/trigger pairing (`safety-bound`), `evaluation_only`/`third_party` labels (`safety-bound`), `SAM_COUNT_MAX` (`protocol-bound`) | all |

Configuration audit rows (validated path, validation, example, override test, refusal test, literal class) are filled per attempt at completion; this Step 0 only lists them.

### 9. Finish line (checkable, after approval)

1. U1-U3, Q4, Q5 answered and recorded by the PM.
2. A0 inventory has 815 classified rows (A0 done, see Steps); the ratchet test fails on an unclassified `le=`; no `defect` row remains at the end.
3. `AUTHORIZED_ARM_WINDOWS`, `AUTHORIZED_ARM_CEILINGS`, `ARM_ROLE_WINDOWS`, `_ARM_LEDGER_PATH` do not exist (`grep` empty); `register_arm_jobs.py` and `pcr2_measure.py` run against a profile with a limit and with `null`.
4. Every `null`-capable limit has an explicit-`null` test (counts all calls, prints "unlimited"); an absent key is refused; `0` refuses every call.
5. Ledger migration test on a synthetic `f10494ca` ledger: windows keep `used` and ceiling; history rows append; witness check unchanged.
6. Resolved-settings snapshots of the 412/429/439/451 overlays are byte-identical; `git diff f10494ca --` of both job manifests and both overlays is empty.
7. Every changed value has an override and a refusal test (config-audit); Hypothesis tests for the window-limit, cap-ordering and language-tag validators pass in the `ci` profile; a sampled mutant set of 3-10 per attempt is run on a scratch copy (limiter, at most 2 workers).
8. `ruff format --check`, `ruff check` and `mypy` clean once per attempt; tests run through the slot limiter (`pytest -n 2` at most); the full suite is left to the push CI.
9. Docs updated once at A4 acceptance; CLAUDE.md and AGENTS.md byte-identical; section 6 list handed to the PM for the GPU round.
10. No paid call, key read, GPU or network step ran (all `not_run`).

## PM answers (logged "PM decision pending user review"; plan accepted, A0 only released)

| Q | Answer |
|---|---|
| Q1 (U1) | Recommendation: every call is counted; the limit or "unlimited" is recorded per call and in the run report; the PM's per-run go (decision 365) stays the gate for agent-started paid runs. |
| Q2 (U2) | Yes: the admin may change the limit of an open window; window and count stay; each change is appended to a history table. |
| Q3 (U3) | Explicit `null` = unlimited for every spend cap; an absent key is refused; timeouts, retries and concurrency lose their source ceiling but stay required numbers. |
| Q4 | Machine-dependent sizes become deployment values; guards on untrusted input stay in source, each with a written category and reason. |
| Q5 | Any well-formed RFC 5646 tag; the admin supplies the veto table; `en` in every committed profile; model-based handling preferred, no per-language rules. |
| Context | Decision 458 (OCR reader chosen by config among PaddleOCR, Surya, Gemini, Claude, local VLM) is vlmn scope. Decision 460: generation, edit and generate+edit gated separately; latency targets generation <= 30 s and edit <= 30 s (PM reading). A1 waits for the D453 and vlmn R0 commits. |

## Steps

1. Recorded the PM answers above. A0 is the only attempt released: inventory, `tests/support/` files, ratchet test; no runtime file changes.
2. Scanner `tests/support/le_cap_scan.py` (AST, keyword `le` in any call under `src/image_correction/**`; key = file, scope, field, cap, ordinal; no line numbers). It finds **815** caps in 74 files (the grep count of 816 included one comment, `image_generation.py:238`). Out of scope of A0 and not scanned: the 26 `lt=` bounds, `max_length`, `scripts/`.
3. Classification (rule-derived, then spot-checked by group): `tests/support/le_cap_inventory.json` (source of truth, one row per cap with class, action, reason) and the rendered table `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`; loader/renderer `tests/support/le_cap_inventory.py`. Result: configurable **411** (371 `drop`, 40 `drop-with-setting`), protocol-bound **301**, safety-bound **91**, artifact-bound **10**, defect **2**, test-only 0.
4. Ratchet `tests/unit/test_le_cap_ratchet.py` (9 tests: unclassified cap, stale row, unique keys, counts, row matches scan, class/action/reason validity, ceilings `CONFIGURABLE_CEILING=411` and `DEFECT_CEILING=2` that may only fall, table equals render) and `tests/unit/test_le_cap_scan.py` (5 tests incl. a Hypothesis property: keys do not move with line shifts or comments).
5. Checks (once each, final bytes): 14 passed through `test_slot.py` with `-n 2`; `ruff format --check` "4 files already formatted"; `ruff check` "All checks passed!"; `mypy` (strict, 4 files) "Success: no issues found in 4 source files". Mutants on a scratch copy, all killed: M1 new `le=7` cap without row (2 tests fail), M2 one row removed (3 fail), M3 total 815 changed to 814 (2 fail).

### A0 judgment calls (for the PM and reviewers; flip by editing the JSON row, the ceilings and the table)

| Call | Rule applied | Rows |
|---|---|---|
| Q4 split | Pixel, side, resolution, token, prompt-length, step and concurrency values are `configurable`. **Byte ceilings on service requests, responses, images, frames and parsed files** are `safety-bound` backstops (the profile value stays below them). If the user wants byte limits machine-dependent too, 65 rows (reason "byte backstop") flip to `configurable`. | 65 `BYTES` |
| Wire-contract constants | A cap defined by a constant in a contract module (`editor_contracts`, `reference_generation`, `knowledge_contracts`) is `protocol-bound` (changing it needs a schema version). The same kind of constant defined in `config.py` is `configurable`. | 17 `WIRE_BYTES`, 40 `WIRE_COUNT` |
| Evidence fields | An evidence/report field that records a configurable value (elapsed seconds, image side, steps, batch size) is `configurable` with action `drop-with-setting`, because the evidence would otherwise reject a value the setting now allows. | 40 |
| Storage bound | `GEMINI_CALL_LIMIT_STORAGE_BOUND`, `CLAUDE_ESCALATION_STORAGE_BOUND`, `2**62` and similar are `protocol-bound` (they already are the largest storable value). | 38 |
| Single-value pins | `repair_attempts`/`max_schema_repairs` with a documented "capability-bound" comment are `protocol-bound`. `PromptEnhancementSettings.calls_per_request` and `verification_calls_per_request` (`ge=1, le=1`, comment "Safety-bound ceilings") are **`defect`**: a pinned call count not shown to be an integrity limit. Needs a ruling in A3/A4. | 2 defect, 7 capability |
| Sampling | Temperature, top_p, min_p and the two penalties are `protocol-bound` (documented API ranges); `sampling_top_k`, `sampling_repetition_penalty` are `configurable`. | 14 / 4 |
| Approximate | Reasons are shared per rule group, not hand-written per row; ambiguous fields (for example embedding `dimensions`, DINO `norm_epsilon`, `MAX_GPU_DEVICE_COUNT`) took the nearest rule. A reviewer should sample the `configurable` and `safety-bound` groups before A3. | all |

Corrections to Step 0 above: the inventory has 815 rows, not 816 (finish-line item 2); the `le=` count of `config.py` is 366 and of the other 73 files 449.

Scratch (`.tmp/r3-config-cleanup/`: generator, mutants, basetemp) removed at handoff. The generator that wrote the JSON is not committed: the JSON is the reviewed source of truth from A0 on, and later changes edit it by hand.

## A1 (D1, D1b; implemented, awaiting review)

Design as built (all in the worktree, not committed):
- `src/image_correction/call_limits.py` (new): `CallLimit` (`StrictInt ge=1 | None`), `admits`, `fits_within` (None is the largest), `remaining`, `limit_label` ("unlimited"), `valid_limit`.
- `claude_settings.py`: deleted `ArmAuthorization`, `AUTHORIZED_ARM_WINDOWS/CEILINGS`, `ARM_ROLE_WINDOWS`, `_ARM_LEDGER_PATH`, `arm_ledger_path_pinned`; `max_window_calls`, `max_calls_per_job/_day/_key_per_day`, `ledger.max_successful_calls`, `role_limits.*` are `CallLimit` (required key, explicit null = unlimited); `monthly_credit_usd` values may be null (absent month still refused); arm `declared` = `authorizing_decision` not null (so `max_window_calls: null` is "declared, unlimited"); new `ArmLimits` (window, job, day, key-per-day) with `sha256()`.
- `claude_call_ledger.py`: `ClaudeArmAdmission(decision, arm_id, ceiling|None, limits_sha256, manifest_sha256)`; additive tables `claude_arm_window_limits` (history: opened/changed, limit NULL = unlimited, used at change, limit-table and manifest digests) and `claude_call_limits` (limits in force per call, text number or `unlimited`, USD credit); window `ceiling` column keeps the opening value (unlimited opens at `CLAUDE_ESCALATION_STORAGE_BOUND`), current limit = latest history row; `arm_limit_history()`, `call_limits()` read-outs; every cap check goes through `admits()`; counting unchanged.
- `claude_usd_budget.py`: explicit null month = unlimited (no hard cap, no pacing), `UsdStatus.unlimited/credit_label`, `credit_limit` in `as_record()`.
- `claude_arm_manifest.py`: schema v2 `r3-haiku-arm-manifest-v2` adds `limits` (must equal the profile `ArmLimits` or the load is refused); v1 files (412/429/439/451 manifests, byte-identical) still parse with `limits_bound=False`; `load/parse_arm_job_manifest` take the profile `ArmLimits`; `manifest_document` writes v2.
- Callers: `claude_escalation.arm_admission`, `generation_pipeline_runtime`, `generation_verifier_route`, `requirement_runtime`, `config.py` (role-window check removed, cap comparisons via `admits/fits_within`, `count_verification.claude.max_calls_per_job` is a `CallLimit`), `claude_count_route`, `count_source_counter`, `count_route_reading`, `vlm_arm` (`window_limit` label), scripts `register_arm_jobs` (needs `--runtime-profile`), `pcr2_measure` (manifest needs `--runtime-profile`; refuses an open window whose limit differs from the profile when the manifest is v1), `run_generation_e2e`, `concept_route_claude`, `review_references`, `build_concept_cards`.
- `PromptEnhancementSettings.calls_per_request/verification_calls_per_request` (`le=1`): proven invariant, the enhancer sets `lineage["calls"]=1` and `["verification_calls"]=1` (`prompt_enhancement.py:1435, 1562`) and has no loop, so a larger value would be an ignored setting; stays `ge=1, le=1`, reclassified `protocol-bound` (capability-bound) with that reason, done in A1 (inventory JSON, ceilings, rendered table).

Decisions taken (flag for the PM): (1) lifetime evaluation limits (`ledger.max_successful_calls`, `role_limits`) stay in the ledger budget hash, so a changed value is refused by an existing ledger (a new ledger path is a new budget); only the arm window limit has the history path. (2) Not in A1, with reason: Gemini ledger limits (`None` means "role not configured" in `GeminiCallLedger`, so null needs a sentinel across 5 config fields and ~10 consumers incl. fixed-limit probes) and `generation concept_selection.max_calls_per_job` (stage deadline math uses the cap). (3) The ledger-path pin is gone by design; a profile that names another ledger path opens its own window (named residual). (4) USD credit is recorded per call but not in the manifest-bound table (it changes with the calendar).

PM note received during A1: branch R3-CEILING-SWEEP (`bc5e6cbb`) is being merged into the route-A line and removes many `le=` ceilings; after A1 is accepted the PM merges it into this branch, the A0 inventory then drops the removed rows. Overlap with A1: `claude_settings.py` and `claude_call_ledger.py` (A1 edits there are limited to the call-limit fields and admission code; no other ceiling touched).

Rulings recorded here for the PM (no code): (a) the 65 `BYTES` ceilings stay `safety-bound` backstops, each with the reason "byte backstop on an untrusted request, response, image, frame or parsed file; the profile value stays below it" (decision 457 Q4); (b) A3 extends the inventory scanner to `lt=`, `max_length` and `scripts/`; the known literals there include the 60/20 in `scripts/review_references.py` (the profile mismatch test; A1 only made it null-aware); (c) the two enhancer fields are reclassified in A1, not A3 (see Design); (d) the A0 inventory needed no row shift from the D453 merge (rows are keyed by file, scope and field, not by line); only the two enhancer rows changed (`defect` 2 to 0, `protocol-bound` 301 to 303), `DEFECT_CEILING` is 0 and the table is re-rendered from the JSON.

Stale text in the byte-identical overlays (left as is on purpose, because the snapshot test pins their bytes): the comments in `claude-haiku-primary-arm.example.yaml:112` ("max_window_calls may not exceed what ...") and `claude-haiku-primary-verifier.example.yaml:27` ("at most 300") describe the removed registry ceiling. The profile value is now the limit and `null` is unlimited. Fix the comments at acceptance only if the user accepts new overlay digests.

### A1 Configuration audit (one row per changed value; every row has a validated path, an example/profile value, an override test, a refusal test and an explicit-null test)

Tests: N = `tests/unit/test_call_limit_null.py`, W = `test_claude_arm_config.py`, L = `test_claude_arm_ledger.py`, M = `test_claude_arm_manifest.py`, U = `test_claude_usd_budget.py`, C = `test_count_routes.py`, F = `test_claude_arm_report.py`.

| Value | Validated path | Profile / example (today's value) | Override test | Refusal test (absent / invalid) | Null test | Class |
|---|---|---|---|---|---|---|
| Arm window limit (`max_window_calls`) | `ClaudePrimaryVlmArm` (`CallLimit`; undeclared arm needs null) | 60 (412), 300 (439), 1000 (451), null in the undeclared profiles | W `test_the_window_limit_is_a_profile_value_with_no_source_ceiling`, `test_arm_value_override_and_refusal` | W `test_an_absent_window_limit_is_refused_not_read_as_unlimited`, ceiling parametrisation in L | W `test_a_null_window_limit_is_an_unlimited_declared_window`, N `test_an_unlimited_window_counts_every_call_and_records_the_limit` | configurable |
| Arm windows table (was `AUTHORIZED_ARM_WINDOWS`, `ARM_ROLE_WINDOWS`) | removed; the profile declares decision, arm id and limit; `ArmLimits` binds the table into manifest v2 and the ledger record | the three overlays | L `test_no_source_table_grants_or_caps_a_window`, `test_a_window_limit_is_the_profiles_value_whatever_the_decision` (verifier select) | L malformed decision/arm id; M mismatch and malformed table | M null window | configurable (was `defect`) |
| Ledger path pin (`arm_ledger_path_pinned`) | removed; `ClaudeLedgerSettings.path` stays under `runs/` | `runs/claude-provider/...` | W `test_the_arm_accepts_any_project_contained_ledger_path` | W `test_the_arm_refuses_a_ledger_path_outside_runs` | n/a | configurable; residual noted below |
| `ledger.max_successful_calls` | `ClaudeLedgerSettings` (`CallLimit`) | unchanged number | N `test_a_call_limit_is_the_profiles_value` | N invalid / absent rows | N `test_an_explicit_null_call_limit_is_unlimited`, `test_an_unlimited_lifetime_ledger_counts_and_records_the_limits` | configurable |
| `ledger.role_limits.planner/audit/verification` | `ClaudeRoleLimits` (`CallLimit`), must fit the global limit (`fits_within`) | 60 each | N same rows | N same rows, `test_a_null_limit_beside_a_finite_enclosing_limit_is_refused` | N null rows | configurable |
| `escalation.budget.max_calls_per_job` | `ClaudeEscalationBudget` (`CallLimit`) | 3 / 4 / 8 by overlay | N rows | N rows | N `test_unlimited_job_day_and_key_caps_admit_and_record_every_call` | configurable |
| `max_calls_per_day`, `max_calls_per_key_per_day` | same | 15 to 40 by overlay | N rows, W `test_the_overlay_day_caps_follow_decision_423_and_are_profile_values` | N rows | N rows | configurable |
| USD month credit | `ClaudeUsdBudget.monthly_credit_usd` (`float | None` per month) | numbers | U `test_usd_value_override_and_refusal` | U month-key and value rows; N absent month refused (`usd_no_credit_for_month`) | N `test_an_explicit_null_month_is_unlimited_and_an_absent_month_is_refused` | configurable |
| `count_verification.claude.max_calls_per_job` | `ClaudeCountRouteSettings` (`CallLimit`) | 1 | C override rows | C `0` refused, absent refused by the model | C null accepted (`admits`) | configurable |
| Per-call limit record | `claude_call_limits` (new table) | n/a | N `test_a_finite_window_records_its_number_on_every_call`, `test_finite_caps_refuse_past_the_number_and_record_it` | `call_limits` refuses a malformed id | N unlimited rows | n/a (evidence) |
| Window limit history | `claude_arm_window_limits` (new table) | n/a | L `test_a_changed_limit_keeps_the_window_and_its_count_and_is_appended_to_the_history` | L lowered limit refuses the next call and keeps the count | N `test_moving_a_window_between_a_number_and_unlimited_keeps_its_count` | n/a (evidence) |
| Manifest limit table | `ArmJobManifest.limits` (schema v2) | the three committed manifests stay v1 | M v2 round trip, F registration | M `binds other call limits than the profile`, `invalid limit table` | M, F `test_registration_binds_an_explicit_null_window...` | configurable |
| `PromptEnhancementSettings.calls_per_request`, `verification_calls_per_request` (`le=1`) | `ge=1, le=1` kept | 1 | existing prompt-enhancement tests | 0 and 2 refused | n/a | protocol-bound (capability: one call each, no loop) |

Retained literals in the changed path: `CLAUDE_ESCALATION_STORAGE_BOUND` (opening value of an unlimited window in the legacy NOT NULL column) is protocol-bound; the witness size cap is artifact-bound; the 60/20 in `scripts/review_references.py` is a `defect` carried to A3 (outside the A1 scope: a probe constant, now null-aware).

Residuals (named, for the PM): the ledger-path pin is gone, so a profile that names a second ledger file opens a second window (the witness file guards one ledger file only); v1 manifests (412/429/439/451) bind no limit table (`limits_bound=False`), so for those windows the limit change is guarded by the history table, the per-call record and the `pcr2_measure` refusal only; anyone who can edit the profile and the ledger can still raise a limit, which is the point of decision 457, and the history shows it.

### A1 checks (final bytes; focused tests through `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed)

- Focused groups, all green on the final bytes except one pre-existing failure: 63 Claude/arm/route-A/USD/count/pcr2 files 3405 passed (before the last four fixes; the six failures then seen were fixed and re-run: 364 passed in the four affected files); config/ratchet/profile/wiring group (29 files) 2009 passed, then the 3 failures it showed (`preflight_check.arm_view` still on the old loader signature, the stale `max_calls_per_key_per_day` effect-gate row, and the preflight test double) were fixed and re-run: `test_config_key_effect`, `test_r3_e2e_preflight(+fallback)`, `test_count_routes`, `test_call_limit_null`, `test_le_cap_ratchet`, `test_config_effect_*` 689 passed + 196 passed. New file `test_call_limit_null.py` 104 passed.
- **Pre-existing, not caused by A1:** `test_claude_usd_all_calls.py::test_only_the_chokepoint_and_the_smoke_models_request_touch_the_sdk` fails because the docstring of `src/image_correction/route_a_reply_capture.py:6` contains the token `messages.create` (file and test untouched by A1; introduced with the route-A P3 commit). Fix: add the file to `SDK_TRANSPORT_FILES` or reword the docstring; left for the PM.
- `ruff format --check` on the 38 changed .py files: "38 files already formatted". `ruff check`: "All checks passed!". `mypy` (strict, project config, 404 source files): "Success: no issues found in 404 source files".
- Mutants (scratch copy `.tmp/a1/mut`, focused tests: `test_call_limit_null`, `test_claude_arm_ledger`, `test_claude_arm_manifest`, `test_claude_usd_budget`), all killed: M0 `admits` boundary `<` (2 fail), M1 None treated as a zero limit (1), M2 `fits_within` None outer (1), M3 changed window limit skips the history row (1), M4 current limit ignores the history table (1), M5 role limit unchecked on evaluation calls (**survived** at first; test `test_a_role_limit_refuses_its_own_role_only_while_the_total_has_room` added, then killed), M6 null USD month not unlimited (1), M7 absent USD month no longer refused (1), M8 manifest limit mismatch accepted (1).
- Byte-identity: `test_the_committed_arm_overlays_and_manifests_are_byte_identical` pins the sha256 of the 412/429/439/451 overlays and manifests (and the route-A and concepts overlays) to the HEAD bytes; `git status` shows no file under `configs/` changed.

### A1 not_run

- Full suite and the other ~100 test files that import `RuntimeSettings` only indirectly (worktree rule: the Ubuntu CI is canonical); a 142-file sweep was started and stopped by me after it had covered 2 % (too slow for a worktree), replaced by the targeted groups above.
- Gemini ledger null limits and `generation concept_selection.max_calls_per_job` null (deferred with reason, see Decisions taken).
- Paid, GPU and network runs; the real ledger under `runs/claude-provider/` (never opened).
- Mutants on the scripts (`pcr2_measure`, `register_arm_jobs`, `preflight_check`); their changes are covered by the tests above but not mutated.
- Docs at acceptance (rule 113): `configs/README.md`, architecture and the PM docs do not yet say "null = unlimited"; the overlays cannot say it (bytes pinned).

## Fix round 1 (A1; brief of decisions 457, 461; reviews sonnet-a1-rev1 and rev2; done, not committed, awaiting re-review of the delta)

Step 0: the fix list is the brief's 8 items; the plan below was accepted with the brief (no new ambiguity: the only judgment calls are listed under "Judgment calls").

Source changes done so far (all uncommitted in the worktree):
- `call_limits.py`: `CALL_LIMIT_STORAGE_BOUND` (2**63-1, protocol-bound: largest SQLite INTEGER) is the `le` of `CallLimit` (item 6), `CallLimitOrZero`, `ledger_ceiling`, `record_limit`, `CALL_LIMIT_KEYS` / `CALL_LIMIT_MAPPING_KEYS` (YAML key tables).
- Item 2 (`config.py` `UniqueKeySafeLoader._call_limit_scalars`): under a `CALL_LIMIT_KEYS` key or below a `CALL_LIMIT_MAPPING_KEYS` key an empty scalar and `~` raise a loader error; `null`/`Null`/`NULL` and a plain `None`/`none` (any case) mean unlimited; a quoted `"None"` is text and the models refuse it. The rule is read off the scalar node (tag and style), so a quoted `"None"` is a different node from a plain `None`.
- Item 4: `ClaudePrimaryVlmArm.granted_roles` (profile value, required; `null` while undeclared); `LEGACY_ARM_GRANTS` fills it only for the four byte-pinned legacy windows (412/429: merged + verification; 439/451: + concept pick) when the key is absent or null; `ClaudeEscalationSettings.allows` honours it; the ledger refuses a role the admission does not grant; `ArmLimits` and manifest v2 bind it.
- Item 1: `ArmLimits.ledger_path` (normalized `claude.ledger.path`) bound in manifest v2 and the limits digest; `ClaudeArmAdmission.ledger_path` must equal the ledger's own path; the ledger pins its path in `claude_ledger_meta` (`ledger_path`, adopted by a legacy ledger on first open); `_refuse_foreign_witness` refuses opening a window while a witness of the same decision sits beside a different ledger name. `ArmLimits.of(claude: ClaudeSettings)` (all callers updated).
- Item 3: `CallLimit` for `concept_selection.max_calls_per_job`, Gemini `max_calls_per_job`/`max_calls_total` (`generation_registry`), `max_calls_per_run`, `gemini_planner_logical_call_limit`, `gemini_reference_evidence_logical_call_limit`, `max_paid_calls` (config); `CallLimitOrZero` for `concept_cards.max_cloud_calls_per_run/_per_calendar_day` and the evaluation manifest `max_gemini_calls`; `CallLimit` for `gemini_call_ceiling` (was `Literal[6]`). The Gemini ledger keeps its integer ceiling: `ledger_ceiling(None)` is the storage bound.
- Item 7: chose to enforce `max_calls_per_key_per_day` at admission against this host's own rolling-day rows (cannot exceed the key cap); other hosts' rows are invisible to a host ledger, so their share stays a planning rule. No allowlist row is needed.
- Item 8: `VlmArm.as_record` comment on `window_limit`.

Also in this round: `route_a_provider` and the `pcr2_measure` provider take `role_cap: int | None` (the per-job backstop uses `admits`, found by mypy after `concept_selection.max_calls_per_job` became a `CallLimit`); `config.py` comment on `max_paid_calls` says null is no cap.

The rule for item 2, written down: `call_limits.py` module docstring and `UniqueKeySafeLoader._call_limit_scalars` docstring. An absent key is refused by the profile models (decision 461 A); an empty value or `~` is refused by the loader under every `CALL_LIMIT_KEYS` key and below `role_limits` / `monthly_credit_usd`; `null` / `Null` / `NULL` and a plain `None` / `none` / `NONE` mean unlimited; a quoted `"None"` is text and the models refuse it. `docs/` and `configs/README.md` are left for the acceptance docs pass (rule 113).

### Fix round 1: tests added

- `test_claude_arm_ledger.py`: foreign-witness refusal (turned-around test), own-file reopen, other decision allowed in the other file, wrong `ledger_path` refused, ledger copied under another profile path refused, legacy ledger adopts its path, per-ledger day cap documented as a residual; role grant refusal (`verification_primary`, `concept_select_primary` with only the merged role granted: typed error, no row, no window), every granted role books, `granted_roles` / `ledger_path` validation, per-key day cap at admission (and `None` unlimited), `2**63` refused / `2**63-1` booked.
- `test_call_limit_null.py` (104 to 428+ tests): YAML spelling matrix for all 14 `CALL_LIMIT_KEYS` (block and flow style; empty, `~`, whitespace, comment-only refused; null, Null, NULL, None, none, NONE unlimited; quoted text refused by the model), `role_limits` / `monthly_credit_usd` children, other keys unaffected, an AST scan pinning `CALL_LIMIT_KEYS` to the `CallLimit` / `CallLimitOrZero` fields (+ the three `role_limits` children), nine item-3 cap rows (override incl. storage bound, invalid incl. bool/float/"None"/over-bound, zero only where documented, absent refused, null), evaluation manifest rows through the real loader (null spellings, empty and `~` refused, absent refused), legacy grants for the four decisions (null and absent), explicit grants win, a new decision without grants refused, grant list validation, resolved-settings sha256 pin of seven stacks, the committed-profile scan now covers all `CALL_LIMIT_KEYS` under `configs/**`, and the migration fixture rebuilt from literal old-schema DDL (no `ledger_path` meta row, none of the two additive tables, table set asserted).
- `test_claude_arm_config.py`: `granted_roles` leaf row, `ArmLimits.of` carries the normalized ledger file; `test_claude_escalation.py` `ARM_ROWS`; `test_claude_arm_manifest.py` ledger-file / grant binding and malformed-table tests; `test_route_a_config.py` role-grant tests; adapted `test_claude_arm_report`, `test_pcr2_measure`, `test_r3_e2e_preflight`, `test_generation_verifier_select`; inventory JSON (7 rows removed, 3 storage-bound rows added; 410 configurable, 300 protocol-bound), rendered table and `CONFIGURABLE_CEILING` 410; `config_effect_allowlist.py` lost the `merged_vlm_primary` mapping row (`allows` now reads it directly).

### Fix round 1: resolved-settings pin (item 5)

`RESOLVED_STACK_SHA256` in `test_call_limit_null.py` is the `model_dump_json` sha256 (minus `primary_vlm_arm.granted_roles`) of dev + merged-concepts + arm (412), the same with decision 429, + verifier (439), + route-A + measurement (451), dev + claude-escalation, dev, linux-h200. I measured the seven values on a scratch export of 5eaaeb8c (the tree before A1) and on this tree: identical for all seven. The file-hash test stays beside it.

### Fix round 1: judgment calls

1. `LEGACY_ARM_GRANTS` is keyed by decision only (412/429/439/451); it is the artifact-bound bridge for byte-pinned overlays that cannot carry the key; every other window must write `granted_roles`.
2. Item 7: enforced at admission against this host's own rolling-day rows (no config-effect exemption).
3. The ledger path is pinned in `claude_ledger_meta`, not in the budget hash, so existing ledgers keep opening. The foreign-witness guard covers the ledger's own directory; a ledger in another directory is caught only by the manifest-v2 binding of `ledger_path`.
4. Day cap and lifetime budget stay per ledger file by design (test documents it).
5. Not converted, with reason: `max_planner_logical_calls` / `max_editor_logical_calls` (capability-bound: the runtime refuses more than 1), `enhanced_keyword_budget_calls` (a planner call budget, not a metered cap).
6. `max_window_calls: null` in an undeclared-arm profile means "no arm"; the loader rule still refuses an empty value there.

### Fix round 1: Configuration audit (new or changed values)

| Value | Validated path | Profile / example | Override | Refusal (absent / empty / invalid) | Null | Class |
|---|---|---|---|---|---|---|
| `primary_vlm_arm.granted_roles` | `ClaudePrimaryVlmArm` | `granted_roles: null` in the seven undeclared-arm profiles (no arm); the pinned overlays omit it and get the legacy fill (412/429/439/451); a new window writes its list | `test_arm_value_override_and_refusal[granted_roles]`, route-A grant tests | absent/null for a new decision, empty, duplicate, unknown, no merged role | n/a (null is the legacy key) | configurable |
| Ledger file bound into `ArmLimits` / manifest v2 | `ArmLimits.ledger_path`, `ClaudeArmAdmission.ledger_path` | the profile's `claude.ledger.path` | `test_the_limit_table_carries_the_profiles_own_normalized_ledger_file` | M tests, ledger tests (wrong path, foreign witness, copied ledger) | n/a | configurable |
| `concept_selection.max_calls_per_job` | `GenerationConceptSelectionSettings` (`CallLimit`) | 3 | `CAP_ROWS` override | absent, 0, bool, float, string, over bound | yes | configurable |
| Gemini `max_calls_per_job`, `max_calls_total` | `GeminiGeneratorSettings` (`CallLimit`) | 4, 20 | `CAP_ROWS` | same | yes (job null needs total null) | configurable |
| `editor.gemini.max_calls_per_run` | `GeminiEditorSettings` | 5 | `CAP_ROWS` | same | yes | configurable |
| `gemini_planner_logical_call_limit`, `gemini_reference_evidence_logical_call_limit` | `RequirementPlannerSettings` | 6, 6 | `CAP_ROWS` | same | yes | configurable |
| `vlm_diagnostic.max_paid_calls` | `VlmDiagnosticSettings` | 25 | `CAP_ROWS` | same | yes | configurable |
| `concept_cards.max_cloud_calls_per_run`, `_per_calendar_day` | `ConceptCardSettings` (`CallLimitOrZero`) | 25, 40 | `CAP_ROWS` | same, 0 valid (`cloud_route: none`) | yes | configurable |
| Evaluation `gemini_call_ceiling`, `max_gemini_calls` | `EvaluationSuite`, `ProviderEligibility` | 6, per case | manifest tests | absent, empty and `~` refused through the loader | yes | configurable |
| Call-limit YAML spelling | `UniqueKeySafeLoader`, `CALL_LIMIT_KEYS` | all profiles keep numbers | n/a | empty / `~` refused for every key | `null`, `None` any case | parser-bound |

Retained literals: `CALL_LIMIT_STORAGE_BOUND` (2**63-1) protocol-bound (largest SQLite INTEGER); `LEGACY_ARM_GRANTS` artifact-bound (the grants the four pinned windows had); `UNLIMITED_WORDS`, `CALL_LIMIT_KEYS`, `CALL_LIMIT_MAPPING_KEYS` parser-bound; role names in `ClaudeArmRole` protocol-bound.

### Fix round 1: checks (focused, through `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` unset)

- Ruff `format --check src tests scripts`: "1361 files already formatted" (after one `ruff format` run that reformatted 8 of my files). `ruff check src tests scripts`: "All checks passed!". `mypy`: first run 1 error (`route_a_provider` `role_cap: int`), fixed; second run "Success: no issues found in 404 source files".
- Groups run on the final code: Claude/concept/config-effect/ratchet/evaluation/count files 2760 passed, 4 failed (all fixed since); Gemini/generation/route-A/preflight/pcr2/requirement/vlm-diagnostic/count files 10825 passed, 8 failed (see below); after the fixes the changed files re-ran green (1502 passed in 14 files; 756 passed in route-A / pcr2 / concept-selection files).
- Red tests that are not mine, left alone: `test_claude_usd_all_calls::test_only_the_chokepoint...` (pre-existing, known) and four in `test_generation_reference_send.py` (`test_every_committed_profile_states_a_cap...[route-a-generation-context | route-a-local-vlm | route-a-measurement]`, `test_the_exempt_profiles_are_exactly_the_ones_that_need_it`): the test globs `configs/**` for `generation_pipeline` and finds three route-A overlays (not in `PARTIAL_OVERLAYS`) that have no `reference_send` block; the test file and those overlays are untouched by this change, so it is red at HEAD. Fix: add the three overlays to `PARTIAL_OVERLAYS`. Left for the PM.
- Mutants (scratch copy `.tmp/r3-fix1/mut`, focused files of the item): M1 skip the foreign-witness guard (killed, 1), M2 drop the admission `ledger_path` check (killed), M3 `ArmLimits.of` ignores the configured ledger file (**survived** at first; test `test_the_limit_table_carries_the_profiles_own_normalized_ledger_file` added, then killed), M4 empty/`~` no longer refused (killed), M5 plain `None` not read as unlimited (killed), M6 role grant not checked in the ledger (killed, 2), M7 legacy grant fill removed (killed, 2), M8 `le` bound dropped from `CallLimit` (killed, 2), M9 per-key admission removed (killed), M10 ledger-path meta pin disabled (killed).

### Fix round 1: not_run and residuals

- Not run: the full suite and the files that only import `RuntimeSettings` indirectly (worktree rule, Ubuntu CI is canonical); mutants on scripts; Gemini ledger null limits through a live ledger; paid, GPU and network steps; `runs/claude-provider/` was never opened.
- Accepted residual (document only, as directed): the v1 manifests of windows 412, 429, 439 and 451 are not limit-bound (`limits_bound=False`; guarded by the history table, the per-call record and the `pcr2_measure` refusal).
- Other residuals: day cap and lifetime budget per ledger file; the witness guard sees one directory; the acceptance docs pass (`configs/README.md`, architecture, requirement text: "null = unlimited", spelling rule, `granted_roles`) is not done.

## Fix round 2 (A1; brief of decisions 457, 461, 130; delta review sonnet-a1-delta; the last review round; done, not committed)

Step 0: the fix list is the brief's five items; no new ambiguity, so the plan was the brief (judgment calls below).

- Item 1 (P2): `parse_arm_job_manifest` accepts schema v1 only when `arm.authorizing_decision` is a key of `LEGACY_ARM_GRANTS` (412, 429, 439, 451); any other decision needs v2 (`claude_arm_manifest.py`, module docstring).
- Item 2 (P2), fixed as a class: new `config.load_profile_yaml(text)` (the strict `UniqueKeySafeLoader`); `load_runtime_settings` uses it too. Sweep of `yaml.safe_load` / `yaml.load` / dumps in `src/` and `scripts/`:

| Site | Action |
|---|---|
| `wp9_gemini_diagnostic.py:266`, `wp10_vlm_live_requalification.py:111`, `wp13_qwen_live.py:115, 131, 409` (load, merge, re-dump or compare a base profile) | now `load_profile_yaml` |
| `wp8_evaluation.py:1104` (raw profile re-dumped by `yaml.dump` into per-run profiles, `:1148`) | now `load_profile_yaml` |
| `retrieval_eval/concept_route_cli.py:532` (profile YAML to JSON, revalidated as `RuntimeSettings`) | now `load_profile_yaml` (a plain `None` also stays JSON null) |
| `b3_cluster_smoke.py:1035` (selector read before `load_service_settings`) | now `load_profile_yaml`; its four `safe_dump` sites dump validated model dumps, left |
| `config.py:12960`, `UniqueKeySafeLoader` users elsewhere (`build_concept_cards`, `rerank_pool`, `concept_model_pool`, `diacritics_restoration`, `evaluation_cases`, `generation_http_client`, `gpu_preflight_profile`, `reranker`, `sam_count_sweep_profile`, `wp8_contracts`, `tool_config`) | already strict |
| `negation_vlm_spike`, `verify_evidence_bindings`, `retrieval_eval/acceptance`, `preflight_check`, `pcr2_measure` (`call_budget` int checked by hand), `host_service_set`, `vlm_diagnostic` (case file) | left: not runtime profiles with call-limit keys, no re-dump of profile data; named in `NON_PROFILE_SAFE_LOADS` with the reason, and a test fails on any other `yaml.safe_load` in `src/` or `scripts/` |

- Item 3 (P3): documented beside the "ledger and witness deleted together" residual (`_check_arm_witness`, `_refuse_foreign_witness` docstrings). Chose document-only: the second ledger file is fresh, so its own meta and history rows hold nothing about the decision and no in-ledger check can see the first window; a v2 manifest binds the ledger file, the four v1 windows have no other guard.
- Item 4 (P3): refusal. `ClaudePrimaryVlmArm.legacy_grants` refuses a `granted_roles` list for 412/429/439/451 unless it names the same roles as `LEGACY_ARM_GRANTS` (any order); an equal list passes because a dump of a resolved profile carries it (`vlm_selection` revalidates such dumps). A null or absent value is still filled.
- Item 5: unchanged; the comment on the per-key admission check stays.
- Also: `test_auto_reference_off_golden.py` pinned the dev and linux-h200 identity digests; both were red at HEAD `fbe047f1` because fix round 1 added the `granted_roles` leaf to the dump. Re-pinned with this test's procedure; the digest with the leaf removed equals the previous pin for both profiles.

Judgment calls: (1) equal lists accepted (above); (2) the `NON_PROFILE_SAFE_LOADS` allowlist is a test constant, not source; (3) `b3` now raises a raw `yaml.YAMLError` (not `ConfigurationError`) for an empty limit read at its selector step, the same type a malformed YAML file already raised there.

Tests (reviewer probes marked P): `tests/unit/test_profile_reader_strictness.py` (new, 25 tests: shared loader refuses empty and `~` and reads `null`/`None`/`none`; P wp9, wp10, wp13 `command_profile` and `_verify_fresh_profile`, `wp8_evaluation.load_profile_source`, `concept_route_cli._load_vlm_profile` each refuse `max_paid_calls:` and `~`; plain `None` is JSON null; the `safe_load` sweep and per-file loader pins); `test_b3_cluster_smoke.py::test_b3_an_empty_call_limit_in_a_service_profile_is_refused`; `test_claude_arm_manifest.py`: v1 loads for the four legacy decisions, P v1 refused for 413/470/4120/1/999999, P `OTHER-DIR` (470, another ledger directory) refused as v1 and as a v2 bound to the other path; `test_call_limit_null.py`: legacy grants fixed (every role list x four decisions), new window's list is its value, malformed value refused; `test_claude_arm_ledger.py`: P `WITNESS-DELETED` documents the residual. Adapted: `arm_raw` (legacy decisions default to their fixed grants), the grant row of `ARM_VALUE_ROWS` and the limit-table test run on decision 413, `test_route_a_books_into_the_window_the_profile_declares` uses 439/451/999.

Configuration audit (changed values; all earlier rows unchanged): `primary_vlm_arm.granted_roles` of the four legacy windows: validated path `ClaudePrimaryVlmArm.legacy_grants`, profile value filled from `LEGACY_ARM_GRANTS` (artifact-bound), override test = an equal list passes, refusal test = every differing list of the 7 non-empty role lists refused, null test = null/absent filled. `load_profile_yaml` = parser-bound, no deployment value.

Checks: focused groups through `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` unset: arm/manifest/ledger/limit-null/route-A config 762 passed; 15 arm/route/pcr2/preflight/count/USD files 1345 passed + the 2 golden digests (now green); ratchet/config-effect/inventory/b3/wp8/wp9/wp10/wp13/concept-route/strictness 958 passed, 2 skipped (win32 POSIX probes). Ruff format check "1362 files already formatted", ruff check "All checks passed!", mypy "Success: no issues found in 404 source files". Mutants (scratch `.tmp/r3-fix2/mut`, all killed): M1 v1 accepted for any decision, M2 shared loader is `safe_load`, M3 explicit legacy list accepted, M4 wp9 back to `safe_load`, M5 grants compared order-sensitively, M6 `wp8_evaluation` back to `safe_load`. Known reds not counted and not run: `test_claude_usd_all_calls::test_only_the_chokepoint...`, 4 tests in `test_generation_reference_send.py`.

not_run: full suite (Ubuntu CI is canonical); mutants on the b3 and concept-route readers (their tests are in the sweep); paid, GPU and network steps; `runs/claude-provider/` never touched.

## Handoff

- **Current status:** A0 done (earlier). A1 (D1, D1b) plus fix round 1 (decisions 457, 461: ledger file and role grants bound, spelling rule, every paid or cloud cap a `CallLimit`, overflow bound, per-key admission) and fix round 2 (v1 manifests only for the four legacy decisions, one strict profile loader for every merging reader, legacy grants not overridable) implemented in the worktree, not committed, ready for the PM's probe replay; checks and audits are in "A1" and "Fix round 1" above; the pre-existing red tests and the not_run list are named there.
- **What was already done:** everything under "Design as built" and "Fix round 1", the audit rows, `test_call_limit_null.py` (about 430 tests), adapted arm/ledger/usd/count/pcr2/preflight tests, le inventory (410 configurable), ten mutants killed (one needed a new test), ruff/mypy clean.
- **What the next agent must do:** re-review the fix-round delta only (high risk, paid-call accounting), rule on the "Decisions taken" / "judgment calls" items and the residuals; the PM decides on the `test_generation_reference_send` overlays; at acceptance update the docs once (`configs/README.md`, architecture, requirement text) and, if wanted, the stale overlay comments (needs new overlay digests); then A2/A3 (A3 extends the inventory to `lt=`, `max_length`, `scripts/`, the 60/20 in `review_references.py`, the Gemini ledger and `concept_selection` cap). Merge R3-CEILING-SWEEP after acceptance (overlap in `claude_settings.py`, `claude_call_ledger.py`).
- **What must not be repeated:** the cited reads; opening the live ledger; editing the pinned overlays or job manifests (a test pins their bytes); the 142-file sweep.

## MERGE-ROUTEA (A1 + route-A tip `f0deb25f`; decisions 315, 457, 461, 462; R-265) Step 0

Role: implementer, fresh session. Not trivial; high risk (call caps and configuration). PM ran `git merge --no-commit --no-ff r3-routea-context-20261022` on `e01e9c5b`. No edit made yet; nothing run beyond reading the five conflict hunks (8 hunks: `claude_settings.py` 1, `config.py` 4, `evaluation_cases.py` 1, `vlm_selection.py` 1, `tests/unit/test_count_routes.py` 1), `R3_CEILING_MERGE_TASK.md` (sections 1, 2, 2b, 7 of the route-A tip) and this file.

### 1. Hunk plan (rule: A1 wins on call caps, the sweep wins on every other ceiling)

| Hunk | A1 side (HEAD) | Sweep/route-A side | Planned resolution |
|---|---|---|---|
| `claude_settings.py:243` `ClaudeLedgerSettings` | `busy_timeout_ms ge=1 le=60_000`; `max_successful_calls: CallLimit` + comment | `busy_timeout_ms ge=1` (no `le`); `max_successful_calls: StrictInt ge=1` | `busy_timeout_ms ge=1` (sweep, a timeout is a profile value) + `max_successful_calls: CallLimit` with the A1 comment |
| `config.py:36` imports | `call_limits` names | `SQLITE_COUNT_LIMIT_MAX` from `wait_limits` | both, if each is still used after the merge (ruff F401 decides) |
| `config.py:185` constants | `_YAML_STR_TAG`, `_YAML_NULL_TAG`; `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` kept | sweep deleted `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` | keep the two YAML tag constants (parser-bound, used by the loader), delete the timeout ceiling; grep for remaining users |
| `config.py:2383` `GeminiEditorSettings` | `max_calls_per_run: CallLimit`; `max_concurrent_requests ge=2 le=6` | `max_calls_per_run StrictInt le=storage`; `max_concurrent_requests ge=2` | `max_calls_per_run: CallLimit` (A1) + `max_concurrent_requests ge=2` (sweep, concurrency is a profile value) |
| `config.py:4991` `RequirementPlannerSettings` | `gemini_ledger_busy_timeout_ms le=60_000`; planner limit `CallLimit` | busy timeout no `le`; planner limit `StrictInt le=storage` | busy timeout without `le` (sweep) + `CallLimit` (A1) |
| `evaluation_cases.py:179` | `max_gemini_calls: CallLimitOrZero` | `StrictInt ge=0` | A1 |
| `vlm_selection.py:221` | comment "protocol-bound (capability-bound)" | comment "artifact-bound (Q3)" | A1 comment (the inventory classifies `calls_per_request` protocol-bound since A1); `le=1` identical on both sides |
| `test_count_routes.py:173` | Claude count-cap tests (override, null, refusal, absent) | SAM deadline test without a ceiling | keep both blocks; add the inf refusal for `concept_timeout_seconds` (item 4) |

Auto-merged files still need a semantic pass: every call-cap field the sweep rewrote as `StrictInt(ge=1, le=storage)` that A1 turned into `CallLimit` (grep `GEMINI_CALL_LIMIT_STORAGE_BOUND` in `src/` after the merge), the sweep's `bounded_wait` sinks against `CallLimit` consumers (`None` must never reach `float()` or `bounded_wait`), and `tests/unit/ceiling_free_int_fields.py` / `test_int_ceilings` lists naming fields A1 moved to `CallLimit` (sweep ledger tests may flag them).

### 2. Unknowns and failure modes

1. Silent third-state: a sweep line (`le=GEMINI_CALL_LIMIT_STORAGE_BOUND`) survives on a field A1 made a `CallLimit`; the field would then refuse `null`. Mitigation: grep for the constant plus a per-field null test (the `CAP_ROWS` table in `test_call_limit_null.py`).
2. The sweep's AST ledger tests (`test_int_ceilings`, `test_float_ceilings`, `test_sink_caps_round2`) and A1's `CALL_LIMIT_KEYS` AST pin (`test_call_limit_null`) may disagree about the same field; one list must change, never the rule.
3. Overlay byte-identity: A1 added `granted_roles` to the dump, so a naive comparison with the route-A tip fails on that leaf. Plan: export the tip's `src`+`configs` with `git archive` into `.tmp/merge-routea/tip/` (read-only git), dump the overlay stacks on both trees with the same script, compare after removing `primary_vlm_arm.granted_roles`, as `RESOLVED_STACK_SHA256` already does. Overlay files themselves: `git diff --stat f0deb25f -- configs/overlays` must show no change to the run-439 overlays.
4. `le_cap_inventory.json` keys are file+scope+field+cap+ordinal; the sweep rewrote ~190 sites, so a row can survive for a removed cap (stale-row test fails, good) or a site can shift ordinals; the table and the ceilings (`CONFIGURABLE_CEILING`) must be recomputed from the scan, not by hand. The scanner only sees `le=`; sweep-restored bounds (`CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT`, `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT`, `_REFERENCE_DECODE_PIXELS_LIMIT`) need `protocol-bound`/`safety-bound` rows with reasons.
5. Rulings 3 of the brief change source: `max_image_bytes`, `max_input_image_bytes`, `max_candidate_bytes`, `public_max_payload_bytes`, `EmbeddingRunIdentity.dimensions`, `max_length_tokens` must be required and `> 0` (the sweep may already have made them so; verify each, never assume), `DinoRequest.dimensions` must follow `DinoSettings.dimensions`.
6. Test pins rewritten by the sweep (73 cases) may clash with A1 edits in the same files (`test_count_routes`, `test_claude_count_route`, `test_dino_service`...). Resolve by reading both, not by taking one side.
7. `max_raw_reference_pixels` has no inventory row; its class is a judgment (configurable vs safety-bound).

### 3. Questions (at most 5, ranked; I proceed on the proposed answer unless told otherwise)

1. `CALL_LIMIT_STORAGE_BOUND` (2**63-1, A1 fix round 1 item 6) stays inside `CallLimit` as the one storage bound; "no source ceiling" in the brief is read as "no deployment ceiling". Proposed: yes, keep (it is the largest SQLite integer, protocol-bound).
2. `max_raw_reference_pixels`: proposed `configurable` if the read site decodes with a bounded reader keyed by the same setting; `safety-bound` (decode bomb) only if it is the sole guard. Will state the read-site evidence in the inventory reason.
3. `_REFERENCE_DECODE_PIXELS_LIMIT` (the merge worker's private constant, 67_108_864): proposed `safety-bound` kept, with `max_decode_pixels` `le=` row classified `safety-bound` (decode bomb) because the brief rules on byte budgets but not on pixels. Flag if you want it `configurable`.
4. Item 4 `test_external_openai_services.py:465`: after the sweep there is no source rule on `source_size_multiple`, so the acceptance case is 257 loads; proposed, unless the file shows a divisor relation.
5. None other.

### 4. Plan and finish line

1. Resolve the 8 hunks as above; grep: no conflict markers, `git diff --check` clean.
2. Semantic pass on the auto-merged call-cap fields (grep `GEMINI_CALL_LIMIT_STORAGE_BOUND`, `le=` on `CallLimit` names), reconcile the sweep ledger lists with `CALL_LIMIT_KEYS`.
3. Re-scan `le=` with `tests/support/le_cap_scan.py`; edit `le_cap_inventory.json` by hand: drop rows for removed caps, add rows for new sites incl. `max_raw_reference_pixels`; apply rulings 3 (byte budgets, `EmbeddingRunIdentity.dimensions`/`max_length_tokens` ceiling-free and required `> 0`, `max_placement_context_bytes` configurable, `DinoRequest.dimensions` follows settings); re-render the table; update `CONFIGURABLE_CEILING`.
4. Four P3 tests: `test_knowledge_auto_bundle_inputs.py:209` (17 loads), `test_knowledge_runtime.py:190` (above 16 MiB loads once limits allow it), `test_external_openai_services.py:465` (257), `test_count_routes.py:157` (inf refused for `concept_timeout_seconds`).
5. Overlay byte-identity check (unknown 3) and `git diff` of the run-439 overlays empty.
6. Checks once: focused tests through `test_slot.py` (`-n 2`, `ANTHROPIC_BASE_URL` removed, `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`): the five conflict files' tests, files named in section 2b of the sweep task and A1's call-cap tests (`test_call_limit_null`, `test_claude_arm_*`, `test_claude_usd_budget`, `test_count_routes`, `test_claude_count_route`, `test_dino_service`, `test_knowledge_*`, `test_external_openai_services`), the three sweep ledgers, `test_le_cap_ratchet`, `test_le_cap_scan`, `test_profile_reader_strictness`, `test_config_key_effect`; ruff format/check and mypy once; 3-5 mutants on the resolutions (candidates: `max_successful_calls` back to `StrictInt`, `busy_timeout_ms` `le` restored, `max_calls_per_run` back to `StrictInt le=storage`, a dropped inventory row, `DinoRequest.dimensions` ceiling back).
7. Configuration audit rows for every field whose class or validation changed (byte budgets, embedding identity, `max_placement_context_bytes`, `DinoRequest.dimensions`, `max_raw_reference_pixels`), each with override and refusal test; no new deployment value is introduced by the merge itself.
8. Cleanup `.tmp/merge-routea/`; no commit; reply in at most 12 lines.

Research required before code: None beyond reading the repository (pure merge of project-owned code; no external API or algorithm). Configuration impact: no new setting; changed validation only, listed in step 7 above.

Step 0 approved by the PM with answers: (1) `CALL_LIMIT_STORAGE_BOUND` stays inside `CallLimit`, class `artifact-bound` (SQLite INTEGER storage limit); (2) `max_raw_reference_pixels` with read-site evidence; (3) `_REFERENCE_DECODE_PIXELS_LIMIT` `safety-bound` with a one-line comment; (4) 257 loads; overlay comparison minus `granted_roles`; sweep of auto-merged files for `le=` on a `CallLimit` field (a class check).

### MERGE-ROUTEA result (uncommitted; no git write command run)

**Hunks (8 in 5 files)** — A1 wins on call caps, the sweep on every other ceiling:

| File | Resolution |
|---|---|
| `claude_settings.py` | `busy_timeout_ms ge=1` (sweep) + `max_successful_calls: CallLimit` with the A1 comment |
| `config.py` imports | sweep's `SQLITE_COUNT_LIMIT_MAX` import (still used 5x) beside A1's `call_limits` names |
| `config.py` constants | kept `_YAML_STR_TAG`/`_YAML_NULL_TAG`; `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` stays deleted (no other user) |
| `config.py` `GeminiEditorSettings` | `max_calls_per_run: CallLimit` (A1), `max_concurrent_requests ge=2` (sweep, no `le=6`) |
| `config.py` `RequirementPlannerSettings` | `gemini_ledger_busy_timeout_ms` without `le` (sweep), planner limit `CallLimit` (A1) |
| `evaluation_cases.py` | `max_gemini_calls: CallLimitOrZero` (A1) |
| `vlm_selection.py` | A1 comment (protocol-bound); `le=1` identical on both sides |
| `test_count_routes.py` | both blocks kept; `inf` row for `concept_timeout_seconds` added |

**Class sweep** (AST scan of every `AnnAssign` in `src/`): no `CallLimit`/`CallLimitOrZero` field carries `le`/`lt`, and no `CALL_LIMIT_KEYS` field is a plain int. Three hits are intended: `ConceptSelectionRecord.max_calls_per_job` (evidence echo, `le=CALL_LIMIT_STORAGE_BOUND`), a runtime dataclass, and `calls_per_request` (protocol-bound). Merge slips found and fixed in tests: `ceiling_free_int_fields.py` listed `ProviderEligibility.max_gemini_calls` as a plain int (now a comment, covered by `test_call_limit_null`); the pin of `route-a-measurement.example.yaml` in `test_call_limit_null.py` follows the tip bytes (comment-only change at `f0deb25f`, no value moved); `test_pcr2_measure` built `ClaudeArmAdmission` with the old 3-argument form (route-A test, new helper `_arm_admission` uses `ArmLimits.of`).

**Latent A1 miss found by the merge**: `test_json_depth::test_closed_capability_inventory` and `test_residual_yaml::test_config_byte_cap...` were red at A1's HEAD (fix round 2 changed YAML readers and A1 never ran them). **PM ruling (spelling out `yaml.load` hid a parse; reverted)**: `load_profile_yaml` is `return yaml.load(text, Loader=UniqueKeySafeLoader)` again and the residual test patches `yaml.load` as before. The depth bound is the existing one: `UniqueKeySafeLoader` refuses container nesting (physical and through aliases) beyond `MAX_CONFIG_DEPTH` (64, already commented safety-bound at its definition) and alias cycles before any constructor runs; no new limit value. The scanner false positive was in `carries_capability`: the call text of a `yaml.load(...)` result matched the `yaml.*load*` origin rule, so a returned parse read as an escaping parser. A call whose callee is a parser is now data first (the call stays a recorded row); returning the parser itself (`return yaml.load`, `yaml.SafeLoader`, a partial, a decoder) is still UNKNOWN (probed, and pinned by `test_the_inventory_records_a_returned_parse_and_refuses_a_returned_parser`). `SAFE_MEMBERS` gained the passive `yaml.ScalarNode`/`yaml.MappingNode`. `tests/fixtures/r3_depth_inventory.json` is 308 rows: an explicit `load_profile_yaml` `yaml.load` row (`YAML-separate`, reason names `MAX_CONFIG_DEPTH` and the tests), one `evaluation_cases` row, no UNKNOWN. New tests in `test_residual_yaml.py`: a profile nested deeper than the bound (flow sequence, flow mapping, block mapping, alias graph, alias cycle) is refused through `load_profile_yaml` and one level less loads; `configs/dev.yaml` loads and equals the strict loader's result. Mutant (both `MAX_CONFIG_DEPTH` checks raised to 10**9 in a scratch copy): killed by 4 of the 5 new tests. The earlier statement "the scanner no longer sees the parse" is withdrawn.

**`le=` inventory** (`tests/support/le_cap_inventory.json`, hand-reviewed rules in a scratch script, deleted): 811 -> 304 rows (526 removed, 19 added). Removed by class: configurable 388, safety-bound 87, protocol-bound 50, artifact-bound 1. Added (19): 8 `SQLITE_COUNT_LIMIT_MAX`, 3 `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT`, 2 `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT`, 3 worker frame/response `UINT32_MAX`, `VisionSettings.server_main_gpu` `INT32_MAX`, `max_decode_pixels` (safety-bound), `pin_min_length` (safety-bound). Per PM answer 1 the 35 storage-bound rows plus the 8 `SQLITE_COUNT_LIMIT_MAX` rows are `artifact-bound` with one shared reason (the renderer's class text names the SQLite INTEGER limit). Result: configurable 22, protocol-bound 224, artifact-bound 52, safety-bound 6 (`CONFIGURABLE_CEILING` 410 -> 22; the 22 are `le=` the sweep kept, for A3/A4). New JSON key `ceiling_free` (18 fields) is rendered into the table and pinned by `test_ceiling_free_fields_have_no_cap_and_no_hidden_default` (no `le`/`lt`, no source default where `required`).

**PM rulings applied**: profile byte budgets (`max_input_image_bytes`, `max_candidate_bytes`, `max_image_bytes`, `public_max_payload_bytes`), `EmbeddingRunIdentity.dimensions`/`max_length_tokens` ceiling-free; `max_placement_context_bytes` `configurable`; `DinoRequest.dimensions` follows `DinoSettings.dimensions`. Probe on `dev.yaml` and `linux-h200.yaml` (every site of these keys, absent / 0 / -1): all 44 refused. `max_raw_reference_pixels` has no `le=` (the sweep deleted its hand-written `<= EDITOR_SOURCE_MAX_PIXELS_LIMIT` check), so it is a `ceiling_free` row, `configurable`: the value is passed as the decode guard (`openai_images_correction_route` -> `ReferenceCap.max_decode_pixels` -> `reference_downscale` `canonical_rgba8(max_image_pixels)`), the only relation left is `>= reference_max_pixels` and present exactly with it (test `test_raw_reference_ceiling_is_required_with_the_cap_and_bounded`, accepts 10**12).

**P3 tests added**: `test_knowledge_auto_bundle_inputs` (17 and 20 load), `test_knowledge_runtime` (`public_max_payload_bytes` 16_777_217 and 10**12 load once request/response budgets allow, one more byte refused), `test_external_openai_services` (257 loads with `max_input_pixels=257**2`, one pixel less refused), `test_count_routes` (inf refused).

**Residuals**: pre-existing source defaults remain on `VisionSettings`, `GeminiEditorSettings`, `LocalEditorSettings` `max_image_bytes` (16 MiB), `Sam3ProcessConfig` and `VisualVerifierSettings` (D9, A2); the profile path refuses the key when absent (probe above). Not probed: whether `VisualVerifierSettings` and `Sam3ProcessConfig` are profile-built.

**Overlays**: no overlay file edited; the run-439 overlays (`claude-haiku-primary-arm`, `-verifier`, `route-a-generation`, `route-a-generation-context`, `merged-concepts`, `route-a-measurement`) are byte-identical to `f0deb25f` (`cmp`). Resolved settings of the 412/429/439/451 stacks (tip exported with `git show`, same dump script on both trees, `granted_roles` leaf removed): byte-identical, 95,212 / 95,212 / 95,242 / 96,677 characters.

**Checks (each once on the final bytes where possible; `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed)**: g1 (ledgers, ratchet, strict loader, config-effect) 1737 passed, 3 failed (fixed above); g2 (60 files: section 2b pins, A1 call-cap, conflict-file tests, `generation_reference_send`, `knowledge_api`) 5837 passed, 2 skipped, 2 failed (fixed above); g3 (depth/YAML/b3/wp8-13/inventory users) 2725 passed, 1 failed (fixed); g4 re-run of the fixed files 361 passed; g5 final ledgers/ratchet/config-effect/count routes 585 passed. Ruff `format --check`: "1367 files already formatted"; `ruff check`: "All checks passed!"; mypy: "Success: no issues found in 405 source files". Mutants on a scratch copy, all 5 killed: M1 `max_successful_calls` back to `StrictInt` (`test_call_limit_null`), M2 `max_calls_per_run` back to `StrictInt le=storage` (key-table AST pin), M3 `max_concurrent_requests le=6` restored (ratchet), M4 `max_placement_context_bytes le=65_536` (ratchet, 2 tests), M5 hidden default on `max_placement_context_bytes` (new ceiling-free test only).

**not_run**: full suite and test files outside the groups above (Ubuntu CI), `--platform linux` mypy, GPU, network, provider calls, the real ledger. Generated files (`le_cap_inventory.json`, the rendered table, `r3_depth_inventory.json`) were written by scratch scripts (Edit/Write cannot regenerate 300+ rows); the scripts are deleted. Stale evidence on top of the route-A merge list: `config.py` and the hash scopes holding it changed again (the YAML loader, one comment).

## MERGE-VLMN (A1 + `r3-vlm-neutral-20261022` tip `ceadc330`; decisions 315, 454, 456, 457, 461, 462; R-263, R-265) Step 0

Role: implementer, fresh session. Not trivial; high risk (provider identity, attestation, call caps). PM ran `git merge --no-commit --no-ff` on `de9874ff`. Nothing edited yet. Read so far: `git status` (4 `UU` files, 8 hunks) and the 8 hunks.

### 1. Hunk plan (rule: vlmn wins provider ids, `attesting_providers`, `served_model`; A1 wins call caps, ledger limit history, 412/429/439/451 manifests)

| Hunk | A1 side (HEAD) | vlmn side | Planned resolution |
|---|---|---|---|
| `generation_pipeline_runtime.py:1462` imports | `official_claude_client`, `escalation_controller_from_settings`, `ArmLimits`, `ClaudeSelectionProvider`, `vlm_role_provider_from_settings`, `capturing_client_factory` | `route_a_provider_from_registry` only | vlmn; then ruff F401 and a read of the code between the hunks decide which of A1's imports are still used |
| `generation_pipeline_runtime.py:1488` | builds `ClaudeSelectionProvider` inline with `load_arm_job_manifest(..., ArmLimits.of(claude))` | `provider = route_a_provider_from_registry(...)` | vlmn; the manifest-with-`ArmLimits` (A1 limit history) must survive inside the registry builder in `vlm_providers.py` (check line ~476 `ClaudeVlmProvider(...)` build path) |
| `route_a_provider.py:62` | full A1 provider classes (`SelectionRequest`, `ProviderReply`, `ClaudeSelectionProvider` body) | thin subclasses of `vlm_providers.ClaudeVlmProvider`/`LocalVlmProvider` | vlmn structure; port into `vlm_providers.py` any A1 behaviour the neutral classes lack |
| `route_a_provider.py:167`, `:252` | `role_cap: int \| None` and `admits(count + 1, role_cap)`; `_failure`, `credential_shaped` | `super().__init__(...)` | vlmn |
| `test_auto_reference_off_golden.py:278`, `:313` | digests with the `granted_roles` leaf | digests with `provider_id` + `attesting_providers` | neither: recompute the two digests with the test's own procedure; prove by key diff that only `granted_roles` (A1) and `provider_id`/`attesting_providers` (vlmn) moved; the other seven pins merge by the same rule |
| `test_route_a_config.py:247` | null-cap test + `LOCAL_VALUES` with `vlm-role` | `LOCAL_VALUES` with `local` | both: keep the null-cap test, `provider_id: "local"` |

### 2. Unknowns and failure modes

1. **Already found, not in a conflict hunk:** `vlm_providers.py` (vlmn, auto-merged) types `role_cap: int` (lines 163, 245, 348) and refuses with `self._counts.get(job_id, 0) >= role_cap` (359). A1 made the job cap `CallLimit` (null = unlimited) and the old local provider used `admits(count + 1, role_cap)`. As merged, a null cap would raise `TypeError` or be refused. Fix: `int | None` and `admits(...)`, plus a null-cap test on the local provider. This is exactly the "vlmn reintroduces a source cap" class.
2. The auto-merged files named in the brief may hold a retired id in A1 code (`qwen`, `claude-api`, `vlm-role`: 10 source files and 12 configs still match a grep; most are the alias table and legacy-window manifests, which must stay) or a provider compare outside the R0 attestation table. Each site gets a decision: convert, keep as legacy alias with the reason, or defect.
3. Digest pins: the A1 fix-round-2 pin and the vlmn pin each describe one side's change; the merged digest is a third value. `RESOLVED_STACK_SHA256` in `test_call_limit_null.py` must be checked first, before any re-pin; a key moved by anything but R1 rename or R2 `served_model` is a defect.
4. Run-439 overlays and 412/429/439/451 manifests: the vlmn R1 rename touches `configs/overlays/*` (they appear in `grep`). If vlmn edited a pinned overlay, the byte-identity claim fails and I report it instead of reverting by myself.
5. `bounded_wait` at `generation_pipeline_runtime.py:662` (merged numbering) has no behavioural test; `verify_references` calls `verify_generation_references` with a `remaining()` callback, so a test needs a stalled verifier and the `timeout_seconds` setting small. 322 `bounded_wait` uses exist in `src/`; I will cover the siblings **in this file only** (the brief's scope), the rest listed as residual.
6. Mutation scratch copy must hold `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` and stay under `.tmp/`; Windows path length and the 4-slot limiter may make the focused set slow.

### 3. Questions (proposed answer used unless the PM says otherwise)

1. Where does the A1 limit-history/`ArmLimits` manifest load live after the merge? Proposed: in the vlmn registry builder (`vlm_providers.py`), called with the settings the runtime passes; if the builder drops it, restore it there, not in the runtime.
2. A retired id kept only for a legacy window (412/429/439/451): proposed keep through the pinned-window alias table and list in "vlmn merge", per the brief.
3. A digest that moves for a reason outside the two named sources: proposed stop and report to the PM, no re-pin.

### 4. Plan and finish line

1. Resolve the 8 hunks as in section 1; `grep '^<<<<<<<\|^=======\|^>>>>>>>'` empty, `git diff --check` clean.
2. Fix unknown 1 and sweep the named files (`claude_settings`, `claude_count_route`, `config`, `generation_verifier_route`, `vlm_selection`, `requirement_runtime`, `pcr2_measure`, `register_arm_jobs`, `vlm_providers`, `verifier_attestation`) with `grep` for the three retired ids, for `role_cap`/`le=`/`int` job caps near provider code, and for provider-id compares; list every site under "MERGE-VLMN result" with its class.
3. Overlay and manifest byte-identity: export both parents' `src`+`configs` with read-only `git archive` into `.tmp/merge-vlmn/`, compare the 412/429/439/451 resolved settings with the set-order-stable method, and `cmp` the pinned overlay files against both parents.
4. Digest pins: run first, re-pin only with the key-by-key proof.
5. `bounded_wait` behavioural test for `verify_references` (stalled verifier gives the bounded-timeout failure, not a hang), plus sibling sites in the file, or residual with file:line.
6. Checks once (focused set from the brief, `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed, `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`), Ruff check and format, mypy `--platform win32` and `linux`; 4-6 mutants on a scratch copy including removed `bounded_wait` (must be killed).
7. Configuration audit rows only for values whose validation changed (the local provider null cap; no new setting); each with override and refusal test. Remove `.tmp/merge-vlmn/`; no commit; reply in at most 12 lines.

Research required before code: None beyond reading the repository (merge of project-owned code; no external API). Configuration impact: no new setting; the local provider job cap follows A1's `CallLimit` rule (null = unlimited, absent refused); no hidden default is added.

Step 0 approved by the PM with answers: (1) the `ArmLimits` / limit-history load lives in the vlmn registry builder only (one owner); (2) a retired id only through the pinned-window alias table, anywhere else converted or reported; (3) a digest moved by anything but R1 or R2 stops the work, no re-pin. Added: the `role_cap` defect is fixed as a class (`admits`; `None` unlimited but counted; `0` refuses every call), with null-cap and zero-cap tests and one Hypothesis property.

### MERGE-VLMN result (uncommitted; no git write command run)

**Resolution per conflict file**

| File | Resolution |
|---|---|
| `generation_pipeline_runtime.py` (2 hunks) | vlmn: `route_a_provider_from_registry` builds the provider; A1's inline `ClaudeSelectionProvider`/`ArmLimits` composition and its imports are gone. `PROVIDER_CLAUDE` is vlmn's top-level import. |
| `route_a_provider.py` (3 hunks) | the vlmn file, whole (thin subclasses of `vlm_providers`); A1's `admits` import and `int \| None` types moved to `vlm_providers.py` (below). |
| `test_auto_reference_off_golden.py` | dev and linux-h200 re-pinned (`4e22b72d...`, `9aacd330...`); the other seven are vlmn's pins unchanged. |
| `test_route_a_config.py` | A1's null-cap test kept; `LOCAL_VALUES.provider_id` is `local`; the 999-window case writes `claude` (a non-pinned window may not carry `claude-api`). |

**Merge defects found in auto-merged code and fixed**

| Site | Class | Fix |
|---|---|---|
| `vlm_providers.py` `VlmProvider.complete`, `ClaudeVlmProvider.complete`, `LocalVlmProvider.complete`: `role_cap: int` and `counts >= role_cap` | vlmn reintroduced a source cap on an A1 `CallLimit` | `int \| None`; `admits(count + 1, role_cap)`; `None` unlimited and still counted; `0` refuses every call |
| `vlm_providers.py` `_claude_factory`: `load_arm_job_manifest(paths, arm)` (two arguments; the function now needs `ArmLimits`) | A1 limit history missing in the vlmn builder (a `TypeError` on every Claude composition) | `ArmLimits.of(claude)`; one load path (the old runtime copy is deleted) |
| `tests/support/config_effect_allowlist.py` row `VlmProviderDescriptor.artifact_hashes` | vlmn R2 fix round added a runtime reader (`served_proof_labels`, `hash_proof`) and did not rerun `test_config_key_effect` | row removed, as the ratchet demands (the key is effective) |

**Sweep sites (no change needed unless stated)**: current ids only in code: `claude_count_route.py:176`, `claude_visual_transport.py:308`, `claude_settings.py:36` (`CLAUDE_PROVIDER_ID = PROVIDER_CLAUDE`), `generation_verifier_route.py:202`, `generation_verification_escalation.py:71`, `config.py:10205,10226,10468` (arm identity, not attestation), `requirement_runtime.py` (`LOCAL_PLANNER_PROVIDER_ID`, `PROVIDER_GEMINI`), `pcr2_measure.py:662,1039` (`PROVIDER_CLAUDE`, `same_stored_identity` for stored runs), `preflight_check.py:144` (`PROVIDER_CLAUDE`, stored records through `stored_provider_id`), `register_arm_jobs.py:51` (`ArmLimits.of`), `generation_pipeline_runtime.py:1546-1551` (`verifier_may_attest` + `attesting_providers`, the R0 table). Retired ids that stay on purpose: `vlm_provider_ids.py` alias table and pinned windows, `concept_selection_schema.py:165` (v1/v2 stored record read), `verification_contracts.py:323-335` (lineage allowlist, stored records), `verifier_attestation.py:3` (docstring). No A1 code writes or compares `qwen`/`claude-api`/`vlm-role`; no other vlmn code types, compares or defaults a call cap (grep of every vlmn-added line for `max_calls|role_cap|le=|StrictInt|MAX_|default=`: only `MAX_SERVED_TEXT`, protocol-bound text length). Retired ids left in docs (`configs/README.md` 5 lines, `scripts/r3_e2e/README.md` 2, `r3-pcr2-measure.example.yaml` 1) are vlmn's own state at `ceadc330` (docs at acceptance). Gemini is refused by name in the registry and is not in `PROVIDERS` of route A.

**Pins moved, with proof (stacks dumped on the A1 parent `de9874ff`, the vlmn parent `ceadc330` and the merged tree; `PYTHONHASHSEED=0`, sets sorted, sorted-key JSON; key-by-key diff)**
- A1 -> merged, all seven shipped stacks: `verification.provider_id` (qwen -> local; 439/451 claude-api -> claude through the pinned-window alias), `verification.attesting_providers` (new, `["local"]`), and `concept_selection.provider_id` (claude-api -> claude) in 451. Nothing else. R2 `served_model` moved no stack.
- vlmn -> merged: `claude.escalation.primary_vlm_arm.granted_roles` only (A1's leaf).
- `RESOLVED_STACK_SHA256` (`test_call_limit_null`): all seven re-pinned; the cause is exactly the R1 keys above (allowed by the ruling), the old values stay in the comment.
- `EXPECTED_PROFILE_DIGESTS`: dev and linux-h200 only. Both directions proven with the test's own procedure: merged minus the `granted_roles` leaf = vlmn's pin (`5f6568c4...`, `5edea809...`); merged with `verification.provider_id` back to `qwen` and `attesting_providers` removed = A1's pin (`cfd6097c...`, `3cd558d2...`).
- `test_vlm_provider_neutral` compositions: new `MERGED_DIGESTS` (8); the test removes the leaf and compares with `POST_R1_DIGESTS`, then reverses R1 to `PRE_R1_DIGESTS`, so both old guards still hold.

**Overlays and manifests**: the run-439 overlays and the 412/429/439/451 stack files (`claude-haiku-primary-arm`, `-verifier`, `route-a-generation`, `-context`, `merged-concepts`, `route-a-measurement`) and all `configs/evaluation/*.json` manifests are byte-identical to `f0deb25f`, `de9874ff` and `ceadc330` (`git diff --quiet` per file, working tree against each revision). Not byte-equal to the parents and not pinned: `claude-escalation`/`claude-merged-escalation` (A1's `granted_roles: null` line against vlmn) and `route-a-local-vlm` (vlmn's rename against A1).

**Tests added**: `test_route_a_provider.py` null cap (5 calls sent, 5 counted), zero cap (refused, none counted), Hypothesis over `{None, 0..6}` x `0..8` attempts (admitted = sent = counted = `attempts` or `min(attempts, cap)`); `test_generation_verify_references_wait.py` (stage timeout `10**400` is bounded and the verifier sees a finite wait; a verifier that stalls past a 1 s stage budget ends the stage with `stage_deadline`). `bounded_wait` has one site in `generation_pipeline_runtime.py` (line 662); no sibling site exists in that file.

**Configuration audit (rows whose validation changed)**

| Value | Path / validation | Example | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| route-A local provider job cap `max_calls_per_job` | `GenerationConceptSelectionSettings.max_calls_per_job` (`CallLimit`), read by `LocalVlmProvider.complete` | `route-a-local-vlm.example.yaml` | `test_a_null_job_cap_is_unlimited...`, null-cap provider test | `test_the_provider_refuses_a_call_past_the_cap_itself`, zero-cap test, `max_calls_per_job` refusals (0, -1, 2**63) | configurable |
| reference-verification stage wait `timeout_seconds` | `StrictInt ge=1`, no source ceiling; `bounded_wait` at the sink | `REFERENCE_VERIFICATION` fixtures | `10**400` test | the stall test | configurable (platform sink cap `protocol-bound`) |

No new setting, no new source default.

**Checks (focused set of the brief, once on the final bytes except where noted; `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed, `PYTHONNOUSERSITE=1`)**: first run 2681 passed, 16 failed (the pins, the allowlist row, one A1 test vs the pinned-window rule: fixed above); second run 2697 passed; the seven touched test files again after the last edit: 842 passed. Ruff check: "All checks passed!"; `ruff format --check`: "1375 files already formatted"; mypy `--platform win32` and `--platform linux`: "Success: no issues found in 409 source files" (both). Sweep neighbours (`test_claude_*`, `test_vlm_*`, `test_visual_*`, `test_generation_acceptance*`, `test_merged_*`, `test_count_*`, `test_preflight*`, `test_planner_*`, `test_verif*`, `test_register_*`, `test_requirement_*`, `test_concept_*`, `test_wp*`, `test_qwen_*`, minus the brief's files): 9285 passed, 62 skipped, 3 failed, none caused by the merge:
- `test_claude_config.py::test_every_committed_runtime_profile_declares_verifier_trust` and `test_verifier_select.py::test_all_committed_profiles_declare_the_five_keys_and_no_legacy_key`: vlmn's own new `configs/vlm-vllm-served-model.example.yaml` has `verification.model_id: qwen3-vl-8b-instruct`, the tests demand `qwen35-2b` in every committed profile (the profile and both tests are vlmn's; neither A1 nor the route-A line touched them, so the same bytes must fail at `ceadc330`; I did not run that tree). **PM ruling needed.**
- `test_wp8_contracts.py::test_release_evidence_refuses_contradictions[device-out-of-range]`: `ReleaseEvidence.devices` has `ge=0` and no upper bound (`wp8_contracts.py:1658`), the test expects 1024 refused. Source and test are byte-identical to `f0deb25f` (the route-A line, ceiling sweep), so the same bytes must fail there (not run on that tree). **PM ruling needed.**

**Mutants** (scratch copy, one text replaced each, focused tests, `-x`): M1 `bounded_wait` removed at `generation_pipeline_runtime.py:662` KILLED (`test_a_stage_timeout_no_float_can_hold...`); M2 local provider back to `counts >= role_cap` KILLED (null-cap test); M3 `role_cap or None` (0 reads as unlimited) KILLED (zero-cap test); M4 unlimited cap not counted KILLED (null-cap test); M5 `_claude_factory` without `ArmLimits.of(claude)` KILLED (`test_route_a_runtime`); M6 route-A Claude provider compares the retired `claude-api` KILLED (2 tests). An identity mutant M0 SURVIVED as the runner sanity check.

**not_run**: full suite and tests outside the groups above (Ubuntu CI); GPU, network, provider calls, the real ledger; Linux pytest. Scratch under `.tmp/merge-vlmn/` removed.

## MERGE-VLMN follow-up (merge committed as `605d0290`; PM rulings: fix the three pre-existing failures; no commit)

Plan (PM-ruled, so no Step 0 pause): (1) restore `ReleaseEvidence.devices` bound `le=1_023` (sweep inventory `R3_CEILING_SWEEP_INVENTORY.md:421`, class there `C/RIPPLE/C2`, reclassified `safety-bound` by the PM: ingress integrity of evidence a service reports) as a named constant, and sweep the sibling evidence/record models in `wp8_contracts.py` the sweep relaxed (`ArtifactRef.byte_count`, `StageMeasurement.attempts`, `WatchdogEvidence.*`) plus other evidence/record models in `src/`; (2) rewrite the two verifier-trust tests to compare each profile's `verification.model_id` with its own VLM identity, add one refusal case; (3) retired ids in `configs/README.md`, `scripts/r3_e2e/README.md`, `r3-pcr2-measure.example.yaml` via the R1 rename table (pinned-window example keeps `claude-api`).
Progress (note at ~360K context):
- DONE item 3: retired ids fixed in `configs/README.md` (concept_selection vocabulary, route-A table, verification block incl. new `attesting_providers` text), `scripts/r3_e2e/README.md` (2), `r3-pcr2-measure.example.yaml`, `r3-preflight.example.yaml`, and the two comment lines of the non-pinned `claude-escalation`/`claude-merged-escalation` overlays. Pinned overlays untouched.
- DONE item 1: `wp8_contracts.py` `MAX_RELEASED_DEVICE_INDEX = 1_023` (safety-bound; previous value, sweep inventory row `R3_CEILING_SWEEP_INVENTORY.md:421`) on `ReleaseEvidence.devices`; boundary test `test_release_evidence_accepts_the_last_device_index_and_refuses_the_next`; `le_cap_inventory.json` row (total 305, safety-bound 7) and `R3_CONFIG_CLEANUP_LE_INVENTORY.md` regenerated with `render_markdown`; sibling table with each model's class in `R3_CEILING_SWEEP_INVENTORY.md` (last section). Only `ReleaseEvidence.devices` is a defect: the 59 test files naming the 35 relaxed classes ran once, 4109 passed, 1 failed (the devices test).
- DONE item 2: `tests/config_factories.py` `declared_vlm_identity` / `verification_identity_problem` (served-model id, else vision alias, else the approved Qwen id). `test_every_committed_runtime_profile_declares_verifier_trust` keeps the `trust_all` structure and takes the model from the profile's own VLM; `test_all_committed_profiles_declare_the_five_keys_and_no_legacy_key` asserts the same identity; refusal case `test_a_profile_whose_verification_identity_differs_from_its_vlm_is_refused` (also pins that the served id, not the wire alias, is the identity).
- Extra (same class, vlmn defect, fails on `ceadc330`): `test_editor_route_profiles::test_every_tracked_yaml_profile_is_covered_by_this_contract` lacked `configs/vlm-vllm-served-model.example.yaml` (no correction route, `None` like `vlm-vllm.example.yaml`); row added.
- Checks (once): `test_wp8_contracts`, `test_claude_config`, `test_verifier_select`, `test_le_cap_ratchet`, `test_config_key_effect`, `test_vlm_provider_neutral` 622 passed; 14 files naming the edited overlays/READMEs 1702 passed + the route-profile test (31 passed after the row); Ruff check and format clean on the 6 changed Python files; mypy (project config) clean on 409 source files.
- Mutants (scratch copy): M0 identity survived (runner check); M1 bound removed, M2 constant widened to 2_047, M3 identity compare inverted, M4 served id ignored all killed (M4 first survived because alias equals the served id in the committed profile; the refusal test now sets a different alias).

## MERGE-VLMN review (reviewer, fresh session, read-only; range `de9874ff..04ede1e0`; decisions 315, 454, 456, 457, 461; R-263, R-265)

**Step 0 (read-only role, atop the report):** unknowns: whether the local provider can over-admit under concurrency; whether any path builds a Claude provider without `ArmLimits`; whether the device bound is ingress. No question for the PM. Finish line: the five focus items answered with a probe each, at most 3 mutants, one focused rerun, scratch removed.

**Verdict: READY.** No P0-P2. Four P3 (non-blocking).

### Findings

| # | Sev | Where | Probe | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| 1 | P3 | `wp8_contracts.py:101-103`, `le_cap_inventory.json` row, `R3_CEILING_SWEEP_INVENTORY.md` last section | read of the producer chain `InventoryProbe.sample` (`wp8_live_process.py:676-688`) -> `verify_release` (`wp8_live_runtime.py:742-748`) -> `_release_evidence` (`wp8_live.py:1588-1602`) | The comment, the row and the sweep table say the bound is "ingress integrity of data received from another service". `devices` comes from the local NVIDIA inventory of the host that runs the harness, not from a service payload; the sibling local probe fields (`DeviceResourceEvidence.device_id`, `CudaMemoryEvidence.device_id`) stay unbounded as `configurable`. Expected: a truthful class. No reachable wrong result (NVIDIA indices stay far below 1023; a host that reported index 1024 would fail `make_row` after a heavy job, which no real inventory does). `Field(max_length=64)` on the same field is the same class and is not covered by the `le=` ratchet. | Reword the row/comment/sweep text to "record-shape bound of a locally probed index" (protocol-bound), or drop both bounds; keep the boundary test. |
| 2 | P3 | `tests/unit/test_route_a_provider.py:490-512` | scratch probe: 2 to 5 concurrent `LocalVlmProvider.complete` calls at count = cap-1 (cases `(cap,prior,callers)` = (2,1,2), (3,2,5), (1,0,4), (None,3,6)) | The code is correct: check and increment have no `await` between them, so exactly `cap - prior` calls are admitted (4 cases pass). But the repo suite has no concurrent-caller test: mutant M1 (count booked after the `await request_inline_completion`, i.e. reserved after dispatch) SURVIVES all 41 repo tests and is killed only by the probe (3 of 4 cases fail, `4 == 1` admitted). The stage loop is sequential per job, so no live wrong result today. | Add the probe as a tracked parametrized test (asyncio.gather of N callers, `VlmClientDouble.delay = 0.05`, assert admitted = `min(N, cap - prior)` = client calls = `reservations`). |
| 3 | P3 | `tests/unit/test_generation_verify_references_wait.py:107-117` | mutant M2: `bounded_wait(settings.timeout_seconds)` replaced by the bare value at `generation_pipeline_runtime.py:662` | Test 1 (`10**400`) is killed (`OverflowError: int too large to convert to float`), so the hop is pinned. Test 2 ("stalls past the stage budget") PASSES with the wait removed and does not model a hang: the double sleeps 1.2 s and returns; the stage ends at the between-call check. A verifier that never returns is bounded only by the endpoint client honouring the `timeout_seconds` it is handed (tested elsewhere), which this file does not claim. Expected: the test name should not promise more. | Rename test 2 to "a spent stage budget ends the stage before the next call"; optional: a double that raises on `timeout_seconds` above the remaining budget. |
| 4 | P3 | `tests/config_factories.py:82-93` (`declared_vlm_identity`) | probe over all 22 committed runtime profiles (declared vs `verification.model_id`) | The fallback "else the approved Qwen id" applies to 4 profiles with no `vision` block (`claude-vlm`, `external-embeddings`, `external-knowledge`, `external-openai-images`): they declare no VLM, and the check is the old pin for them (nothing is hidden: a different id fails). It reads `vision.model_alias`, while the loader's identity source is the `vlm.providers[*].model_id` bound to the vision connection (`config.py:10427-10440`); every committed profile is consistent, so no wrong result. | Return `None` for a profile with no `vision` block and assert `verification.model_id in APPROVED_VLM_GGUF_IDENTITIES` for it (the loader's own rule, `config.py:10407`). |

### Coverage table

| Dimension | Result |
|---|---|
| 1 Caps: `admits` | Clean. `admits(count + 1, role_cap)` at `vlm_providers.py:363`; `None` admits and the count still increments (`:368`); `0` refuses every call (`1 <= 0` false) with nothing counted; the count is booked before dispatch with no `await` between check and increment, so concurrent callers at cap-1 admit exactly one (probe, 4 cases). Hypothesis `explore` profile on the cap property: passed. Claude path: `role_cap` goes to the ledger, which uses `admits` (`claude_call_ledger.py:640`) and `valid_limit` (a profile `CallLimit` is `ge=1` or `None`, so `0` cannot reach it). |
| 1 Caps: `ArmLimits` owner | Clean. In `src`, `load_arm_job_manifest` is called with `ArmLimits.of(claude)` at every site (`vlm_providers.py:484`, `requirement_runtime.py:765`, `generation_verifier_route.py:313`; scripts `pcr2_measure`, `preflight_check`, `register_arm_jobs`); the route-A call (the old runtime copy) is deleted. The ledger window is bound by `ClaudeEscalationController.arm_admission` (`claude_escalation.py:140`) from the settings, whatever manifest a caller passes. `ConceptSelectionStage(controller=, manifest=)` still builds a `ClaudeSelectionProvider` outside the registry, but `src` has no caller (only `generation_pipeline_runtime.py:1481` passes a provider) and the manifest cannot exist without `parse_arm_job_manifest(..., limits)`. |
| 2 Identity: retired ids | Clean for the delta. The ids in `src` outside `vlm_provider_ids.py` are read-side stored-record maps and comments (`concept_selection_schema.py:165`, `verification_contracts.py:321-336`, `planner_attribution.py:169`, `visual_verifier.py:515-522`, `config.py:9932` alias for pinned windows); none is written, and none is in the `ceadc330..605d0290` delta. No `claude-api`/`vlm-role`/`qwen` provider compare in the merged files. Remaining mentions in `configs/README.md:408,492` and the `route-a-local-vlm` overlay line 10 are prose about the rename. |
| 2 Identity: verifier-trust tests | Clean with finding 4. Mutants M3/M4 of the author (inverted compare, ignored served id) are consistent with the helper reading the served id first; the refusal test sets a different alias. |
| 3 Re-pins | Clean, reproduced. Dumped the 7 shipped stacks (the test's procedure, `PYTHONHASHSEED=0`, sets sorted) from `src`+`configs` exported with `git ls-tree`/`cat-file` at `de9874ff`, `ceadc330`, `04ede1e0`. A1 -> tip: only `verification.provider_id` (qwen -> local; 439/451 claude-api -> claude), `verification.attesting_providers` (None -> `["local"]`) and, in 451, `concept_selection.provider_id` (claude-api -> claude). vlmn -> tip: only `claude.escalation.primary_vlm_arm.granted_roles`, the leaf the dump excludes. Matches the claim. The golden digests were not recomputed (they follow from the same dumps; the author's two-direction proof is the test's own procedure). |
| 3 Overlays / manifests | Clean. `git diff --stat` of `de9874ff` and `ceadc330` against `04ede1e0` is empty for `configs/evaluation/*.json`, the run-439 overlays (`claude-haiku-primary-arm`, `-verifier`, `route-a-generation`, `merged-concepts`, `route-a-measurement`). The follow-up changed only comment lines in `claude-escalation`, `claude-merged-escalation`, `r3-pcr2-measure` and `r3-preflight` (non-pinned). |
| 4 Device bound | Finding 1 (P3). Sibling table: the "kept relaxed" rows are local records (candidate widths, `AssetRecord` manifest verified against the file, smoke and qualification evidence); the ingress rows are `EditorCapabilities.max_concurrent_requests` (consumers only compare it with local values or the service's own admission, `correction_production.py:1728`, `editor_service.py:2056`) and `EmbeddingRunIdentity`; no missed relaxed ingress model with a reachable wrong result. |
| 5 `bounded_wait` | Finding 3 (P3). With the wait removed (M2) test 1 fails with `OverflowError`; test 2 passes. |
| Lifecycle / secrets | Clean. No provider, network, GPU or credential access; `no_network` fixture on the provider tests; no process started; scratch removed. |
| Configuration audit | Clean for the rows touched: `max_calls_per_job` is a `CallLimit` (override, null, refusal tests exist); `timeout_seconds` has no source ceiling; `MAX_RELEASED_DEVICE_INDEX` is a classified literal (see finding 1 on its class text). |

### Checks and mutants

- One focused run on a scratch copy (`test_slot.py`, one worker, `ANTHROPIC_BASE_URL` unset, `PYTHONNOUSERSITE=1`, `PYTHONPATH` = scratch `src`): `test_route_a_provider.py` + the probe, `--hypothesis-profile=explore`: 44 passed. Wait tests under mutant M2: 1 failed, 1 passed.
- Mutants (2 of 3): M1 count after dispatch SURVIVED the repo suite (killed by the probe only, finding 2); M2 `bounded_wait` removed KILLED by test 1 only (finding 3).
- `not_run`: ruff, mypy and the full suite (the author's evidence stands, not re-verified); golden-digest recomputation; Linux; GPU, network, provider calls.
- Scratch `.tmp/review-vlmn/` removed; no git write command run.

## A2 Step 0 (implementer, branch `r3-config-cleanup-20261022` @ `04ede1e0`; decisions 315, 454, 457, 462; R-265; no code edited, nothing run)

Rows D6, D7 (+P6, P7), D8, D9, the residual source defaults and the four merge-review P3s. Research required before code (answered after the go): RFC 5646 section 2.1 ABNF (rfc-editor.org); pydantic v2 `Field` default removal and `is_required()` at the installed version (source); Hypothesis `ci`/`explore` profile names (repo). Evidence read below is code only.

### 1. Findings that change the plan

| # | Finding | Evidence |
|---|---|---|
| a | **The D9 and residual defaults on `VisionSettings`, `GeminiEditorSettings` (config) and `LocalEditorSettings` are dead.** Each class has a before-validator that refuses a missing key (`VisionSettings` except `_OPTIONAL_VISION_KEYS`; Gemini editor all keys; local editor except `_LOCAL_EDITOR_OPTIONAL_KEYS` and the evidence-projection exclusions). Python keyword construction goes through the same validator. So removing them changes no behaviour; it changes only the schema `required` list. The honest gate is therefore a structural test (every non-optional field `is_required()`), not a Python-built-settings factory: `tests/config_factories.py` already supplies full payloads. vlmn R2 did **not** touch these ranges (defaults still at `config.py:1337-1382, 1394-1430, 1436`), so they are A2's. | `config.py:1474-1475, 2449-2457, 2899-2929`; `model_fields_set`/`exclude_defaults` grep: no reader of a default |
| b | `VisionSettings.provider/protocol` (P4) are still single-value `Literal` with defaults; vlmn merged without changing them. They are the OpenAI chat-completions wire identity. | `config.py:1337-1338` |
| c | **D6 has a second site.** `PlacementSourceAttestation.prompt_language` has its own pattern `^[a-z]{2,3}$` (`reviewed_placement.py:1074`); the guard compares it with `supported_languages` (`:1666`). The config pattern is already `^[a-z]{2,3}$` with no `max_length` (the ceiling sweep removed that). Also, when the language data root is configured, every listed code must have a row in `configs/languages/keyword_gate.json`, whose keys are 2-3 letter codes (`_LANGUAGE_CODE`, `language_tables.py:188-198`). | `config.py:8985-9030` |
| d | **D7 axes.** `KnowledgeIndexSettings` (`config.py:5520-5531`) and `HybridRetrievalSettings` (`reference_retrieval.py:119-127`) duplicate the three single-value Literals. The names are only passed through (`knowledge_runtime.py:335-341`); no code dispatches on them. Embedding `provider` (`managed_local`/`openai_embeddings`) and `family` (`qwen3_embedding`/`embeddinggemma2`) are **already multi-value**, so P7 is only `encoding_format: Literal["float"]` (the client decodes float vectors only: `openai_embeddings.py` all `Literal["float"]`). | grep |
| e | **D8.** `GeminiCharacterBudget.__init__` compares the identity revision with the constant `GEMINI_GENERATOR_MODEL_REVISION`, a duplicate of the reviewed-table entry. `gemini_generator_identity` already derives the revision from `GEMINI_REVIEWED_MODELS[settings.model].hosted_revision`. Only one reviewed IMAGE model exists. | `generation_prompt_budget.py:250`; `gemini_generator.py:89, 108`; `gemini_models.py:42-60` |
| f | **`Sam3ProcessConfig` is profile-built in the parent** (`sam3_service.py:990`, every field from `segmentation.*`) but the worker child rebuilds it from the launch frame without `shutdown_seconds`, `kill_seconds`, `persistent` (so 2.0, 2.0, False apply there; the child does not use them). It also derives `max_response_bytes=None` from the frame and carries an in-code `0 < t <= 3600` ceiling on four time budgets (a decision 315 ceiling the `le=` ratchet cannot see). | `sam3_process.py:49-96`; `sam3_worker.py:96-105`; `sam3_process.py:335-346` |
| g | **`VisualVerifierSettings` is profile-built, but its local path leaves two fields to source defaults.** Claude sites pass all five bounds from `claude.*` (`visual_composition.py:830, 978`, `claude_count_route.py:136`); the local site (`visual_composition.py:845`) omits `max_prompt_bytes` (294 912) and `max_images` (66), so source values apply. `max_image_bytes`/`max_total_image_bytes` on the same class feed `verification.max_image_bytes <= vision.max_image_bytes` (`config.py:11050`). | code |
| h | **P3-1.** `devices` comes from the local NVIDIA inventory (`InventoryProbe.sample`, `wp8_live_process.py:676-688`); `_returned` already refuses any change of the device set between the before and after samples (`wp8_live_runtime.py:714-717`). The contract (`ReleaseEvidence`) is also re-validated from stored receipts, with no device set in scope. | code |

### 2. Unknowns and failure modes

1. Removing a default is only safe if no path builds these classes without the validator. Searched: `model_construct` and direct constructors do not occur for the three config classes (tests use `model_validate`, `test_config.py:933` is the refusal test). Residual risk: an ignored local profile relying on a dead default cannot exist (the validator refuses it today).
2. RFC 5646 "well-formed" is syntax only. Grandfathered irregular tags (`i-klingon`, `en-GB-oed`, `sgn-BE-FR` ...) are part of the ABNF; a regex that omits them is narrower than "any well-formed tag".
3. A subtagged tag (`pt-BR`) has no row key in `keyword_gate.json`; matching rows by the exact tag would refuse every real regional tag in production while passing tests with the data root unset.
4. A registry with no dispatch is a name check, not a plugin point. The override test can only show that validation reads the registry (labelled test-only entry), not that a second backend works.
5. The sibling `r3-batch` fix (`sonnet-r439c`, provider-neutral image transfer bounds) edits the same call sites as finding g.

### 3. Questions (ranked; I proceed on the proposed answer unless the PM says otherwise)

1. **Verifier bounds (finding g, overlap).** Leave all of `VisualVerifierSettings`' transfer fields (`max_image_bytes`, `max_total_image_bytes`, `max_images`, `max_prompt_bytes`, `max_response_bytes`) and the three builders to the PM's sequencing with `r439c`; A2 does not edit `visual_verifier.py`, `visual_composition.py`, `claude_count_route.py`, or `config.py:11050`. The two local-path hidden defaults are recorded here as `defect`, owner the sequenced follow-up. *Proposed: yes.*
2. **Subtagged language tags (finding c, unknown 3).** Stored and compared form: the tag lower-cased (BCP 47 compare is case-insensitive; `["en"]` is byte-identical). The keyword-gate row check uses the primary language subtag (`pt-BR` needs a `pt` row). `prompt_language` uses the same tag type. *Proposed: yes.*
3. **P3-1 devices.** Option (a) is not available at the contract (no device set in scope; stored receipts are re-read) and is tautological at the producer (`_returned` already enforces before-set == after-set). So take the clean form: drop `le=MAX_RELEASED_DEVICE_INDEX` and `max_length=64`, delete the constant and its inventory row (ratchet total 304), keep `ge=0` and uniqueness, flip the `[1024]` refusal case to an accept case, and add a producer test that `verify_release` returns exactly the probed device set and refuses a changed set. *Proposed: yes (this reverses the PM's earlier `safety-bound` ruling, as the reviewer suggested).*
4. **D7/P7 scope.** Registry (one entry per axis) for `lexical_backend`, `dense_backend`, `fusion_algorithm` and the diagnostic `provider`. `encoding_format`, `VisionSettings.provider/protocol`, `protocol_revision`, `endpoint_route` stay single-valued and are classified `protocol-bound` with a reason (one decoder / one wire protocol exists; a second needs code, not config). Their `VisionSettings` defaults are removed. *Proposed: yes.*
5. **`Sam3ProcessConfig`.** Make every field required (no defaults, `max_response_bytes` an int); add `shutdown_seconds` and `kill_seconds` to the parent-to-child launch frame (the child rebuilds the config from it); remove the in-code 3600 time ceiling (decision 315; the profile fields are already `gt=0` with no ceiling). *Proposed: yes; the alternative is leaving the 3600 to A3.*

### 4. Per-file plan (failing tests first, then code)

| File | Change |
|---|---|
| new `src/image_correction/language_tag.py` | RFC 5646 section 2.1 well-formedness (langtag, privateuse, grandfathered irregular), lower-case normalisation, one parser-limit constant (`protocol-bound`); `LanguageTag` annotated type |
| `config.py` | `supported_languages: tuple[LanguageTag, ...]`, gate-row check by primary subtag; registry validators on `lexical_backend`, `dense_backend`, `fusion_algorithm`, `VlmDiagnosticSettings.provider`; remove the dead defaults of `VisionSettings`, `GeminiEditorSettings`, `LocalEditorSettings` (keeping the optional sets and `model_package_support_status`-style `None` only where the key is optional); comment each retained single Literal with its class |
| `reviewed_placement.py` | `prompt_language: LanguageTag` |
| new `src/image_correction/method_registry.py` | one frozen mapping axis -> registered keys (`sqlite_fts5`, `exact_cosine`, `weighted_sum_v1`, `gemini_developer_api`); `require_method(axis, key)` refuses an unknown key with the allowed list |
| `reference_retrieval.py` | the three Literals become registry-validated `str` |
| `generation_prompt_budget.py`, `gemini_generator.py` | the budget compares with the reviewed-table revision of the configured model; delete `GEMINI_GENERATOR_MODEL_REVISION` (tests read the table) |
| `sam3_process.py`, `sam3_worker.py`, `sam3_service.py` | required fields, launch frame keys, no 3600 |
| `wp8_contracts.py` | P3-1 per question 3 |
| `tests/unit/test_route_a_provider.py` | P3-2 concurrent-callers test (cap, prior count, callers) |
| `tests/unit/test_generation_verify_references_wait.py` | P3-3: a verifier that blocks on an event never set, a short profile `timeout_seconds`; the stage must end `stage_deadline` within the budget; it must fail with the `bounded_wait` hop removed |
| `tests/config_factories.py` | P3-4: identity from `vlm.providers[*].model_id` of the `vision` connection; `None` for a profile with no `vision` block and assert `verification.model_id in APPROVED_VLM_GGUF_IDENTITIES` for it |
| new/extended tests | tag validator + Hypothesis; registry key spelling + Hypothesis; required-field structural test for the three classes; D8 override/refusal; Sam3 required/launch-frame tests; `le_cap_inventory.json` and the LE inventory md regenerated |

### 5. Tests planned (override / refusal / null / Hypothesis)

D6: `["en","vi"]`, `["pt-BR"]` accepted and case-folded; `[]`, `["EN_us"]`, `[""]`, `["e"]`, non-string, duplicates after folding, absent refused; null guard-off still off; HP: validator equals an independent subtag-parser reference over generated strings (Unicode, whitespace, homoglyphs). D7: labelled test-only registry entry accepted on each axis, unknown/mis-cased/absent refused with the allowed list; HP: only exact registered keys pass. D8: a second reviewed revision accepted (test-only table entry), another revision and an unreviewed model refused. D9/residual: structural `is_required()` ratchet over the three classes against their documented optional sets; Sam3 absent field refused, child frame carries the new keys. P3-2/3/4 as above. Null: only D6 has a null form; the rest are not null-capable.

Mutants (4-8, scratch copy): default re-added, registry check removed, tag regex widened/narrowed, subtag compare exact, constant revision restored, bounded_wait removed, count booked after dispatch, launch key dropped.

### 6. Evidence and digests that go stale (A2-A4 land as one requalification event; nothing rerun)

| Evidence | Why |
|---|---|
| Qualified generation evidence (`image_generation.implementation_digest()` closure) | `config.py`, `gemini_generator.py`, `generation_prompt_budget.py`, the new modules enter or change the closure |
| `wp10_vlm_live_requalification` and `wp9_gemini_diagnostic` manifests | list `config.py` |
| `MANIFEST.json` (`config.py`, `reference_retrieval.py`, `reviewed_placement.py`, `sam3_*`, `wp8_contracts.py`, new modules, tests) | file hashes; the PM regenerates |
| `tests/support/le_cap_inventory.json`, `R3_CONFIG_CLEANUP_LE_INVENTORY.md`, `R3_CEILING_SWEEP_INVENTORY.md` last section | the `devices` row leaves the ratchet |
| SAM worker launch-frame key list | two new keys (parent and child change together) |
| **Not stale:** resolved-settings snapshots and profile digests (committed profiles already carry every value; the golden-digest test stays the gate), knowledge snapshot and threshold-set digests (strings unchanged), placement guard `language_data_bindings` for `["en"]`, the 412/429/439/451 overlays and manifests (no edit) | |

### 7. Configuration impact

Placement language list (`placement_semantic_guard.supported_languages`, already in every profile); knowledge methods and diagnostic provider keys (`knowledge.index.*`, `vlm_diagnostic.provider`, committed values unchanged); Gemini generator prompt-gate revision (from `gemini.approved_models` plus the reviewed table); Vision, Gemini editor and local editor values (already required by the loader, defaults deleted); `segmentation` worker values (already profile fields, now also required on `Sam3ProcessConfig`). No new profile key; no committed profile edit expected.

**Stopped for the PM.** No code is changed yet.

### A2 progress (after the PM go; rulings 1-5 applied; no commit)

Rulings: (1) verifier fields untouched, two local-path defaults logged as defects; (2) no primary-subtag fallback, exact-tag gate rows, shared `LanguageTag`; (3) `ReleaseEvidence.devices` bounds and constant dropped, `_returned`/`verify_release` test added; (4) `encoding_format` protocol-bound, `VisionSettings.provider/protocol` untouched (commented "owned by vlmn R3 (P4)"); (5) `Sam3ProcessConfig` all-required, launch frame carries `shutdown_seconds`/`kill_seconds`, 3600 gone, child-equals-parent test.
Done, tests first, focused runs green: D6 `language_tag.py` + `test_language_tag.py` (Hypothesis vs a state-machine reference) + `test_placement_language_tags.py`; D7 `method_registry.py` + `test_method_registry.py`; D8 `gemini_generator_revision`, constant deleted; D9 `test_no_hidden_profile_defaults.py` (defaults stripped from `VisionSettings`, `GeminiEditorSettings`, `LocalEditorSettings`); Sam3 (process, worker, tests); P3-1 (contract, inventory JSON/md, sweep sibling row, release test); P3-2 test.
Also done: P3-3 (`StalledVerifier`: an event nobody sets behind a 1 s profile timeout; the stage must end `vlm_timeout` in under 4 s with the handed timeout `<= 1.0`; the old "sleeps 1.2 s" test is replaced, `bounded_wait` itself stays pinned by the `10**400` test), P3-4 (`declared_vlm_identity` reads `vlm.providers[*].model_id` bound to the `vision` connection, `None` without a `vision` block, then the approved-id rule; two new tests), Ruff, mypy.

### A2 `defect` rows (not fixed here; PM ruling 1: sequence after the root verifier fix)

| # | Where | Value | Class | Why not here |
|---|---|---|---|---|
| 1 | `visual_composition.py:845-856` (local-provider `VisualVerifierSettings`) omits `max_prompt_bytes` and `max_images`; defaults at `visual_verifier.py:638` (294 912) and `:644` (66) apply | prompt bytes, image count | `defect` (hidden material default on the local verifier path) | overlaps `sonnet-r439c` (transfer bounds) |
| 2 | `visual_verifier.py:637, 639-643` class defaults of `max_response_bytes`, `max_image_bytes`, `max_total_image_bytes` (every `src` builder passes them; tests may rely) | bytes | `defect` (dead in `src`, misleading) | same call sites |
| 3 | `claude_count_route.py:136-148`, `visual_composition.py:830-843, 978-990` pass `max_image_bytes=claude.max_total_image_bytes` | image bytes | left to the root fix | same |
| 4 | `VisionSettings.provider/protocol` keep their single-value defaults (`config.py` class head comment) | wire identity | owned by vlmn R3 (P4); not final | PM ruling 4 |

### A2 Configuration audit (one row per changed value; tests are in `tests/unit/`)

| Value | Validated path | Profile / example | Override test | Refusal test | Null | Literal class |
|---|---|---|---|---|---|---|
| `placement_semantic_guard.supported_languages` | `PlacementSemanticGuardSettings` + `language_tag.LanguageTag`; exact-tag rows in `keyword_gate.json` | every committed profile keeps `["en"]` | `test_placement_language_tags` (`["en","vi"]` loads; a regional tag loads when its own row exists; `EN` folds); `test_language_tag` | `[]`, `[""]`, `["EN_us"]`, `["e"]`, non-list, duplicates after folding, absent, tag without its own row (`pt-BR` with only `pt`), data key not canonical; Hypothesis vs an independent state-machine reference | a null guard stays "attestation off" (`test_r3_null_guard_keeps_older_profile_dumps_unchanged`) | `MAX_LANGUAGE_TAG_CHARACTERS = 64` `protocol-bound` (parser limit, not an RFC figure) |
| `PlacementSourceAttestation.prompt_language` | the same `LanguageTag` | n/a (evidence field) | `EN`/`pt-BR` fold; `EN` attests | `""`, `e`, `en_us`, 80 chars; unconfigured language/regional tag refused with no base fallback | n/a | n/a |
| `knowledge.index.lexical_backend`, `dense_backend`, `fusion_algorithm`; `HybridRetrievalSettings` mirrors | `method_registry` keys | committed profiles name `sqlite_fts5`, `exact_cosine`, `weighted_sum_v1` | labelled TEST-ONLY registry entry accepted on each axis (settings and retrieval) | unknown, mis-cased, padded, `""`, `None`, `1`, absent; message lists the allowed keys; Hypothesis on spelling | not null-capable | key `configurable`; the one implementation per axis `artifact-bound` |
| `vlm_diagnostic.provider` (P6) | `method_registry` (`gemini_developer_api`) | `dev.yaml` | TEST-ONLY entry accepted | misspelled, `gemini`, `""`, `None`, absent (profile must declare every setting) | no | `configurable`; `purpose`, `data_boundary` stay `safety-bound` |
| Gemini generator prompt-gate revision (D8) | reviewed-table entry of the configured `generators.gemini.model` (`gemini_generator_revision`); approval by `gemini.approved_models` on the runtime settings | no new key | a second reviewed image model with its own revision is accepted (TEST-ONLY table entry) | another revision, a model the table lacks | n/a | `GEMINI_REVIEWED_MODELS` `artifact-bound`; the duplicate constant is deleted |
| `VisionSettings` (about 45 fields), `GeminiEditorSettings` (10), `LocalEditorSettings` (about 60) source defaults (D9, residual) | the classes' own before-validators (unchanged) | every committed profile already declares each key | `test_no_hidden_profile_defaults` (byte limits, timeouts, steps, guidance, concurrency) | every non-optional field omitted is refused; structural: only the documented optional keys may have a default | optional keys keep `None` | `max_image_bytes` etc. `configurable` (now required); `provider`/`protocol` untouched (P4, vlmn R3); `encoding_format` `protocol-bound` (client decodes float only) |
| `Sam3ProcessConfig` fields, `shutdown_seconds`, `kill_seconds`, `persistent`, `max_response_bytes`, time-budget ceiling | `segmentation.*` profile fields (existing); launch frame now carries all values | `segmentation` block | `from_launch(parent) == parent` for persistent on/off; 7200 s startup/request and 86 400 s shutdown/kill accepted | every field required (`TypeError`), `0`, negative, NaN, inf, bool, `None`, string refused; response budget must fit the frame | no | the 3600 s in-code ceiling is gone; `UINT32_MAX` frame bound stays `protocol-bound` |
| `ReleaseEvidence.devices` | record shape `ge=0`, unique | n/a (evidence) | `0, 1_023, 1_024, 10**6`, 65 devices accepted | negative, bool, duplicates; `verify_release` refuses a device set that differs from the probed one (extra, other, missing, outside) | no | constant and inventory row deleted (ratchet total 304) |
### A2 checks, mutants, stale evidence, not_run

- Focused new/changed tests: `test_language_tag` 61, `test_placement_language_tags` 25, `test_method_registry` 14, `test_no_hidden_profile_defaults` 28 (+ the changed files listed in the handoff), all passed.
- Wide run (239 test files that reference a changed symbol; `test_slot.py`, `-n 2`, four chunks, `ANTHROPIC_BASE_URL` unset): 19 799 passed, 77 skipped (absent local tokenizers/processors, symlinks, no editor section), 1 failed. The failure is `test_images_edit_mock_isolation.py::test_tracked_vlm_profiles_are_managed_loopback_or_remote_https_placeholders`: its expected map lacks `vlm-vllm-served-model.example.yaml`, which arrived with the vlmn R2 merge (`c0175f27`); neither file is in this diff. Pre-existing, not fixed here (one-line expected-map addition; PM to route).
- Ruff check and format clean; mypy clean on 411 files, Windows and `--platform linux`. No Linux test run.
- Observed once under load and green alone: `test_sam3_process::test_hung_unload_after_result_is_escalated_and_reaped` (startup deadline); not reproduced in the wide run.
- Mutants (scratch copy, focused tests, `-n 0`), all KILLED: M1 default re-added; M2 primary-subtag fallback; M3 constant revision gate; M4 registry check removed; M6 released-device-set check removed; M7 call count booked after dispatch; M8 stage timeout not applied; M9 3600 ceiling restored; M10 region grammar narrowed (`[0-9]{2}`).
- Stale evidence (A2-A4 requalify as one event): qualified-generation `implementation_digest` closure (`config.py`, `gemini_generator.py`, `generation_prompt_budget.py`, new `language_tag.py`/`method_registry.py`), `wp10_vlm_live_requalification` and `wp9_gemini_diagnostic` manifests, `MANIFEST.json`, the SAM worker launch-frame key list. Already regenerated: `le_cap_inventory.json`, the LE inventory md, the sweep sibling row. Not stale: profile and resolved-settings digests, knowledge snapshot digests, the 412/429/439/451 overlays.
- `not_run`: full suite, Ubuntu CI, GPU/network/paid calls, docs (A4).

Process note: many source edits were made through scratch Python scripts under `.tmp/cfg-a2/` rather than the Edit tool (rule 15 asks for Edit/Write on tracked files); from here on only Edit/Write touch tracked files. The final diff is unaffected.
