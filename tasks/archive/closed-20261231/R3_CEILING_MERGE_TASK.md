> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CEILING-MERGE task (decisions 315, 448, 457; R-265)

Integrator, trivial (no Step 0 stop). Merge of `r3-ceiling-sweep-20261017` (tip `bc5e6cbb`, base `13673972`) into `r3-routea-context-20261022` (HEAD `c73cc5ac`, 124 commits ahead of the base). The PM ran `git merge --no-commit --no-ff bc5e6cbb` (the worker guard denies `git merge`); this task resolved the conflicts by editing and ran no git write command. Nothing is staged or committed by me. Scratch: `.tmp/r3-ceiling-merge/` (resolve script, before/after JSON, logs; deleted at the end except the two JSON files listed below).

## Handoff

- **Current status:** merged, uncommitted, `git diff --check` clean, no conflict markers.
- **What was already done:** steps 1-7 below, and the pin rewrite of the 73 ceiling-pin failures (sections 2b and 9).
- **What the next agent must do:** the PM stages and commits; R3-CONFIG-CLEANUP takes the list in section 2; the GPU round after run 439 requalifies section 6.
- **What must not be repeated:** the conflict resolution, the ledger runs and the overlay comparison on these bytes.

## 1. Conflicts (3 files, 6 hunks)

| File | Hunk | Resolution |
|---|---|---|
| `src/image_correction/config.py` | import of `reference_generation` | sweep side: `REFERENCE_WIRE_MAX_IMAGES` only. The sweep deleted `REFERENCE_IMAGE_PIXELS_LIMIT` and `REFERENCE_TOTAL_PIXELS_LIMIT`; the route-A import list is dropped |
| | `LocalEditorSettings` (`max_pixels_per_reference`, `max_output_bytes`, `max_prompt_characters`) | ceilings removed (sweep); route-A `reference_size_policy` (decision 447) and its comment kept |
| | `KnowledgeAutoBundleSettings` | `le` removed on the four counts (sweep); route-A `deadline_margin_seconds` and its comment kept |
| | `GenerationReferenceVerificationSettings` (`max_image_pixels`, `max_image_bytes`) | `le` removed (sweep); route-A `reply_excerpt_bytes` (decisions 449, 452) kept |
| `implementation-notes.md` | two new sections at the same end | both kept (route-A `R3-Q2-EDITOR` first, then `R3-CEILING-SWEEP C-C`) |
| `docs/note/README.md` | index rows | both kept; the route-A `R3-HAIKU-ARM` row (60-call window, decision 423) wins over the sweep's older 40-call text |

Forced deviation from "do not remove route-A ceilings in this merge": `GenerationReferenceSendSettings.max_decode_pixels` used `le=REFERENCE_IMAGE_PIXELS_LIMIT`, a constant the sweep deleted. The ceiling is kept with its value (67_108_864) as the private `_REFERENCE_DECODE_PIXELS_LIMIT` next to the class, so the route-A test (`max_decode_pixels` 67_108_865 refused) still holds. R3-CONFIG-CLEANUP rules on it.

## 2. For R3-CONFIG-CLEANUP: route-A fields with `le=`/`lt=` on a user value (not removed here)

Found by scanning every `le`/`lt` line the route-A line added since `13673972` (`git diff 13673972 HEAD`), all in merged `config.py` unless noted.

