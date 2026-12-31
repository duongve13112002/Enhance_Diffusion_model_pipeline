> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CONFIG-EFFECT-FOLLOWUP Batch 5 review (Claude, fresh reviewer 1 of 2)

Target: worktree `r3-config-followup`, `f68db715` vs `8a7c8cc4` (Batch 5 delta), plus `.tmp/pm-scripts/patch_local_profiles.py` (main checkout, untracked) and `.tmp/pm-scripts/tests/test_patch_local_profiles.py`. Single-pass review (decision 112), high risk (130). Requirements: R-254 (paid-call budgets), R-235 (reference limit), R-261 context.

**Verdict: RETURN** (F1 P1, F2 P2).

## Step 0

| # | Unknown (ranked) | Resolution |
|---|---|---|
| 1 | Does unpinning `transport_retries` (Q3) let a paid route re-send uncounted calls? | Answered: yes for the third-party Images route (F1). |
| 2 | Do the evidence digests keep their bytes after `guidance_mode` removal? | Answered: yes, all 10 clients byte-identical, `fb712cb0` kept. |
| 3 | Is decision 369(3) "refuses (never trims)" implemented on every path? | Answered: no for generate-then-correct (F2). |
| 4 | Do the load-time, pre-call and backstop feather checks agree? | Answered: yes. |
| 5 | Does the patch script write only ignored `*.local.yaml` under the root, dry-run first? | Answered: yes. |

Plan: read the delta and its callers; rebuild the base tree in scratch and compare digests; run the changed tests once; probe F1/F3; review the patch script and its tests; write this report; delete scratch. Finish line: every check-list item has a coverage row. Read-only role, so the review continued after Step 0.

## Findings

### F1 (P1, reproduced): SDK retries are allowed on a paid third-party Images Edit binding

- Location: `src/image_correction/config.py:3333` (`OpenAIImagesEditorSettings.transport_retries: StrictInt = Field(ge=0)`), consumed as `max_retries=config.transport_retries` in `openai_images_editor.py`. The budget counts only Gemini retries: `candidate_coordinator.py:3058-3063` ("routes without a counted retry mechanism only require >= 1"; `retry_ambiguous_outcomes=False`, "Safety-bound: an ambiguous paid call is never re-sent (it could pay twice)"). `config.py:9026` checks `allow_cloud` for third-party routes but not retries.
- Input: `configs/external-openai-images.example.yaml` with `editor.openai_images.transport_retries: 2` (probe `test_p1_third_party_images_binding_accepts_sdk_retries`).
- Observed: the profile loads, `data_boundary == "third_party"` and `transport_retries == 2`. openai 3.13.0 `_base_client.py:1081-1091` retries timeouts and 408/409/429/5xx, so these ambiguous outcomes are re-sent up to 2 more times per logical call. `max_editor_logical_calls` and `max_safe_transport_attempts` do not see these re-sends.
- Expected: Q3 says "counted retries through the SDK's documented retry argument". The 319(7) precedent says "SDK-internal retries stay off (they are not countable before dispatch)". Q2 and the coordinator safety bound say never re-send an ambiguous paid call. So the profile should either be refused or have its re-sends counted against the paid budget (R-254).
- Impact: wrong authorization of paid calls. One profile value can triple the provider calls (and the charges) per logical call beyond the user's validated cap. This defect class always blocks (decision 130).
- Minimal fix: refuse `transport_retries > 0` when `data_boundary == "third_party"`, in `OpenAIImagesEditorSettings` and on every `openai_images_routes.*` entry, with a refusal test. The alternative is to add `1 + transport_retries` to `max_safe_transport_attempts` and the logical-call budget for Images routes, but that still re-sends ambiguous calls, against Q2. Keep self-hosted (`data_boundary` self) values free.
- Bug class: uncounted provider retries on a paid path (budget/authorization). Siblings probed:
  - `VisionSettings.transport_retries` (`config.py:1147`): self-hosted only, so not paid. Clean.
  - Gemini editor, planner and diagnostic: counted (`config.py:1934`, `4510`). Clean.
  - Knowledge/Retrieval: still pinned. Clean.
- Recall: N067 7.14 lists "Bounded transport retries | required-invariant". The committed profiles all stay at 0 (369(4)), so today's configured behaviour is unchanged. The defect is that a validated value can break the invariant.

### F2 (P2, reasoned): Decision 369(3) "refuses (never trims)" is not implemented for generate-then-correct

