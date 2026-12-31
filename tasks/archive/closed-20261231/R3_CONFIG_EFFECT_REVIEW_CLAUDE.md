> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CONFIG-EFFECT review (opus-config-effect-rev, Claude Opus 5.5, effort high)

Scope: `git diff e2e4edad HEAD -- tests/support tests/unit/test_config_key_effect.py tests/unit/test_config_effect_scan.py docs/note/R3-config-effect-findings.md tasks/R3_CONFIG_EFFECT_TASK.md` at `9e4ad5ad` (decision 337(1); CLAUDE.md section 5; R-255). Read-only review; probes ran under `.tmp/rev/` (deleted).

## Step 0

**Unknowns (ranked):**
1. Does the `hop` rule really require the destination to be read at runtime, or does a non-runtime destination site (evidence, config-internal, tool) or a hop into an own attribute / a non-settings class leak through?
2. Does `config-internal` or `derivation` hide reads by settings methods that runtime never uses (or count a chain deeper than one hop)?
3. Can `defining_class` + `known_attributes` produce a name-only match (untyped local merged with a typed one; flow-insensitive `isinstance` union; `_bind` merge across branches)?
4. Is `dead`/evidence detection sound (reads only in logging, labels, `__repr__`, info endpoints)?
5. Are all loader roots enumerated, and does an unparsable module fail closed?

**Failure modes probed:** reads in logging/labels/`__repr__`; hop into a field read only by evidence or tools; tool/qualification modules outside `TOOL_MODULES`; `Any`-typed consumers; derivation without a live consumer; unenumerated `model_validate` roots; exemptions hiding a decision-315 choice; determinism.

**Plan / finish line:** run the two test files once; dump verdicts once; sample and trace keys; spot-check defects and category rows; targeted probes; at most 3 mutants on a scratch copy; this file holds findings with reproductions, coverage table and verdict; `.tmp/rev/` removed.

## Findings

### F1 (P2) Tool, probe and qualification reads count as runtime; a disconnected consumer stays green

- **Bug class:** tool reads counted as runtime (the `qwen_smoke` instance was fixed, not the class).
- **Where:** `tests/support/config_effect_allowlist.py` `TOOL_MODULES` (lists the 11 `*_smoke` modules only); no guard test for new tool modules (`tests/unit/test_config_key_effect.py:415` only checks listed rows). The scanner docstring itself defines a tool as "smoke, probe or qualification tool".
- **Missing modules:** `b3_cluster_smoke`, `gemini_multimodal_protocol_probe`, `gemini_planner_protocol_probe`, `images_edit_qualification`, `images_edit_capacity_one_qualification`, `flux2_global_edit_qualification`, `qwen21_qualification`, `sam3_parity`, `method_comparison` (report labels, `method_comparison.py:185-205`).
- **Reproduction 1 (probe):** monkeypatch `allow.TOOL_MODULES` to add the modules above, then rerun `analysis.__wrapped__()`. These keys flip from effective to ignored and are not explained:
  - `RuntimeSettings.service_profile`
  - `ManagedImagesEditSettings.mask_encoding` and `extension_fields`
  - `AgreementCountRouteSettings.members`
  - `CountVerificationSettings.agreement`
  
  Their real consumers are invisible to the scan: `images_edit_endpoint.py:143` takes `from_settings(settings: Any)`, and `CountVerificationSettings.counters()` (`config.py:6056`, called at `correction_production.py:625` and `candidate_coordinator.py:1992`) is not a `DERIVATIONS` row.
- **Reproduction 2 (mutant M1, scratch copy):** change `managed_service_server.py:346` `images_edit=getattr(local, "images_edit", None)` to `images_edit=None`, which disconnects the whole Images Edit listener configuration. Then run `pytest tests/unit/test_config_key_effect.py -k "explained or stale"` via `test_slot.py`.
  - **Observed:** `3 passed` (mutant survives).
  - **Expected:** `mask_encoding`/`extension_fields` reported as unexplained ignored keys.
