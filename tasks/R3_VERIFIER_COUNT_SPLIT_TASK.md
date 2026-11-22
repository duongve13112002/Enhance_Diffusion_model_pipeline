# Verifier split from count verification and SAM concept translation (decision 659; R-261)

Branch `r3-verifier-split` from 39b9f2f8. High-risk (verification/attestation): Step 0, then a Gemini pre-mortem, then code; two reviewers.

## User decision

659 (2026-11-22, board `q-20261122-verified-arm` option A, "Theo 2 cách bạn suggest nha"): counting and SAM concept translation stay on the local Qwen VLM; only the post-edit verdict goes to the configured verifier (Haiku 5.5 in the demo verified arm, <= 5 calls, decision 656), so the two demo edit arms differ only in the verifier.

## Measured by the PM (15:05, `.tmp/pm-scripts/verified_variants.py`, in-memory validation of `configs/evaluation/demo655-edit-verified.local.yaml`)

| Variant of the verified copy | Result |
|---|---|
| as written (`verification.provider_id: claude`, attesting [claude], model claude-haiku-5-5; `count_verification.route: vlm`, `relative_count.source_counter: sam`, `sam.concept_provider_id: local`) | refused: `a local sam concept provider converts its English concept with the local verification VLM` (`config.py:13106-13111`) |
| `sam.concept_provider_id: claude` | refused: needs the primary Haiku VLM arm window granting `sam_concept` |
| `count_verification.route: claude` | refused: the claude block belongs exactly to a route, agreement member or source counter claude |
| `count_verification: null` / `{route: none}` / route sam / no source counter | refused (required block; field required; 317(3) source counter must differ) |
| also in the path | `config.py:13019-13026`: a vlm count counter is the local observation_first_v1 verifier (a Claude verifier is count route claude) |

The plain edit copy (`demo655-edit.local.yaml`, local verifier) loads. The verified copy differs from it in 5 lines (verification provider/model/attesting, role_limits.verification 5, roles.verification.enabled true).

## Step 0

Worker: Sonnet 5.5. R-261. Read-only so far; ~29 tool calls. Evidence = file:line from reading (nothing run yet).

### What the code says (corrections to the PM plan)

1. **Route `vlm` is not a separate local call.** It reads every COUNT row *inside the verdict call* (`candidate_coordinator.py:2146-2147`, `_verifier_checks_attest`; `config.py:13015-13026` pins `use: attest` to a local `observation_first_v1` verifier). With a cloud verifier that reading is Claude's, i.e. route `claude`. So "counting stays local" cannot be a client swap for route `vlm`+`attest`; it stays refused (unchanged). The demo is `use: qualify_only` (demo655-edit.local.yaml:1341): no route call, counts end `completed_unverified` in both arms. The only local-VLM calls left in the demo shape are SAM's English-concept translation (and a `vlm` SOURCE counter, which no committed profile uses: `grep source_counter:` finds only `sam` and `null`).
2. **Where the local VLM client is built (every site):** `count_source_counter.py:905 verification_client_context` (used at :952 by `sam_concept_client` and :973 by `VlmSourceCounter`). Callers of `sam_concept_client`: `correction_production.py:750`, `correction_review_operator.py:389`; of `source_counter_from_settings`: `correction_production.py:775`. Qualification-side translators: `count_qualification.py:3147, 3242`, `sam_count_route.py:401` (cloud concept client only). The client itself is `qwen_client_from_settings(stage="verification")`: connection = primary `vision`; **its deadline is `verification.timeout_seconds`** (`qwen_client.py:1631`), its wire model `vision.model_alias` (:1616), request parameters `vision.request_parameters("verification")`. `role_settings(..., "verification")` (`vlm_selection.py:443-449`) keeps the primary connection and revalidates the source profile.
3. **Reads of `verification.*` for a non-verdict purpose (class sweep) and decision:**