- Location: `src/image_correction/generation_correction.py:213` (`explicit_reference_ids=()`) and `:222` (`max_reference_images=settings.max_reference_images`). Auto-references are trimmed (`auto_references.py:407`, `:526`, `dropped_by_cap`). Only explicit plans are refused (`support_assembly.py:1652`).
- Input: a generation correction where automatic reference selection yields more than `max_reference_images` (for example 5 against the committed 4).
- Observed: the plan is trimmed to 4. The edit spends its editor call, and the result is capped at NEEDS_REVIEW. The task-file outcome row (`R3_CONFIG_EFFECT_FOLLOWUP_TASK.md:191`) marks the row "done: reclassified as effective".
- Expected: 369(3) says admission refuses a plan above the profile value and never trims it. Line 320 of the same file says to "Wire at admission | After the Phase A request v2 merge". The two rows disagree.
- Impact: a user-approved behaviour is reported as done but is not active. Automatic plans are silently shrunk, which is a mandatory-requirement drop risk under section 10 (Boundaries).
- Minimal fix: either implement the admission refusal for auto-reference plans (refuse before dispatch when the selection exceeds the cap), or relabel the row "deferred until Phase A" and keep the "PM decision pending user review" open. Add a test either way.
- Bug class: a claimed decision that is not wired. Sibling probed: the explicit-reference path refuses correctly. Clean.

### F3 (P3, reasoned): The WeeLLM RAM-fit size undercounts linked weight files

- Location: `src/image_correction/resources.py:1570` (`os.stat(candidate, follow_symlinks=False).st_size`; walk at `:1561` with `followlinks=False`).
- Input: a component snapshot whose `*.safetensors` entry is a symlink to a multi-GiB blob (the Hugging Face cache layout on Linux).
- Observed: the link's own size (bytes) is counted, so `weellm_ram_cache_fits` passes. WeeLLM 0.1.0 `SafetensorsRAMSeeker` calls `open(filepath)`, which follows the link and caches the full blob.
- Expected: a size equal to what WeeLLM loads, or a refusal for links.
- Mitigation: the setup artifact verifiers refuse links (`flux2_artifacts.py:291-297`, `qwen21_artifacts.py:874-877`; `docs/model-storage.md:77`). However, the editor load path (`flux2_editor.py:883` and `qwen21_editor.py:1404`/`1456` via `_verify_local_component_policy`) does not, so the RAM check depends on an earlier setup step. The symlink probe could not run here (WinError 1314, no symlink privilege).
- Minimal fix: refuse links in `weellm_ram_cache_bytes` (consistent with model-storage.md), or follow them after a containment check.
- Bug class: link/size identity. Siblings: junction directories (`os.walk(followlinks=False)` does not enter them, so they are undercounted the same way). The same fix covers both.

### F4 (P3, reasoned): The WP8 "no Images Edit retry, ever" invariant is no longer backed by the binding pin

- Location: `src/image_correction/wp8_contracts.py:502` (`images_edit_retries: Literal[0]`, a known-defect row, not enforced). The WP8 route checks (`wp8_evaluation.py`) do not check the binding `transport_retries`.
- Input: a WP8 evaluation profile whose Images binding has `transport_retries: 1`.
- Observed: before Batch 5 the binding's `Literal[0]` made this impossible. Now WP8 evidence can claim `images_edit_retries: 0` while the SDK retries.
- Fix: the F1 refusal closes this for third-party bindings. For self-hosted WP8 routes, require binding `transport_retries == images_edit_retries` in the WP8 profile check.

### F5 (P3, reasoned): implementation-notes claims a pre-existing check as new

- Location: `implementation-notes.md:3456`, "Also enforced: … a provisional generator batch refusing `seconds_per_call`".
- Observed: the `generation_registry.py` diff `8a7c8cc4..f68db715` contains no such change (only the evidence and Gemini hunks). The refusal pre-dates Batch 5.
- Fix: drop that clause, or mark it "already enforced (pre-existing)".

### F6 (P3, reasoned): The new source ceiling is not classified

- Location: `src/image_correction/generation_registry.py:438` (`max_tokens_per_reference_image: StrictInt = Field(ge=1, le=1_048_576)`).
- Observed: a new `le=` ceiling. It matches its siblings (`:428`, `:430`), but the task-file literal classification has no category for it. Decision 315 and section 5 require every retained literal in the changed path to be classified.
- Fix: classify it as `protocol-bound` (Gemini 1,048,576-token input ceiling) with its reason in the task-file audit, or share a named constant with the siblings.

### Nonblocking notes