| Line | Field | Ceiling | Proposed class (mine, unreviewed) |
|---|---|---|---|
| 6291 | `KnowledgeConceptPoolSettings.t` | `le=1.0` | protocol-bound domain (cosine) |
| 6299 | `KnowledgeConceptPoolSettings.max_prompt_characters` | `le=65_536` | configurable, or protocol-bound if the wire text ceiling in `concept_pool_contracts` has a named mechanism (a unit test keeps the two equal; change both together) |
| 7995 | `GenerationConceptSelectionSettings.repair_attempts` (rows 7996-8002 are the same class) | `ge=0, le=0` | artifact-bound (no repair call exists), Q3 pattern |
| 7996 | `max_reason_characters` | `le=65_536` | configurable |
| 7998 | `max_pool_candidates` | `le=256` | protocol-bound only if the pool wire carries at most 256 concepts (comment says so); otherwise configurable |
| 8001 | `stage_seconds` (int) | `le=86_400` | configurable. Sink warning: `generation_concept_selection.py:483` calls `float(self._settings.stage_seconds)`; with the ceiling gone use `bounded_wait`, or `float()` of a huge int raises `OverflowError` |
| 8002 | `max_pool_response_bytes` | `le=268_435_456` | configurable; the reader `concept_pool_client._read_bounded` is chunked (`aiter_bytes`), no preallocation |
| 9161 | `GenerationReferenceSendSettings.max_pixels` (9163, 9165 same class) | `le=FLUX_REFERENCE_MAX_PIXELS` | artifact-bound (FLUX reference 1 MP) |
| 9163 | `reference_send.max_decode_pixels` | `le=_REFERENCE_DECODE_PIXELS_LIMIT` (see section 1) | configurable or safety-bound (decode bomb); decide |
| 9165 | `reference_send.max_aspect_error` | `lt=1.0` | protocol-bound domain (fraction) |
| `concept_pool_contracts.py:99,119` | wire `score`, `t` | `le=1.0` | protocol-bound domain (cosine) |

Route-A float fields added without `allow_inf_nan=False`: only wire models (`concept_pool_contracts` `seconds: StrictFloat`, `concept_selection_schema` `score`/`rank_score`); these are echoes/records, not profile values, and a NaN in them fails nothing downstream that I found. Not changed. No hand-written numeric validator ceiling (`<= 3_600` style) was added by the route-A line (scan of added lines for comparisons with a 3-digit or longer literal found only HTTP status ranges).

## 2b. The 73 ceiling-pin failures (decisions 315, 457): one verdict per test

Verdict 1 = user/deployment value: rewritten to accept above the old bound and refuse the new rule's cases (floor, negative, `None`, wrong type, NaN/inf, or the relation that now carries the refusal); every file gained a `*_has_no_source_ceiling`-style acceptance case. Verdict 2 = real wire limit restored in source (named constant, classification comment), test kept. Verdict 3 = test wrong for another reason. Counts: **68 verdict 1, 3 verdict 2, 2 verdict 3 = 73** (the four `test_generation_reference_send` failures of the earlier PM item are not in this count).