| file:line | purpose | decision |
|---|---|---|
| `config.py:13106-13111` | local sam concept needs `verification.provider_id == local` | change: validate the new reference |
| `config.py:13015-13026` | an attesting `vlm` counter is the in-verdict local verifier | keep (verdict reading); message unchanged |
| `config.py:13073`, `13115-13117` | cloud counter/translator under `attest` needs provider in `verification.attesting_providers` | keep (537/564 attestation list, not a provider read) |
| `qwen_client.py:1631` | deadline of the stage-`verification` client (verdict AND count/concept) | change: count/concept client takes its deadline from the new block |
| `count_qualification.py:1894-1911` `_translator_identity` | route identity of the local translator (provider/model) | change: source from the new block; keys and values stay byte-identical |
| `count_qualification.py:2125-2153` `vlm_route_identity` | in-verdict `vlm` route identity | keep (verdict reading) |
| `count_qualification.py:2033-2036` | agreement `shared_translation` compares translator vs vlm member | keep logic (translator side now from new block; equal values today) |
| `claude_count_route.py:137`, `gemini_count_route.py:125,131` | `independence_scope`, `max_prompt_bytes` of the cloud counters | keep: shared bounds, not provider/model |
| `b3_cluster_smoke.py:1148-1150` | adds verifier deadline to the VLM caller list when local | change: also add the new block's deadline |
| `vlm_arm.py:99-100` | arm table row `verification` provider/model | keep; `count` row stays route-only (arm records are frozen by 412/429/439; see Q4) |
| `provider_windows.py:228`, `visual_composition.py:954,1024,1084,1195`, `generation_pipeline_runtime.py:1783,1820,2193`, `generation_verifier_route.py:381-393`, `openai_images_correction_route.py:453` | verdict dispatch and bounds | keep (verdict) |
| `config.py:12077-12153` | local verifier identity vs the vision connection | refactor into one helper used for `verification` (local) and the new block |

### Unknowns (measured as unknown, not assumed)

- Managed-local pool: whether `managed_qwen_client_pool_from_settings(stage="verification")` / `pool.lease` read the deadline from `qwen_client_config_from_settings` (expected) or elsewhere: `unmeasured`; read before coding.
- The first refusal after `13106` is lifted may be another validator (the PM probe stops at the first): measure by loading the verified copy in-memory after the validator change.
- Which of the 44 test files naming `count_verification` build profiles in Python (`tests/config_factories.py`) and need the new block: `unmeasured`.

### Questions for the PM (ranked)

1. Is `use: qualify_only` with route `vlm` under a cloud verifier acceptable as "counting stays local" for the demo (counts end `completed_unverified` in both arms; only SAM concept translation is a local call)? A cloud verifier cannot make an attesting `vlm` route (verdict = reading); I keep that refused.
2. Shape: new required-when-used block `count_verification.local_vlm` {`provider_id: local`, `model_id`, `timeout_seconds`} (my recommendation) rather than a reference into `vlm.providers` (the `vlm` block is absent from some profiles, and `role_settings` already needs it only for non-verification stages).
3. Overlays: with presence-exactly semantics an overlay that moves the concept provider to `gemini`/`claude` must set `local_vlm: null`. OK? (Alternative: allow an unused block; I recommend refusing, like every other sub-block.)
4. `vlm_arm.py` count row: leave unchanged (frozen arm records) and name the local counter only in the new block. OK?
5. Deadline: new `local_vlm.timeout_seconds` (validated `<= vision.request_timeout_seconds`, like `verification.timeout_seconds` today) rather than reusing `sam.concept_timeout_seconds` (a call-level bound with another meaning).

### Design

- **Schema:** `CountLocalVlmSettings(FrozenConfigModel)` all fields required, no defaults: `provider_id` (via `profile_provider_id`, then must be `local`), `model_id` (same lowercase grammar as `VerificationSettings.model_id`), `timeout_seconds` (StrictFloat > 0). Field `CountVerificationSettings.local_vlm: ... | None` with `exclude_if None`.
- **Presence rule (exact, fail closed):** required iff the block makes a *separate* local VLM call: `sam` block present with `concept_provider_id == local`, or `source_counter() == vlm`; refused otherwise (`validate_route`, next to the existing "block belongs exactly to" loop, `config.py:8007-8012`).
- **Validators:** `_validate_sam_concept_provider` local branch checks `local_vlm` (not `verification`); `validate_count_verification` runs the shared local-identity helper (`model_id` equals the vision connection identity: served_model / approved GGUF ids / descriptors bound to `vision` / registry identity; `timeout <= vision.request_timeout_seconds`; needs `vision`). `verification.provider_id` may then be `local`, `claude` or `gemini` regardless of the counter. Identity of a local `verification` is unchanged.
- **Runtime:** `verification_client_context` becomes `counter_client_context`, reading only `count_verification.local_vlm` (raises if absent); `qwen_client_config_from_settings`/`qwen_client_from_settings` and the managed pool get an explicit `timeout_seconds` argument used only by this path (stage stays `verification`, so request parameters and the route identity bytes are unchanged). `_translator_identity` takes provider/model from `local_vlm`. No `verification.*` read remains in count/concept code.
- **Attestation unchanged:** 537, 309, 316, 564 listings untouched; a translation is not a verdict.