- **Impact:** decision-315 keys can stop having any effect while the ratchet stays green. Every key whose only visible readers are qualification or smoke drivers is falsely effective. The random sample hit one, `ManagedServiceApiSettings.capability_evidence_path`, whose first two sites are `b3_cluster_smoke.py:1637,1640` and whose other sites are qualification modules.
- **Minimal fix:**
  1. Add the modules to `TOOL_MODULES`.
  2. Add a guard test that every `src/image_correction/*_{smoke,probe,qualification,parity}.py` module is either listed or explicitly reviewed as runtime.
  3. Add `CONSUMER_MAPPINGS` rows for the `Any`-typed consumers (`images_edit_endpoint.from_settings`, `vlm_gateway._forward` for `max_response_bytes`, whose only typed read is the `service_info` report at `vlm_gateway.py:258`).
  4. Add a `DERIVATIONS` row for `counters()`.
  5. Re-run and classify the flips.

### F2 (P2) The `resolve_runtime_settings` derivation bypasses the one-hop rule

- **Bug class:** a blanket derivation stands in for a chain deeper than one hop.
- **Where:** `DERIVATIONS` row for `config.resolve_runtime_settings`, evaluated at `tests/support/config_effect_scan.py:1256-1300`. A key read inside a live derivation is effective without any check that the value it produces (`components[...]` / `component_paths[...]`, `config.py` ~10198-10470) is read by runtime.
- **Reproduction (probe):** list the keys whose only non-validator site is in `resolve_runtime_settings` (25 keys), then grep each produced component name.
  - `VlmDiagnosticSettings.evidence_directory` and `call_ledger_path` become `components["vlm_diagnostic_evidence"]` and `["vlm_diagnostic_call_ledger"]`. Their only reader is `scripts/wp9_gemini_diagnostic.py:558-567`, a tool; `DiagnosticEvidenceWriter` (`vlm_diagnostic.py:819`) is constructed only in tests.
  - `LocalEditorSettings.text_encoder_artifact_manifest_path` becomes `editor_text_encoder_artifact_manifest` and `editor_route:{id}:text_encoder_manifest`. There is no reader in `src`, `scripts` or `tools`. Its other sites are validators and the listener digest (evidence). The served bundle uses `QwenImageRouteSettings.text_encoder_artifact_manifest_path` instead (`editor_service.py:1503-1526`).
- **Observed vs expected:**
  - **Observed:** all three are `effective via derivation`.
  - **Expected:** the two diagnostic keys `consumed-by-tool`; the text-encoder key a known defect (ignored, deployment path).
- **Impact:** a concrete decision-315 path key with no runtime effect passes the ratchet (P2 per brief).
- **Sibling (P3):** `VlmDiagnosticSettings.ledger_busy_timeout_ms` is categorized as never read, but `scripts/wp9_gemini_diagnostic.py` reads it, so it belongs in `consumed-by-tool`.
- **Minimal fix:**
  1. Replace the blanket row with per-component mapping rows naming the runtime reader of each component (or track `components[...]` string keys as a hop destination).
  2. Reclassify the three keys above.

### F3 (P2) Loader roots are not enumerated: validated, ignored and single-value-pinned keys escape the ratchet

- **Bug class:** unenumerated loader roots (incomplete coverage).
- **Where:** `EXTRA_ROOTS` in `config_effect_allowlist.py`. No test enumerates `model_validate` / loader roots.
  - It lists `SweepSettings`, but the real loader validates `SweepProfile` (`sam_count_sweep_profile.py:229-240,290`), so these are never scanned:
    - `SweepProfile.schema_id`
    - `InputSettings`
    - `DumpSettings`: `output`, `dtype`, `device`, `gpu_ids`, `floor_threshold`
    - `VariantSettings`
  - `wp8_contracts.WP8Settings` (loaded by `parse_wp8_settings`, `wp8_contracts.py:656,872`; called at `wp8_evaluation.py:1600,2043`) is neither scanned nor in `SKIPPED_ROOTS`.