- No test exercises a paid-route retry refusal (it will come with the F1 fix).
- The patch-script tests do not cover link or junction refusal of a `*.local.yaml` (`contained()` refuses it in code). A one-case test would be optional.
- Residual stated by the implementer: `weellm_cache_to_ram` keeps a class-wide source default (`StrictBool | None = False`). Accepted under 369(4).

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Evidence binding (`evidence_values()`, `fb712cb0`, Qwen/Gemini unchanged) | Clean | Base tree rebuilt in scratch (base code and configs). All 10 generation clients (4 FLUX, 6 Qwen) have identical `batch_measurement_binding` and `policy_digest` on both sides. One binding = `fb712cb0…`. 21 non-runtime configs fail to load identically on both sides. |
| Gemini admission | Clean | `gemini_generator.py:382-390` runs before the bytes check, ledger, credential load and reservation. Formula is an upper bound (prompt only, no system instruction). Loader floor of 1120 is tested. ASSUMPTION cites both pages. No provider call. |
| Feather budget | Clean | `(inner + 2*dilation) * pixels` is the same at load (`config.py:7123`), pre-call (`_composite_precall`) and in the backstop. `FEATHER_BUDGET_EXCEEDED` is in `COMPOSITE_PRECALL_REFUSALS`. A post-call refusal is labelled `composite_refused`. `native_only` is unaffected. |
| `transport_retries` | **F1, F4** | Self-hosted vision is clean. The `configs/README.md` worst-case text matches the openai 3.13.0 source. |
| Warm pool (320(2)) | Clean | `_validate_warm_residency` (`config.py:713`) requires equality. `residency_from_execution` derives it. Approval is non-empty. The qualifier requires the exact key set (an extra-key mutant is caught). |
| `weellm_cache_to_ram` | F3 (P3) | GiB units match WeeLLM. The refusal comes before `from_pretrained`. |
| `service_id` scope | Clean | Regex-bound. `managed_runtime_environment` scopes TEMP and caches under the root per service. Errors are mapped to `VlmGatewayError`. |
| `concept_copy_max_distance` | Clean | `correction_production.py:681` equals `copy_guard_distance(route)` (route identity binds the same value). |
| `GeneratorBatch`, `max_reference_images` claims | **F2**; F5 | `GeneratorBatch` rows are correctly `validation-gate`/`evidence-identity`. |
| Allowlist ratchet | Clean | Both allowlists imported: EXEMPTIONS 28→12, PINS 7→5. The remainder is knowledge/retrieval plus WP8 rows. |
| Literal classification | F6 (P3) | |
| Patch script | Clean | Read in full (590 lines). Dry run by default. `--apply` needs ruamel from the project `.venv`. Each file is backed up under `.tmp/local-profile-backup/` before an atomic replace. Writes only `configs/**/*.local.yaml`; all existing ones are Git-ignored (`git status --ignored`). `contained()` refuses links and out-of-root paths. Merge-key and shared-alias files are left for manual edit. Round trip equals the plan. Never references `.secrets`. The wildcard over `openai_images_routes.*` is correct (each entry is an `OpenAIImagesEditorSettings`). 17/17 tests passed. |
| Docs | F5 (P3) | `configs/README.md`, `docs/editors.md`, `docs/generation-pipeline.md`, N080 finding 12 and the findings note match the code. |
| Security / secrets | Clean | No secret access in the delta or the script. |
| Lifecycle / cleanup | Clean | The gateway `ExitStack` releases the pool, listener and runtime environment. |

## Commands and results

- Changed tests (25 files, limiter, `-n 2`): 1741 passed, 5 skipped, 1 failed. The failure is the known pre-existing `test_sam_count_route::test_the_script_runs_the_sam_route_with_its_concurrency`.
- `test_patch_local_profiles.py` (limiter, main `.venv`): 17 passed.
- Probes `.tmp/r3-review/cfgb5/test_probe_b5.py`:
  - p1 passed (F1 reproduced);
  - p3 returned early because symlink creation failed with WinError 1314.
- `digests.py` / `rebuild_base.py`: digest comparison as in the coverage table.
- `ratchet.py`: counts as in the coverage table.
- Ruff/mypy: `not_run` (the author and PM run them; no concrete suspicion).
- Not run:
  - GPU, live provider and full suite (out of scope for the worktree; CI is canonical);
  - a Linux symlink probe for F3 (no privilege on this host).

## Recall queries

`recall.py search` was run with:

- "warm pool approval explicit permission" → no hits
- "gemini max_input_tokens reference image tokens" → N080:32
- "transport_retries paid call retry" → no hits
- "feather pixel passes composite budget" → no hits
- "warm_pool" → findings note :37/:192, N088 G5, decision 320
- "transport_retries" → N067 7.14 / 1.12, findings note :141
- "ambiguous paid" → N067 9.3, R-254, N069:190
- "feather budget" → no hits
- "max_reference_images" → R-029, R-235, findings note :206