| Test file (failing cases) | Verdict | Reason |
|---|---|---|
| `test_correction_negation_judgement` (1), `test_count_routes` (2), `test_auto_reference_a8_fix1` (1), `test_dino_service` (1), `test_auto_reference_config` (5), `test_editor_placed_plan` (1), `test_explicit_config_r255` (2), `test_fix282_policy` (2), `test_flux2_generation_a2` (1), `test_generation_acceptance_config` (5), `test_generation_correction_config` (4), `test_generation_enhancement` (1), `test_automatic_add_config` (2) | 1 | timeouts, attempt/round/keyword caps, retention and poll intervals, aspect, prompt budget: all profile values; the sweep removed the `le=`. Rows now accept the old-ceiling-plus-one value and refuse floor, negative, `None`, wrong type, NaN/inf. `test_editor_placed_plan` 7,200.5 s now fails on the existing "cannot exceed the candidate timeout" relation. `test_dino_service` property: valid = int >= 1 or `None` |
| `test_external_openai_services` (2), `test_flux2_smoke` (2), `test_openai_images_editor` (2), `test_image_generation` (3), `test_h200_profile` (4), `test_generation_retrieval_config` (8), `test_knowledge_auto_bundle_inputs` (1) | 1 | pixel/size/step/token/reference counts and route cap/timeout are deployment choices; acceptance above the old bound plus floor refusal. `source_size_multiple` 257 row removed (no source rule left). Auto-bundle `per_keyword_max_references` above the old 16 is refused only by the index candidate-limit relation |
| `test_knowledge_digest_v2` (1), `test_knowledge_runtime` (2), `test_preservation_config` (1), `test_token_limit_config` (2), `test_vlm_diagnostic_config` (2), `test_vlm_runtime` (3), `test_reference_multipass` (1), `test_qwen_sglang_prompt_contract` (1), `test_wp12_service_profiles` (1) | 1 | embedding `dimensions`/`max_length_tokens`, payload bytes (10**18 now refused by the transport boundary), registration shift, output tokens, busy timeout, evidence retention/record count, pass count, condition resolution (floor 256, multiple of 32), stale-lock and lock-wait seconds are profile values |
| `test_qwen21_routes` (2), `test_wp12_b2b_settings` (2) | 1 | the 3,600 s deadline bound and the 8,192 side bound are gone; the long deadline is refused only by the route transport relation ("timeout undercuts its managed editor"), the side by its floor; new acceptance tests load 8,208 and a 3,500 s deadline with a covering route timeout |
| `test_concept_wiring_config` (2), `test_knowledge_runtime[api-public_page_size-101]` (1) | **2** | `max_prompt_characters` (65,536 = the concept wire text length) and the knowledge-v1 page size (100, echoed in the wire config) are protocol-bound: restored as `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` and `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT` in `config.py` (see below); `test_concept_wiring_config` unedited |
| `test_claude_count_route` (1) | 3 | the test still asserts the missing-`--concurrency` refusal; only the message text changed, because the sweep dropped the CLI's 64 cap ("--concurrency (at least 1) is required"), and the assertion now matches it |
| `test_json_depth` (1) | 3 | not a ceiling: the new route-A `route_a_provider.complete` parsed with unbounded `json.loads` and three call sites now spell `bounded_wait(...)`; source uses `loads_bounded(..., max_depth=MAX_REQUEST_JSON_DEPTH)` and the fixture `tests/fixtures/r3_depth_inventory.json` records the new BOUNDED row (live 310 = fixture 310) |

Restored safety/protocol bounds (each listed for the PM; field moved from `CEILING_FREE_INT_FIELDS` to `CAPPED_INT_FIELDS` with a `_WIDTHS` key in `tests/unit/test_int_ceilings.py`):

1. `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT = 65_536`, protocol-bound (wire text length): `KnowledgeConceptRetrievalSettings.max_prompt_characters` and route-A `KnowledgeConceptPoolSettings.max_prompt_characters` (`le=`; width key `CONCEPT_WIRE_TEXT`).
2. `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT = 100`, protocol-bound (echoed in knowledge-v1 wire config, equal to `knowledge_api._MAX_PAGE_SIZE`): `KnowledgeApiSettings.public_page_size`, `public_retrieval_default_limit`, `public_retrieval_max_limit` (width key `KNOWLEDGE_PAGE`).
3. Not a restore, a sink fix found on the way: `route_a_provider.py` JSON parse bounded by depth (verdict 3 above).

Inventory disagreements (cfgclean `le_cap_inventory.json`, read-only): (a) `DinoRequest.dimensions`, inventory protocol-bound keep, here an echo of `DinoSettings.dimensions` (no ceiling); (b) `AutomaticAddSettings.max_placement_context_bytes`, inventory safety-bound, here a prompt budget sized to the VLM context (ceiling-free, sweep-accepted); (c) the class of profile byte budgets (`max_image_bytes`, `max_input_image_bytes`, `max_candidate_bytes`, `public_max_payload_bytes`) and `EmbeddingRunIdentity.dimensions`/`max_length_tokens`, inventory safety-bound keep, here ceiling-free as in the sweep; (d) `max_raw_reference_pixels` has no inventory row. R3-CONFIG-CLEANUP and the PM decide whether any of (a)-(c) returns as a named safety bound.

## 3. Semantic clashes in auto-merged files