- **Reproduction (probe):** add `("sweep_profile", "image_correction.sam_count_sweep_profile", "SweepProfile")` and `("wp8", "image_correction.wp8_contracts", "WP8Settings")` to `allow.EXTRA_ROOTS` and rerun the fixture.
  - **Observed:** 15 unexplained keys, including:
    - `wp8_contracts.ResourceSettings.max_resident_heavy_models: Literal[1]` (`wp8_contracts.py:468`, no read)
    - `GenerationSettings.quality_generations_per_row: Literal[1]` and `images_edit_retries: Literal[0]` (`:501-502`, no read)
    - `PathSettings.run_root`/`scratch_root` (internal only)
    - `SweepProfile.schema_id`, `WP8Settings.schema_version` (no read)
    - `InputSettings.count_set`/`runtime_profile`, `ScorerIdentity.host`/`role` (validator only)
    - `contracts.CorrectionPolicy.reference_asset_paste`/`generated_region_reinsert`/`max_reference_images`
    - `GenerationCorrectionSettings.max_reference_images`
  - **Expected:** each of these is effective or has a reviewed row; the source-clamped caps are known defects under decision 315.
- **Impact:** decision-315 clamps (a residency cap and a retry count pinned by single-value `Literal`) and ignored keys pass undetected.
- **Minimal fix:**
  1. Replace `SweepSettings` with `SweepProfile` and add `WP8Settings` (or skip it with a reason).
  2. Add a test that discovers every `BaseModel` subclass reached by a `model_validate`/`parse_*` loader in `src` and requires it to be a root, a descendant or a `SKIPPED_ROOTS` row.
  3. Rerun the pin test with the new roots; it was not run with them here.
- **`CuratorImportProfile` skip:** honest and documented as follow-up (`docs/note/R3-config-effect-findings.md:32`), but it leaves a whole profile unratcheted. Acceptable only if the follow-up is scheduled (PM).

### F4 (P3) Evidence-only reads outside the name regex count as runtime

- **Where:** the evidence classification is by function name only (`identity|evidence|digest|...`).
  - `VlmDiagnosticSettings.data_boundary` is effective only via `GeminiDiagnosticStageClient._labels` (`vlm_diagnostic.py:1116`, evidence labels).
  - `OpenAIImagesEditorSettings.protocol` hops into a field read only in `__repr__` (`openai_images_editor.py:963`).
  - `vlm_gateway.service_info` and `cli._correction_retention_plan` are report reads.
- **Wrong verdict today:** none. Both pins have `PINS` rows and the protocol field is a marker. The class stays open for future keys.
- **Fix:** add `_labels`, `__repr__`, `service_info`/`describe` to the evidence classification, or list them as tool or evidence functions.

### F5 (P3) Heterogeneous tuple returns collapse element types

- **Where:** `annotation_type` merges tuple element types (`_SEQUENCE_NAMES`). `images_edit_qualification.py:670` `binding, local = select_served_binding(...)` records `binding.service_api_key_file` as a `LocalEditorSettings` read.
- **Name-collision class:** 0 verdict flips today (probe that types tuple elements positionally).
- **Fix:** type fixed-length `tuple[A, B]` positionally.

### F6 (P3) Validation-gate refusal proof is a token match

- **Where:** `test_config_key_effect.py:279-307` only requires "raises" and the field name in the cited test's source.
  - The row for `LocalEditorSettings.allow_remote_endpoint` cites `test_qwen_client.py::test_remote_endpoint_requires_explicit_authorization_and_https` (`:136-144`). That test calls `validate_base_url` directly and never touches `LocalEditorSettings`.
  - The `RuntimeSettings.gemini` row's token "gemini" is trivially present.
- **Wrong verdict today:** none (the validator at `config.py:2779` does refuse).
- **Fix:** require the cited test to name the owner class (or the validator).

### F7 (P3) Scan unit tests miss two core rules (reviewer mutants)

- **M2:** in `config_effect_scan.py:1279`, accept a hop destination with any non-validator site (`dest.kind != "validator"`).
  - `test_config_effect_scan.py`: 20 passed (survived).
  - The ratchet killed it: 7+ stale rows, e.g. `DinoSettings.modalities now effective via hop`.
  - Gap: `_hop_sources("pass")` gives the destination no site at all. No test has a destination read only by an evidence, tool or config-internal site.
- **M3:** remove the bare-expression dead rule (`config_effect_scan.py:1094` changed to `if False:`).
  - Survived both the scan unit tests (20 passed) and the ratchet (3 passed).
  - Only the unused-assignment form is tested (`test_value_assigned_and_never_used_is_dead`).