Scratch `.tmp/r3-review/cfgb5/` was deleted after this report.

## Delta re-review (`f68db715..80630c3f`, decision 112 step 4)

**Verdict: ACCEPT.** F1-F6 and Gemini G1 are fixed, and the changed lines introduce no regression. One new nonblocking finding: D1 (P3).

| Item | Result | Evidence |
|---|---|---|
| F1 | Fixed | `config.py:3545-3552`: the refusal sits in `validate_endpoint_and_bounds` (after-validator, with no earlier `return`). It therefore covers the shared `editor.openai_images` binding and every `openai_images_routes.*` entry (same class). The client config `openai_images_editor.py:553-555` mirrors it. Self-hosted bindings still accept > 0: `test_config_r1_edges.py` uses the dev self-hosted route, and the transport tests pass 3. Tests cover the shared binding, a route (through `EditorSettings`) and the client. `configs/README.md` documents the safety bound. |
| F2 | Resolved by relabel (369(3), deferred after the Phase A merge) | `DEFERRALS` row plus `test_deferrals_are_effective_recorded_and_still_pending`. The task row, implementation-notes and the findings note agree. Staleness precision: see D1. |
| F3 | Fixed | `resources.py` `_refuse_link` checks the root, then each directory's entries top-down before `os.walk` descends (`os.path.isjunction` exists on the pinned Python 3.12.10). The FLUX (`flux2_editor.py:938-951`) and Qwen (`qwen21_editor.py:1530-1544`) loaders map `WeeLLMRamCacheLinkError` to `setup_required`, before `from_pretrained`; tests assert the code and that nothing was loaded. With `cache_to_ram` false, nothing changes (short-circuit). The real junction case ran here. The symlink cases were skipped (WinError 1314); the mocked link checks cover them. |
| F4 | Fixed | `wp8_evaluation.py:895-898` requires binding `transport_retries == generation.images_edit_retries`. The `images-edit-retry` refusal case is added. |
| F5 | Fixed | The note now says the `seconds_per_call` refusal was already enforced. |
| F6 | Fixed | `GEMINI_TOKEN_FIGURE_BOUND` is classified protocol-bound in source, with a cited reason. It is used for both token fields. `max_prompt_characters` (a character bound) predates this batch and is outside the delta. |
| G1 | Added | `test_official_async_images_transport_passes_the_configured_retries` checks `max_retries`, the key and the http-client settings. |

### D1 (P3, reasoned): the deferral row's site token would survive a correct 369(3) fix

- Location: `tests/support/config_effect_allowlist.py:1875`, site `auto_references.py|"dropped_by_cap"`.
- Path: `auto_references.py:407` computes `cap = min(policy.reference_budget(route_max), total_reference_limit)`, and `:526` returns `"dropped_by_cap"` for either limit. The `total_reference_limit` trim is intended behaviour (R-225, N078:221: "lowest keywords dropped, generate"). A correct fix would refuse only when `max_reference_images` is the binding limit, so `"dropped_by_cap"` stays at `:526`.
- Observed vs expected:
  - Removing the trim outright removes the token, so the row goes stale as the PM asked.
  - The realistic fix leaves the token in place. The row and the findings note would then keep reporting the work as deferred after it lands, so the row would not go stale.
- Impact: stale documentation and detector state only. No wrong runtime result, so this is nonblocking.
- Minimal fix (with the Phase A follow-up or now): point the site at a token unique to the deferred trim, for example a `# deferred 369(3)` marker on the `cap =` line. Better still, add a behavioural pending test (an automatic plan above `max_reference_images` is still trimmed) that fails when the refusal lands.
- Bug class: a staleness check keyed on shared text. Sibling checked: the other allowlist detectors key on key identity, not on text.

### Checks

- Delta test files `test_config_key_effect`, `test_config_r1_edges`, `test_flux2_editor`, `test_openai_images_editor`, `test_qwen21_editor`, `test_resources`, `test_wp8_evaluation` (limiter, `-n 2`, run once): 426 passed, 7 skipped. The skips are missing Qwen processor files and symlink privilege.
- Not run:
  - Ruff/mypy (author and PM own them; no suspicion);
  - full suite (CI is canonical);
  - mutants (the delta is small and each refusal has a direct test).
- Scratch `.tmp/r3-review/cfgb5d/` deleted.