### Fail-closed allowlist invariant

The local VLM that counts or translates is exactly `count_verification.local_vlm`: provider `local`, model validated against the vision connection, present exactly when used, never derived from `verification.*`. No count/concept code path reads `verification.provider_id`, `model_id` or `timeout_seconds`; a cloud verifier composes no count or concept client of any provider, and a cloud counter/translator exists only through its own route/provider fields with their own listings and windows. Missing, extra, non-local or wrong-model `local_vlm` is a load error.

### Profile migration list (measured by grep)

- 16 committed profiles carry `concept_provider_id: local` and get `local_vlm` {local, today's `verification.model_id`, today's `verification.timeout_seconds`}: configs/dev.yaml, linux-h200.yaml, external-sglang-qwen-image-2-1.example.yaml, external-vllm-omni-flux2-klein.example.yaml, external-vllm-omni-flux2-klein-9b.example.yaml, r1-c06-three-route-evaluation.example.yaml, r1-gemini-planner-e2e.example.yaml, r1-private-flux-evaluation.example.yaml, r1-white-mug-e2e.example.yaml, services/correction.example.yaml, evaluation/r3-gen-8gb.example.yaml, evaluation/r3-gen-8gb-correction.example.yaml, evaluation/demo655-edit.local.yaml, demo655-gen.local.yaml, demo655-r3-gen-8gb.local.yaml, demo655-r3-gen-8gb-correction.local.yaml. The four `*.local.yaml` are PM-owned copies: edit only the committed ones if tracked, otherwise list for the PM (`configs/*.local.yaml` at root are never touched).
- No change: qwen-image-2-1.example.yaml (route `vlm`, no concept/source call; to confirm by loading), the 4 overlays (claude-haiku-primary-verifier, gemini-edit-vlm, vast-arm-relative-cross-check, vast-arm-relative-unverified): each loads on a base; `gemini-edit-vlm` (concept `gemini`) must null `local_vlm` per Q3. Final counts: measured by a loader sweep over every committed profile and overlay after the change.
- Digests: values keep byte-identical qualification route identities; digests that hash profile bytes (`tests/fixtures/{a2_profile_history,audit_a1_profile_identity,hardcode_profile_identity,repin_638}.json` and the `digest_pins` set) are re-pinned after measuring which move.

### Test plan

Focused files (decided by grep after Step 0 approval): config validators for `count_verification`, `sam` concept provider, count qualification identities, `count_source_counter`, post-edit verification/attestation, demo overlay tests, profile sweep once. ONE pytest command through `test_slot.py`, `-n 2`, `-p no:cacheprovider`, `--basetemp .tmp/vsplit/bt`.
- Verified demo shape (verification claude, attesting [claude], route vlm qualify_only, source sam, concept local, `local_vlm` set) loads; plain shape loads and its resolved listed values are unchanged (before/after table).
- Refusals: `local_vlm` missing when concept local; present when concept is cloud / no sam; `provider_id` non-local; wrong `model_id`; `timeout_seconds` > vision deadline, zero, NaN; retired spelling; unknown key.
- Non-default override test: `local_vlm.timeout_seconds` reaches the client config (deadline differs from `verification.timeout_seconds`).
- Labelled double: with a cloud verifier, `sam_concept_client` and `VlmSourceCounter` make zero Claude/Gemini calls and one local client lease with the new deadline.
- Hypothesis property: for provider combinations (verification local/claude/gemini x concept local/claude/gemini x route x source), validation accepts iff the invariant holds (presence exact, provider/model rules, listing rules) and never silently picks a provider.
- Mutants (4-8, scratch copies): runtime reads `verification` again; deadline from `verification`; presence check dropped; non-local provider accepted; identity from `verification.model_id`.

### Status (updated during implementation; ~85 tool calls so far)