- **Fix:** add synthetic tests for both rules.

### F8 (P3) CI cost above the Step-0 target

- The full fixture scan takes about 25-30 s on this machine; through `test_slot.py` on the scratch copy it took 64-79 s for `-k "explained or stale"`.
- The task's Step 0 targeted under 15 s.
- Nonblocking. Consider caching the parsed index per session (already a module fixture) or narrowing `rglob`.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| False "effective": name collisions | clean (P3 F5) | `multi.py` probe: 4 multi-receiver-only keys, 2 legitimate discriminated `kind`, 2 effective elsewhere; unit test `test_name_collision...` |
| False "effective": tool/qualification reads | **P2 F1** | probe + surviving mutant M1 |
| False "effective": derivation depth | **P2 F2** | component grep |
| False "effective": logging/labels/repr | P3 F4 | `vlm_diagnostic.py:1116`, `openai_images_editor.py:963` |
| False "effective": `getattr` string / `model_dump` | clean | unit tests `test_getattr_wrapper_*`; bulk-copy is one hop per shared field (`test_bulk_copy...`) |
| Random sample (12 keys, seed 337), 5 traced | 4 correct, 1 F1 instance | `GenerationCorrectionSettings.mode` (`generation_correction.py:104`), `VisionSettings.tls_ca_bundle_file` (`qwen_client.py:1331-1334`), `KnowledgeApiSettings.server_backlog` (`knowledge_server.py:348` uvicorn backlog), `RuntimeSettings.verification` (`visual_composition.py:795+`) correct; `ManagedServiceApiSettings.capability_evidence_path` only through smoke/qualification drivers (F1) |
| Known defects (79) spot-check | clean | `ExecutionSettings.save_artifacts` (destination read only in `correction_runtime.py:214` refusal), `KnowledgeIndexSettings.fusion_algorithm` (`Literal` copied into threshold identity), `DinoSettings.modalities` (hop into `DinoService.settings`, unread) are true defects |
| Categories: evidence-identity, validation-gate, schema-pinned, consumed-by-tool | clean (P3 F6, F2 sibling) | `VlmProviderDescriptor` checked by `require_supported` (`vlm_selection.py:127-167`); `GeminiSettings.approved_models` allowlist refusal; pins cite decisions; no exemption hides a 315 choice in the scanned roots |
| Coverage: loader roots | **P2 F3** | `addroots.py` probe: 15 unexplained |
| Coverage: nested, discriminated unions | clean | `enumerate_keys` walks unions; `kind` keys resolved |
| Coverage: future keys | ratchet works for scanned roots; fails open for new roots and tool modules (F1, F3) | |
| Validator-not-a-read, smoke reads excluded, one hop, no name-only | rules implemented; gaps F1, F2, F7 | code read `config_effect_scan.py:1040-1300` |
| Robustness: fail-closed | clean | `ast.parse` and `read_text(encoding="utf-8")` raise in the fixture; unresolved receivers are reported, never counted |
| Robustness: determinism Windows/Linux | clean (reasoned; Linux not run) | `sorted(rglob)`, `relative.as_posix()`, sorted verdict keys |
| CI cost | P3 F8 | timings above |
| Docs and task file | clean apart from the reclassifications in F2 and F3 | note and task tables match the verdict dump (1042/153/65/40/132) |

## Checks run

- Baseline: `test_config_key_effect.py` + `test_config_effect_scan.py` via `test_slot.py`: 36 passed in 25.88 s.
- Verdict dump reproduces the note's counts.
- Mutants on a scratch copy (`src`, `tests`, `prompts`, `configs`, `contracts`, `scripts` only; no links), run via `test_slot.py`:

  | Mutant | Unit tests | Ratchet |
  |---|---|---|
  | M1 | not run | survived |
  | M2 | survived | killed |
  | M3 | survived | survived |

**not_run:**
- `recall.py`: optional for a read-only reviewer.
- Full suite: worktree rule; CI is canonical.
- Ruff/mypy: no concrete suspicion.
- Linux timing and determinism: no Linux host; reasoned only.
- Hypothesis `explore`: the diff adds no property tests.
- Pin test with the extra roots of F3: out of the mutant budget; it is part of that fix.