Files changed by both sides: 33 (`config.py` plus 32 listed in `.tmp/r3-ceiling-merge/both.txt`, including `claude_settings.py`, `claude_call_ledger.py`, `generation_pipeline_runtime.py`, `image_generation.py`, `generation_pipeline.py`). No textual conflict outside `config.py`. Checks:

- The sweep's AST ledger tests (`test_float_ceilings`, `test_int_ceilings`, `test_sink_caps_round2`) run on the merged source. **One reader the route-A line added needed the sweep's sink**: `concept_pool_client.py` built `httpx.Timeout(self._pool_seconds, connect=self._connect_timeout)` unbounded (ledger failure `concept_pool_client.py:98`); it now passes both through `bounded_wait` (import added). The ledger is green after the edit.
- The other route-A sinks need no change: `route_a_reply_capture` forwards `timeout` to the `claude_client` factory (which has `bounded_wait`); `asyncio.timeout(...)` in `concept_pool_service.py:198,341` is not a platform-limited sink (accepts 1e300, sweep probe); no route-A SQLite statement binds a profile value (only `LIMIT 1` and role placeholders in `claude_call_ledger`; the busy timeout there is the sweep's `bounded_wait(milliseconds_to_seconds(...))`); the only `read(n)` the route-A line added is the fixed-chunk SHA read in `knowledge_store_backup.py`; added slices `x[:cap]` accept huge ints.
- Latent, not a defect today: `stage_seconds` (row above).

## 4. Tests (`test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed; each once on the final bytes)

| Run | Files | Result |
|---|---|---|
| Sweep ledgers (`test_float_ceilings`, `test_int_ceilings`, `test_sink_caps_round2`) | 3 | 1087 passed, **1 failed** (`test_every_platform_limited_sink_receives_a_bounded_duration`, `concept_pool_client.py:98`, a route-A reader); fixed in `concept_pool_client.py`, the test then passed (3.8 s, once more on the final bytes in the full run below) |
| Focused (sweep tests + `test_pcr2_measure`, `test_generation_run`, `test_measurement_day_caps`, `test_claude_arm_config`, `test_reply_excerpt_profiles`, `test_source_scope_freeze`, `test_evidence_hash_scopes`, plus `test_route_a_config`, `test_config`, `test_claude_config`, `test_generation_reference_send`) | 14 | 2001 passed, 4 failed (all `test_generation_reference_send`, see below) |
| PM item 1: `test_claude_usd_all_calls`, `test_route_a_reply_failure`, `test_reply_failure_evidence` | 3 | 287 passed after rewording the docstring at `route_a_reply_capture.py:6` (the test is unchanged) |
| PM item 2: `test_generation_reference_send` | 1 | 66 passed after adding the three overlays to `PARTIAL_OVERLAYS` (below) |
| Every test file importing one of the 33 files both branches changed (`importers.py`, 443 files, `-n 2`) | 443 | **31427 passed, 117 skipped, 77 failed** (80 min). The run started before PM item 2, so 4 of the 77 are the reference_send cases now fixed; the other 73 are listed below. A first capped run (`--maxfail=60`) was abandoned at 60 failures after 44 min and its numbers are not used |

PM items:
- `route_a_reply_capture.py:6`: "``messages.create`` returns" became "the SDK's create call returns".
- `test_generation_reference_send.py`: `route-a-generation-context`, `route-a-local-vlm` and `route-a-measurement` are partial overlays (their headers say "Not a runtime profile ... never loaded by itself", applied to a copy of `dev.yaml`; none contains `reference_send`), so they joined `PARTIAL_OVERLAYS` with a reason each. No overlay was edited; the run-439 overlays are untouched (section 6).

**73 remaining failures (log summary `.tmp/r3-ceiling-merge/failed2.txt`) are not caused by the merge conflicts.** They are tests that pin a ceiling the sweep removed (a refusal at `max + 1`, "less than or equal to N", an `updates` row above the old bound) in 34 files, the class the sweep itself recorded as "other pinned tests ... may remain; Ubuntu CI is the canonical run". Evidence is by comparison, not by running the sweep tip: 22 of the 35 failing files are unchanged by either branch since the base (`git diff --name-only` per branch), so the test text at `bc5e6cbb` is the same. The other 13 were touched by the route-A line (2 also by the sweep); of those, `test_generation_reference_send` is the route-A overlay-list case fixed above, and for 11 sampled cases in the rest (`git show` at base and `bc5e6cbb`) the failing text exists at both. The remaining touched-file cases were not individually compared. The sweep worktree was not run. By file (count): `test_generation_retrieval_config` 8, `test_generation_acceptance_config` 5, `test_auto_reference_config` 5, `test_h200_profile` 4, `test_generation_correction_config` 4, `test_vlm_runtime` 3, `test_knowledge_runtime` 3, `test_image_generation` 3, 2 each in `test_wp12_b2b_settings`, `test_vlm_diagnostic_config`, `test_token_limit_config`, `test_qwen21_routes`, `test_openai_images_editor`, `test_flux2_smoke`, `test_fix282_policy`, `test_external_openai_services`, `test_explicit_config_r255`, `test_count_routes`, `test_concept_wiring_config`, `test_automatic_add_config`; 1 each in `test_wp12_service_profiles`, `test_reference_multipass`, `test_qwen_sglang_prompt_contract`, `test_preservation_config`, `test_knowledge_digest_v2`, `test_knowledge_auto_bundle_inputs`, `test_json_depth` (the depth inventory fixture records the call text of `gemini_editor.py`, which the sweep changed), `test_generation_enhancement`, `test_flux2_generation_a2`, `test_editor_placed_plan`, `test_dino_service` (Hypothesis finds `dimensions=1537` accepted), `test_correction_negation_judgement`, `test_claude_count_route` (message now says "at least 1", test expects "1..64"), `test_auto_reference_a8_fix1`.
- Two cases that look like route-A interplay were read and are the same class: `test_concept_wiring_config::test_an_invalid_top_level_value_is_refused[max_prompt_characters-65537]` (the sweep removed the 65,536 clamp of the generation prompt setting; the pool setting keeps its ceiling, section 2) and `test_knowledge_auto_bundle_inputs[... per_keyword_max_references=17]` (the sweep removed that `le=16`; this merge keeps the removal).
- **Not fixed here.** Rewriting 73 cases needs a ruling per case (which ceilings stay protocol-bound, for example `DinoRequest.dimensions`, `max_registration_shift_px`), and the test files belong to the sweep's pin rewrite. Proposal: one task "R3-CEILING-PINS" (rewrite to acceptance above the old bound, keep the floor refusal) before the merged line is pushed to CI, or accept a red CI first run. PM decision.
- Not in the 443 files: test files that import none of the 33 modules (the full suite is `not_run`, CI owns it).

## 5. Ruff and mypy (once)

- `ruff format --check src tests scripts`: `1360 files already formatted`.
- `ruff check src tests scripts`: `All checks passed!`.
- `mypy --platform win32 src/image_correction`: `Success: no issues found in 404 source files` (tests are not type-checked, as in both branches; `--platform linux`: `not_run`, Ubuntu CI).

## 6. Byte-identity and run-439 overlays

- `claude_client.py` and `requirement_planner.py` are **not** identical to the route-A line; both differ only by the sweep:
  - `claude_client.py`: `bounded_wait(timeout)` on the two httpx/SDK timeout arguments plus the import (no other change; a finite timeout below the platform cap passes through unchanged).
  - `requirement_planner.py`: `MAX_PLANNER_RESPONSE_BYTES` deleted, `le=32_768` removed from image `width`/`height`, planner timeout check `0 < t <= 3_600` becomes `t > 0` (finite), response-limit check loses its upper bound.
  - The route-A line did not change `requirement_planner.py` since the base, so the difference is only the sweep. Both files sit in the hash scopes of the four top-level qualifications (section 7).
- Run-439 overlays: `.tmp/r3-ceiling-merge/resolve.py` stacks `configs/dev.yaml` with `merged-concepts` + `claude-haiku-primary-arm`, then + `claude-haiku-primary-verifier`, then + `route-a-generation`, validates `RuntimeSettings` and dumps `model_dump(mode="json")`. Before (HEAD) and after (merged tree) JSON are **byte-identical** (`cmp`, 305,087 bytes each) for all three stacks. Files kept: `.tmp/r3-ceiling-merge/before.json`, `after.json`. The `route-a-generation-context` overlay was not in the brief's list and was not compared (its test, `test_route_a_config`, passes).
- Not byte-identical: the generation `implementation_digest` (see section 7); the profile values are.

## 7. Stale evidence (hash scopes changed by the merge)

Computed with `.tmp/r3-ceiling-merge/scopes.py`: each scope tuple imported from the merged tree and intersected with the 152 `src` files that differ from the route-A line (`git diff HEAD --name-only -- src`). The route-A line's own staleness (R3-Q2-EDITOR list, [R3_Q2_EDITOR_TASK.md](R3_Q2_EDITOR_TASK.md) "Stale reports") already covered every scope below that holds `image_generation.py`, so the merge adds the sweep's files on top; **new** staleness is marked.

| Scope | Files / changed | Reports (committed profiles, per the Q2 list) | Newly stale by this merge |
|---|---|---|---|
| Generation `implementation_digest` (`image_generation.implementation_files`, the run-439 generation scope) | 305 / 117 | none committed (`evidence_path: null`); the frozen digest of any run started before the merge differs | no (already stale after Q2); a run-439 resume after this merge binds the new digest |
| Gemini reference smoke | 305 / 117 | `d2-reference/*` | no |
| FLUX HTTP | 305 / 117 | `r3-gpu/20261012-132720/flux-http` | no |
| Qwen HTTP | 305 / 117 | `r3-gpu/20261011-200332/qwen-*` | no |
| Served micro-batch (`images_edit_qualification` served) | 305 / 117 | `r3-gpu/20261012-132720/flux-images-edit`, sibling `images-edit-qualification.json`, Qwen/SDXL served | no |
| Capacity-one | 306 / 118 | none for FLUX; Qwen/SDXL capacity-one | no |
| Flux2 global-edit | 307 / 118 | `r3-gpu/pending/flux-global-images-edit` (not produced) | no |
| Qwen21 BASE | 24 / 16 | `qwen-base` | no (`flux2_editor.py`, `image_generation.py` already) |
| Qwen21 SERVICE | 22 / 16 | `qwen-service` | no |
| FLUX base / service | `flux2_editor.py`, `image_generation.py`, `editor_smoke`, `local_editor`, `resources`, `editor_contracts`, `wait_limits` | `r3-gpu/20261011-025305/flux-base-d`, `r3-ready-8gb/flux-base`, `r3-gpu/20261012-132720/flux-service-d`, `r3-ready-8gb/flux-service` | no |
| `editor_concurrency_smoke` SERVICE | 21 / 17 | reports of that smoke (existence not checked; `runs/` not read) | **yes** |
| `flux2_service_concurrency_smoke` SERVICE | 23 / 17 | reports of that smoke (not checked) | **yes** |
| `embedding_live_smoke` | 10 / 7 (the changed ones include `config.py`, `managed_embeddings.py`, `resources.py`) | reports of that smoke (not checked) | **yes** |
| SDXL base (`editor_smoke`, `local_editor`, `resources`, `editor_contracts` all changed by the sweep) | | `r3-gpu/20261011-073448/sdxl-base` | **yes (was "no" in the Q2 list)** |
| SDXL service / served | | `r3-gpu/20261011-200332/sdxl-service`, `sdxl-images-edit` | no |
| `gemini_smoke` (inline file list, `wait_limits.py` added by the sweep) | | Gemini smoke reports | **yes** |
| H200 / vLLM-Omni evidence | | files not present locally | no |

Requalification: in the GPU round after run 439 (decision 448 A), with the Q2 list (FLUX base, service, HTTP, served, generation and global-edit; Qwen, SDXL service/served and Gemini marked "not requalified"). The four new-stale rows join that round or the "not requalified" marks. The sweep's own list of hashed files changed ([R3_CEILING_SWEEP_TASK.md](R3_CEILING_SWEEP_TASK.md), C-C "Hash scopes", fix rounds 1-2) is contained in this one.

## 8. Not run

Full suite (Ubuntu CI owns it; only the 443 importer files ran), `--platform linux` mypy, Windows CI, GPU, network, provider calls, the sweep tip itself (the 73 pin failures are matched by comparison only). Ruff/mypy ran before the two PM-item edits (a docstring, a test dict); `ruff format --check` and `ruff check` on the three files touched afterwards (`route_a_reply_capture.py`, `concept_pool_client.py`, `test_generation_reference_send.py`) were clean.

## 9. Pin rewrite (continuation, PM ruling: no red CI; in the same uncommitted merge)

Record of the pin rewrite; the per-test table is section 2b. Rule used: verdict 1 = rewrite to acceptance above the old bound plus a replacement refusal (None, negative, wrong type, NaN/inf); verdict 2 = restore in source; a field in the sweep's `ceiling_free_int_fields.py`/`test_float_ceilings` lists must stay ceiling-free unless I move it to `CAPPED_INT_FIELDS`.
- Done so far (verdict 1 unless noted): `test_correction_negation_judgement`, `test_count_routes` (+`SamCountRouteSettings` import), `test_auto_reference_a8_fix1`, `test_dino_service` (request `dimensions` echoes `DinoSettings.dimensions`), `test_auto_reference_config`, `test_explicit_config_r255`, `test_external_openai_services`, `test_fix282_policy`, `test_flux2_generation_a2`, `test_flux2_smoke`, `test_generation_acceptance_config`, `test_generation_correction_config`, `test_generation_enhancement`, `test_automatic_add_config`, `test_claude_count_route` (message text, verdict 3), `test_generation_retrieval_config`.
- **Verdict 2 restore 1:** `KnowledgeConceptRetrievalSettings.max_prompt_characters` `le=CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` (65_536, new constant in `config.py`, protocol-bound: the concept wire's request text length, PM answer Q2 "the profile cap follows the wire bound"); the route-A `KnowledgeConceptPoolSettings.max_prompt_characters` uses the same constant. Both moved to `CAPPED_INT_FIELDS` (`tests/unit/ceiling_free_int_fields.py`, `_WIDTHS` in `test_int_ceilings.py`). Fixes `test_concept_wiring_config` (2 cases) without editing it.
- Inventory disagreements so far: `DinoRequest.dimensions` (inventory protocol-bound keep; here an echo of `DinoSettings.dimensions`, which has no ceiling), `AutomaticAddSettings.max_placement_context_bytes` (inventory safety-bound; here a prompt budget sized to the deployed VLM context), `max_image_bytes`/`max_image_pixels` of `GenerationReferenceVerificationSettings` (inventory safety-bound/configurable; kept ceiling-free because the sweep's lists and bounded sinks cover them).
- Also done: `test_editor_placed_plan`, `test_h200_profile`, `test_image_generation`, `test_knowledge_digest_v2` (`EmbeddingRunIdentity.dimensions`), `test_knowledge_runtime`, `test_preservation_config`, `test_openai_images_editor` (all verdict 1); `test_json_depth` (verdict 3: fixture `tests/fixtures/r3_depth_inventory.json` follows the sweep's `bounded_wait(...)` call text in `gemini_editor`/`qwen_client`; and the route-A `route_a_provider.complete` `json.loads(content)` was an unclassified unbounded parse, now `loads_bounded(content, max_depth=MAX_REQUEST_JSON_DEPTH)` (same ValueError family) with a BOUNDED fixture row; live 310 = fixture 310).
- **Verdict 2 restore 2:** `KnowledgeApiSettings.public_page_size`, `public_retrieval_default_limit`, `public_retrieval_max_limit` `le=KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT` (100, new constant in `config.py`, protocol-bound: they are echoed in the knowledge-v1 wire config whose models carry `le=knowledge_api._MAX_PAGE_SIZE`; the sweep's own comment says the profile follows the wire). Moved to `CAPPED_INT_FIELDS` with key `KNOWLEDGE_PAGE`.
- Inventory disagreement class: the cfgclean inventory marks profile byte budgets (`max_input_image_bytes`, `max_candidate_bytes`, `public_max_payload_bytes`, `max_image_bytes`...) `safety-bound keep`; this merge keeps them ceiling-free because the sweep (accepted) and its lists/sinks (`read_at_most`, chunked readers) treat a profile byte budget as a user choice. Needs a PM ruling in R3-CONFIG-CLEANUP.
- Also done: `test_qwen21_routes`, `test_qwen_sglang_prompt_contract`, `test_reference_multipass`, `test_token_limit_config`, `test_vlm_diagnostic_config`, `test_vlm_runtime`, `test_wp12_b2b_settings`, `test_wp12_service_profiles`, `test_knowledge_auto_bundle_inputs` (all verdict 1). Relations found while writing acceptance cases (kept, not ceilings): two `qwen-image` routes must both cover the listener deadline (`qwen-image-images-edit` and `qwen-image-base-images-edit`), `scaling.drain_deadline_seconds` must cover `end_to_end_deadline_seconds`, per-image input budget <= total input budget, client deadline must cover retries, generation sides are multiples of the geometry divisor.

### Checks (each once, on the final bytes unless noted)

| Check | Result |
|---|---|
| Focused rerun via `test_slot.py`, `-n 2`, `ANTHROPIC_BASE_URL` removed: the 35 failing files plus `test_int_ceilings`, `test_float_ceilings`, `test_sink_caps_round2`, `test_concept_wiring_config`, `test_json_depth`, `test_knowledge_api`, `test_claude_count_route`, `test_generation_reference_send`, `test_claude_usd_all_calls`, `test_config`, `test_config_effect_gates`, `test_config_key_effect`, `test_config_r1_edges` (44 files) | first run 4,438 passed, 2 skipped (Windows symlink privilege), **8 failed**: five test-side relation slips in my acceptance cases (listed above), fixed; the five touched files rerun: 401 passed, then `test_wp12_b2b_settings` 37 passed (one int-vs-float slip). The other 39 files were not rerun (unchanged since the first run) |
| Ruff `format --check` + `check` on all changed files | clean after two formatting fixes in `test_generation_retrieval_config.py` |
| mypy `--platform win32 src/image_correction` | Success, 404 source files |
| Mutants (scratch copy under `.tmp`, deleted) | 5 of 5 killed: (1) `max_passes` `le=64` re-added -> `test_max_passes_has_no_source_ceiling` plus 2 `test_int_ceilings` cases; (2) `public_page_size` bound dropped -> `test_knowledge_runtime[api-public_page_size-101]` plus `test_int_ceilings`; (3) both `max_prompt_characters` concept bounds dropped -> 2 `test_concept_wiring_config` plus 2 `test_int_ceilings`; (4) `bootstrap_stale_lock_seconds` given a default -> `test_model_setup_stale_lock_age_is_required_bounded_and_forwarded`; (5) evidence sink `max_records < 1` weakened to `< 0` -> `test_sink_rejects_invalid_policy_and_retention_values` |
| Run-439 overlays (`claude-haiku-primary-arm`, `claude-haiku-primary-verifier`, `route-a-generation`) | not edited; resolved settings of the three stacks `cmp`-identical to `before.json` |
| `git diff --check`, conflict markers | clean, none |

Source files changed in this phase (their hash scopes and the generation `implementation_digest` are stale on top of section 7): `src/image_correction/config.py` (two constants, four `le=`), `src/image_correction/route_a_provider.py` (bounded JSON parse).