Step 0 approved (Q1-Q5 accepted). Pre-mortem 1-6 adopted. DONE so far (uncommitted, in worktree):
- `config.py`: new `CountLocalVlmSettings` (provider local only, model grammar, finite >0 timeout); `CountVerificationSettings.local_vlm` + `uses_local_vlm()` + exact-presence refusal in `validate_route`; one helper `RuntimeSettings._require_local_vlm_identity(subject=...)` (extracted from the old `verification` local branch; messages parameterised, `verification` text identical) used for `verification` (local) and `count_verification.local_vlm`; `_validate_sam_concept_provider` local branch now needs `local_vlm`; `validate_count_verification(info)` runs the helper. `config.py:13015-13026` (attesting vlm route needs a local verifier) untouched.
- `qwen_client.py`: `timeout_seconds` (verification stage only, refused otherwise) on `qwen_client_config_from_settings` / `qwen_client_from_settings`; `verification_timeout_seconds` on `ManagedQwenClientPool` / `managed_qwen_client_pool_from_settings`. Measured: no client-config cache exists (config rebuilt per lease), so the deadline cannot leak between pools.
- `count_source_counter.py`: `verification_client_context` renamed `counter_client_context`, reads only `count_verification.local_vlm` (ValueError when absent), passes its timeout; 4 test monkeypatch names updated in `tests/unit/test_vlm_gaps_1b_cloud_route.py`.
- `count_qualification.py::_translator_identity` sources provider/model from `local_vlm`, key `"verification"` and value shape unchanged; `b3_cluster_smoke.py` adds the local_vlm deadline.
- 12 tracked profiles migrated (`local_vlm` before `sam:`; values = today's verification model/timeout: qwen35-2b/120.0, linux-h200 qwen38-27b/120.0) + `overlays/gemini-edit-vlm.example.yaml` (`local_vlm: null`). In-memory probe `.tmp/vsplit/probe_load.py`: all 13 committed profiles with `count_verification` VALID (incl. unchanged qwen-image-2-1.example), `demo plain + local_vlm` VALID, `demo verified + local_vlm` VALID. The 4 `configs/evaluation/demo655-*.local.yaml` are untracked/ignored PM copies: NOT edited (PM adds the block; snippet: `local_vlm: {provider_id: local, model_id: qwen35-2b, timeout_seconds: 120.0}` under `count_verification`).
- Measurements: (a) pool lifecycle: `counter_client_context` builds its OWN pool (`managed_qwen_client_pool_from_settings(pool=None)` -> fresh `managed_qwen_supervisor_pool`), stops only that pool; a shared verifier pool is never passed in; two pools on the same host:port fail closed (`_require_available_port`, `qwen_service.py:801-808`), no stop of the other. (b) `sam.concept_timeout_seconds` is a per-call cap passed to `client.request_validated(timeout_seconds=...)` (`sam_count_route.py:352-358`; client takes `min(config, call)`, `qwen_client.py:977-980`): it only shortens a call; the client deadline also serves the vlm SOURCE counter (job-remaining deadline), and migrated profiles carry 120 vs 30. Gemini's `local_vlm.timeout <= concept_timeout` rule NOT adopted: not the end-to-end deadline of every call the block serves, would break today's values (120 > 30) and not apply without sam.
- Full run of 36 test files started (`.tmp/vsplit/run1.txt`, background). Known follow-ups: `tests/support/cloud_verifier_stack.relative_unverified` and `overlays/vast-arm-relative-unverified.yaml` must also drop `local_vlm` (null); `tests/unit/test_vlm_gaps_1b_config.sam_raw` cloud providers need `local_vlm=None`; `tests/unit/test_edit_window_profiles.edit_window_raw` comment ("a Claude verifier has no local VLM") is now obsolete.

## Round 2 (QA feedback: diagnose first, then re-pin) - progress

Q5 note kept: `count_verification.local_vlm.timeout_seconds` is `<= vision.request_timeout_seconds` only; the `<= sam.concept_timeout_seconds` rule is not adopted because `sam.concept_timeout_seconds` is a per-call cap (min with the client deadline), not the end-to-end deadline of the same call (measured in round 1).

### Per-group classification (one node each; classes a digest pin, b helper/fixture, c behaviour, d pre-existing)

| Group (round-1 failures) | One-node evidence | Class | Action |
|---|---|---|---|
| `scripts/count_verifier_qualification.py` (3 in `test_vlm_gaps_1b_cloud_route`, all CLI nodes) | `ImportError: cannot import name 'verification_client_context'` (script line 227) | missed sibling caller of the removed function (source, not a test) | script now imports `counter_client_context`; docstring updated |
| `src/image_correction/vast_host.py` (`test_vast_flow_profile` ~30, `test_every_flow_renders...`, `test_an_arm_overlay_changes_only_its_own_values`) | `count_verification.local_vlm.model_id differs from the model_id of a vlm descriptor bound to the vision connection`: the text renderer rewrote `verification.model_id` to the host VLM, not the new block | missed sibling consumer (source) | `render_vast_profile` also rewrites `local_vlm.model_id` (one `_replace_block_values` call); proof below |
| `test_count_routes` (3), `test_method_comparison`, `test_relative_count_method`, `test_sam_count_route`, `test_edit_window_profiles` (1), `test_agreement/claude_count_route`, `count_qualification_doubles` | `local_vlm belongs exactly to ...` raised by helpers that drop `sam` or switch the concept provider without touching `local_vlm` | b | helpers follow the presence rule (`reconcile_local_vlm` in the doubles; explicit `local_vlm: null` where `sam` is dropped); the rule itself is unchanged |
| `test_vlm_gaps_1b_concept_composition` (2) | `source_counter_raw` built a vlm source counter without `local_vlm`; the translator-identity test called `_translator_identity` on a cloud-concept profile with no local call | b | helper adds dev's `local_vlm`; the test keeps its key-set assertion and now also asserts the refusal when no local reader exists |
| `test_vlm_provider_neutral` (11) | `_verifier_only_source_counter` dropped `sam` but kept `local_vlm` | b | helper nulls `local_vlm` (3 cloud-verifier compositions keep their old digests) |
| `test_repin_638` (26), `test_auto_reference_off_golden` (~100), `test_call_limit_null` (10), `test_attest_listing_paths` (1), `test_vlm_provider_neutral` (digest rows) | digest of the current identity payload differs from the row's `new` | a | re-pin below |
| `test_concept_qualification` (25) | `TypeError: label() missing 1 required positional argument: 'noun'` at `test_concept_qualification.py:95` | d | not touched: `git show HEAD:` shows the same `label(text, kind, expected, noun)` and the same 3-argument call, so HEAD fails identically (commit ecf9738a records "6 pre-existing noun/entity nodes stay failed") |
| `test_r3_gen_8gb_profile::test_ram_budget_below_the_weellm_floor_is_refused` | `DID NOT RAISE`; `git grep -i weellm HEAD -- src` has no RAM-floor refusal at HEAD | d | not touched |
| `test_edit_window_profiles::test_the_attest_different_model_overlay_...` | the overlay file `edit-attest-different-model.example.yaml` (unmodified by me) holds `qualification` and more, while the test asserts it is only `verification.independence_scope` | d | not touched |
| `test_claude_arm_config::test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off` | `KeyError: 'merged_vlm_primary'` for `configs/overlays/demo-8gb-store-reader.yaml` (unmodified by me) | d | not touched |
| `test_vlm_provider_neutral[linux-h200+arm412]` (line 959, pre-transfer chain) | `branch` equals the HEAD payload byte for byte (row proof below), so the chain after it is HEAD's function of HEAD's input | d | not touched |

No class (c) result: no identity, route, report or verdict differs from before. Proof by bytes:
- Identity: for all 26 rows of `tests/fixtures/repin_638.json` (9 profiles x A1/A2 plus 8 A1 compositions), stripping only `count_verification.local_vlm` from the current identity payload reproduces the row's recorded `old` digest (26/26). 23 rows carry the block and moved; 3 cloud-verifier compositions (`dev+base439`, `dev+pc_r1`, `dev+pc_r2`) carry none and did not move. New fixture strip entry `count_verification.local_vlm` (commit label `d659`, reason recorded), `strip_count` +1 on the 23 rows.
- Stacks: 11 stack rows moved (412, 429, dev, linux-h200, claude-escalation: granted and untrusted; claude-escalation attest_root); 8 unchanged stack rows reproduced their recorded digest with the same formula before I trusted it for the moved ones; `strip_count` +1 on the 11.
- Vast render: `render_vast_profile` of HEAD `dev.yaml` with the HEAD `vast_host.py` versus the current `dev.yaml` with the current one, for `l40s-host.json` and `rtx5090-host.json`: the only difference is the 4 added `local_vlm` lines (provider `local`, model `qwen38-27b` = the host VLM, timeout 120.0).
- Old -> new digests (first 8 hex, profile A1/A2 rows): dev `cdcfdf71 -> f86ed613`; klein-9b `39760b33 -> 4a02a63b`; klein `d8a7a0a4 -> 467971ad`; linux-h200 `90bcfd45 -> 78860108`; r1-c06 `82df0798 -> 8924ab1a`; r1-gemini-planner `5d9428cf -> bc0cc061`; r1-private-flux `dc44f002 -> 2b92cd22`; r1-white-mug `5199fa44 -> 78ff9930`; services/correction `104fe95b -> d15d2d6d`; dev+arm412 `b81d7081 -> 2f700618`; dev+bare `cdcfdf71 -> f86ed613`; dev+local `f3fcffef -> 0325b8a3`; linux-h200+arm412 `0568b816 -> a2eaf753`; linux-h200+bare `90bcfd45 -> 78860108`. Stacks: 412 granted `b5776ee5 -> 6b320544`; claude-escalation attest_root `f62cc9f6 -> c38a4670`; the others are in the fixture diff.
- The pinned `EXPECTED_PROFILE_DIGESTS`-style tables in the tests are unchanged: they are rebuilt from the current payload by the strip rule, which is the proof that the only move is the block.

Scratch note for the PM: `tests/unit/test_zz_measure_659.py` is a docstring-only scratch file I could not delete (the shell guard allows deletes only under `.tmp/`); please delete it.

### Final state (round 2, done check)

Final focused run: 164 files (importers of the 7 changed `src` modules, the touched tests, the pin/profile tests, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`), 12 chunks of 14 files through `test_slot.py` (`-n 2`, `-p no:cacheprovider`, `--basetemp=.tmp/vsplit/bt`). 126 failed/error node lines in total; each was compared with the PM-provided CI base-failure list (`ci-base-failures-39b9f2f8.txt`, failures on the base commit). 118 are on that list (class d: `test_concept_qualification` 25, `test_claude_ledger_recheck` 10, `test_fix282_*`, `test_correction_gate`, `test_generation_correction_adapter`, `test_claude_arm_config`, `test_b3_cluster_smoke::test_qualification_settings_overrides...`, and the rest). Eight nodes were not on it (5 fixed here, 3 environment):
- `test_b3_best_effort[...vision.request_timeout_seconds-90.0-60.0]`: class b. The helper lowers `vision.request_timeout_seconds` and `verification.timeout_seconds` to 90 but not `count_verification.local_vlm.timeout_seconds` (120, now refused by the `<= vision` ceiling). Fix: the helper lowers it too; the rule is unchanged.
- `test_demo_overlay_655::test_the_committed_8gb_profile_bytes_are_unchanged[r3-gen-8gb, r3-gen-8gb-correction]`: class a. The old sha256 pins equal the HEAD bytes (`git show HEAD:... | sha256sum`), and `git diff --numstat` is `4 0` for each, the added block only. Re-pinned: `f5cf2075... -> 1461731c...`, `702f4239... -> 0f433159...`.
- `test_h200_profile::test_the_registered_2b_vlm_stays_selectable_by_configuration_only`: class b. The helper switches the VLM identity to 2B but not the count block's `local_vlm.model_id`. Fix: the helper sets it too.
- `test_vast_remote_session::test_the_rendered_profile_is_accepted_by_the_runtime_settings_loader`: missed sibling consumer in source, the same class as `vast_host.py`. `vast_remote.render_local_profile` rewrote only `verification.model_id`; it now also rewrites `count_verification.local_vlm.model_id` (one `_replace_block_values` call). Sweep: `grep '\nverification:'` finds only these two renderers.
- `test_b3_cluster_smoke::test_native_child_log_redacts...[False/True]` and `test_descendant_failure_survives_gateway_catch_and_thread` (3 nodes, not on the base list): environment, not this change. The child program asserts `image_correction.__file__` is the worktree `src`, but the shared `.venv` resolves `image_correction` to the root checkout (a worktree effect; not verified in a root checkout, so `not_run` there). The tests do not touch `count_verification`.

Re-run of the 5 touched files after these fixes (`test_b3_best_effort`, `test_demo_overlay_655`, `test_h200_profile`, `test_vast_remote_session`, `test_vast_remote`): 599 passed, 2 skipped. Ruff check, `ruff format --check` (`4 files already formatted`) and mypy on `vast_remote.py` clean. Mutants: 7 of 7 killed (M5-M11); the `vast_remote` change has no separate mutant, because the failing test above is its reproduction (it fails exactly without the new call).

Migration count: 12 tracked profiles, each `+4 / -0` lines by `git diff --numstat` (dev, linux-h200, r3-gen-8gb, r3-gen-8gb-correction, sglang-qwen-image, klein-9b, klein, r1-c06, r1-gemini-planner, r1-private-flux, r1-white-mug, services/correction), plus 2 overlays (`gemini-edit-vlm.example.yaml`, `vast-arm-relative-unverified.yaml`) set to `local_vlm: null`.

`not_run`: the 3 `test_b3_cluster_smoke` environment nodes in a root checkout (cannot run here); the full suite (worktrees never run it; the Ubuntu CI is canonical); `changed_module_importers` ran as the 164-file set above.

## Status at the stop (round 1; step budget of 100 tool calls exceeded; handed back unfinished)

Done: `count_verification.local_vlm` block, shared identity helper, client deadline plumbing, counter context, 13 tracked profiles plus the two overlays migrated, `configs/README.md` and `docs/verification.md` updated, new `tests/unit/test_count_local_vlm.py` (45 passed, 1 skipped: pre-mortem 1-6 and the Hypothesis presence property), `config_effect_allowlist.py` row for the identity-only keys. `ruff check src tests` clean, `ruff format --check src tests`: `1702 files already formatted`, mypy on the 5 changed src modules: `Success: no issues found in 5 source files`.

Open (last focused run over the 25 files that failed at first, plus the new file: 169 failed, 2483 passed, 2 skipped):
- Digest re-pins not done (about 100 failures): `test_auto_reference_off_golden.py` (9 current pins and the "alone moved" tables built from them), `test_repin_638.py` (26), `test_vlm_provider_neutral.py` (11, pinned compositions), `test_vast_flow_profile.py` (about 30, probably a render/overlay path that needs `local_vlm` handled by the vast arm overlays; not diagnosed), `test_claude_arm_config.py`, `test_edit_window_profiles.py` (2), `test_attest_listing_paths.py`, `test_attestation_listing_resolve.py` (2).
- Not diagnosed: `test_concept_qualification.py` (about 25, likely the local-translator identity or the CLI composition using the verification block), `test_vlm_gaps_1b_concept_composition.py` (2) and `test_vlm_gaps_1b_cloud_route.py` (3, tests that still expect the verification VLM identity), `test_count_routes.py` (3), `test_method_comparison.py`, `test_relative_count_method.py`, `test_sam_count_route.py`, `test_r3_gen_8gb_profile.py` (1 each).
- Mutants 5-10: `not_run`. Test sets `test_evidence_hash_scopes`, `test_json_depth`, `changed_module_importers`: `not_run`.
- The 4 untracked `configs/evaluation/demo655-*.local.yaml` need `local_vlm: {provider_id: local, model_id: qwen35-2b, timeout_seconds: 120.0}` under `count_verification` (the PM edits them).

## AUTO PROGRESS 2026-11-22T17:04:23+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-verifier-split`
  - `M configs/README.md`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein-9b.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/overlays/gemini-edit-vlm.example.yaml`
  - `M configs/overlays/vast-arm-relative-unverified.yaml`
  - `M configs/r1-c06-three-route-evaluation.example.yaml`
  - `M configs/r1-gemini-planner-e2e.example.yaml`
  - `M configs/r1-private-flux-evaluation.example.yaml`
  - `M configs/r1-white-mug-e2e.example.yaml`
  - `... 30 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/count_source_counter.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/count_route_reading.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/count_qualification.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/concept_provider_clients.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/configs/overlays/gemini-edit-vlm.example.yaml`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/prompts/README.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/configs/README.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_vlm_gaps_1b_concept_composition.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/vsplit/run_mutants.py`
- last assistant text: Still waiting on the run.