**Process note:** one early probe was started as `python -` (a heredoc), which may have resolved to a non-project interpreter. It printed nothing and changed no state; every later command used the project `.venv` with `-B -I`.

## Verdict

**RETURN.** Three P2 false negatives each let a decision-315 ignored key pass:
- F1: tool and qualification reads count as runtime; proved by surviving mutant M1.
- F2: the blanket `resolve_runtime_settings` derivation counts reads with no runtime consumer, e.g. `LocalEditorSettings.text_encoder_artifact_manifest_path`.
- F3: the `SweepProfile` and `WP8Settings` roots are unscanned, hiding the `Literal[1]`/`Literal[0]` caps.

F4–F8 are nonblocking P3s. Fix the full list in one attempt; the re-review covers the delta only.

## Round 2 (delta re-review of `git diff 9e4ad5ad cfd7c2b4`, decision 112(4))

Scope: `config_effect_modules.py` (new), the scan, allowlist and test diffs, `test_config_effect_gates.py` (new), and the note/task deltas. Probes and mutants ran under `.tmp/rev2/` (deleted). The scratch copy also held `pyproject.toml`, which `_project_scripts` reads.

### Round-1 findings

| Finding | Status | Evidence |
|---|---|---|
| F1 (P2) | **fixed** | Replaying M1 (`managed_service_server.py:346` set to `images_edit=None`) now **fails** `test_every_key_is_effective_or_explained`, naming `config.LocalEditorSettings.images_edit`. Tool-named modules are never runtime (partition test). `images_edit_endpoint.from_settings` and `counters()` now have mapping/derivation rows whose consumer must be a runtime module. |
| F2 (P2) | **fixed** | The blanket derivation is gone (20 per-function rows; 17 `RESOLVED_ENTRIES` whose consumer must be runtime and must name the output and entry). `text_encoder_artifact_manifest_path` is now a known defect. `evidence_directory`, `call_ledger_path` and `ledger_busy_timeout_ms` are now `consumed-by-tool:scripts/wp9_gemini_diagnostic.py`. |
| F3 (P2) | **fixed** | `SweepProfile` and `WP8Settings` are roots. `discover_validated_classes` plus `test_every_validated_model_is_a_scanned_root_or_a_skipped_root` and `test_extra_roots_are_validated_by_a_discovered_loader` are in place. The WP8 `Literal[1]`/`Literal[0]` caps are known defects. |
| F6 (P3) | fixed | The gate test requires the cited test to name the owner class or validator. `test_config_effect_gates.py` drifts one key on a bound passing report, checks the undrifted profile loads, and asserts the refusal frame. |
| F7 (P3) | fixed | 9 new scan tests cover M2 (evidence, tool and own-validator destinations), M3 (bare expression), M4 and M5. |
| F8 (P3) | recorded | About 31 s for `test_config_key_effect.py` (task file). |
| F4, F5 (P3) | not addressed | Residual and nonblocking: evidence reads in `_labels`/`__repr__`; tuple element collapse. |

### Questions raised in the round-2 brief

**Is the evidence-module rule (`config_effect_scan.py:77-83,1070`) sound?** Yes. It can only demote a read to evidence, so it can never make a key falsely effective.
- 3 modules match: `auto_reference_evidence`, `images_edit_served_evidence` and `vlm_evidence`, all runtime.
- The keys it flipped (`ManagedServiceApiSettings.allow_remote_bind` and `proxy_headers_enabled`, `OpenAIImagesEditorSettings.allow_remote_endpoint`) became validation-gate rows with owner-class refusal tests. `proxy_headers_enabled` must equal `tls.mode == "proxy"` (`config.py:577`), so it is a consistency gate.
- Residual: a future behaviour module whose name contains `evidence` would force rows. The only guard against an evidence-identity row that hides a deployment choice is the token-mention test (P3, same class as F4).

**Is the reachability rule sound?**
- Entry points: `__main__` and 13 main-guard modules.
- Probe: also treating the diagnostic or ops entries `dino_diagnostics`, `vast_host` and `vast_remote_session` as tools flips **0** verdicts.
- Reviewer mutants, run on a scratch copy via `test_slot.py`, `-n 2`:
  - **R1:** let traversal pass through tool modules (`config_effect_modules.py:154,157`). **Killed** by the partition and unreachable-review tests.
  - **R2:** drop `qualification` from `TOOL_NAME_PATTERN`. **Killed** by the stale-row, consumer-mapping and gate tests.

**Spot-check of 5 new rows (random, seed 338, out of 223 new defect or tool rows).** All 5 are correct:

| Row | Category | Evidence |
|---|---|---|
| `LauncherSettings.service_lease_timeout_seconds` | tool | `b3_cluster_smoke` |
| `DumpSettings.dtype` | tool | `sam_count_dump.py:374,478,566` |
| `PhrasePolicy.kinds` | tool | `sam_count_sweep.py:295,465` |
| `VlmDiagnosticSettings.api_key_file` | tool | unreachable `vlm_diagnostic` |
| `VlmDiagnosticStageProviders.planner` | tool | read by name, diagnostic only |

The sixth sampled row, `SweepProfile.schema_id`, is a miscategorized known defect; see R2-2.

### New findings (all P3, nonblocking)

**R2-1: module-wide `SKIPPED_ROOTS` rows are fail-open for future roots.**
- `_RECORD_MODULES` (`config_effect_allowlist.py:88-135`) skips every validated class in 46 modules. These include runtime modules such as `image_generation`, `openai_images_editor`, `visual_composition`, `contracts` and `sam_count_route`.
- Today nothing is hidden. Probe: the unscanned classes these rows cover are records, apart from `gemini_reference_smoke.GeminiReferenceOptions` (smoke tool), `editor_contracts.TorchExecutionPrecision` (record), GPU samples and `WP8Rubric`. The profile model `image_generation.GenerationSettings` is scanned through the tree.
- Risk: a new profile model added to one of these modules would be skipped silently.
- Fix: use `module.Class` rows, keeping module-wide rows only for tool or record-only modules.

**R2-2: wire schema identifiers are classed as deployment-choice defects.**
- `SweepProfile.schema_id: Literal["sam-count-sweep-profile/1"]` (alias `schema`, `sam_count_sweep_profile.py:230`) and `WP8Settings.schema_version: Literal["r2-wp8-settings-v1"]` (`wp8_contracts.py:659`) are known defects with the reason "single-value Literal pin of a user or deployment choice".
- They are protocol-bound schema markers, so this is a false defect: noise in the follow-up, not a false negative.
- Fix: reclassify them as schema-pinned with a decision (the same PM question as the other markers).

**R2-3: the `PathSettings` mapping names the resolver itself as consumer.**
- The 7 `PathSettings.*_root` rows (`config_effect_allowlist.py:361-377`) are an F2-sibling the fix did not sweep.
- No wrong verdict: `_MANAGED_PATHS` (`config.py:10008-10016`) restricts each root to the one directory section 6 mandates (safety-bound), and `cache_root`/`temp_root` are read at `managed_service_server.py:518-519`.
- Fix: point the rows at the runtime readers.

### Coverage (delta)

| Dimension | Result |
|---|---|
| F1–F3 fixes | clean |
| Evidence-module rule | sound (demote-only) |
| Reachability rule | clean (R1, R2 killed; 0 flips) |
| Root discovery | clean today; R2-1 future gap |
| Resolved and derivation rows | clean; R2-3 |
| Gate proofs | clean |
| New rows (5 sampled) | clean; R2-2 |
| Counts | reproduce 1573 keys, 1206 effective (927 runtime, 174 hop, 45 derivation, 43 mapping, 17 resolved) |
| Regression in changed lines | none found |
| Delta tests | 72 passed in 32.21 s via `test_slot.py -n 2` (once) |

**not_run:**
- Full suite and Ruff/mypy: no concrete suspicion; CI is canonical.
- Linux run: no host.
- Hypothesis explore: the delta adds no property tests.
- Replay of M2/M3: superseded by the implementer's tracked tests.
- `recall.py`.

### Round-2 verdict

**ACCEPT.** All three P2 findings are fixed and verified (M1 now killed; R1 and R2 killed). R2-1 to R2-3 and the residual F4/F5 are nonblocking P3s for the follow-up.
