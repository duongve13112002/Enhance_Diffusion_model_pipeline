> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-WIRE a1 review (Claude Opus 5.5, opus-qa-high, single pass)

- Scope: worktree `r3-gen-wire`, commit `402a6b7` against `7686879`; brief `.tmp/codex-prompts/r3-gen-wire-a1-review-opus.md`. Agent review under user delegation; read-only on source.
- **Verdict: FAIL.** One P1 regression (F1) and one P2 evidence-scope claim defect (F2). The rest of the wire contract, batching, client and configuration work is sound and well tested.

## Findings

| ID | Sev | file:line | Bug class | Exact input / probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P1 | `images_edit_qualification.py:1247` (`_INFO_OPTIONAL_KEYS`), `:2024-2029`; key added at `editor_service.py:1673-1678` | Additive response field vs closed consumer allowlist (protocol) | `probe_info.py`: Qwen listener (`_qwen_capabilities`, `Settings("none", ("seed",))`) with the committed block `ReferenceGenerationListenerSettings(enabled=False, max_reference_images=10)`, GET `/v1/service-info`, pass to `project_service_info` | Base: `accepted`. Head without block: `accepted`. Head with the committed disabled block: `refused: service-info document is invalid`. Expected: unchanged edit behaviour without `canvas`. Wrong outcome: every committed Qwen listener (`dev.yaml` `qwen-image`, `qwen-image-2048`; `qwen-image-2-1.example.yaml`) now fails `fetch_service_info` -> `wp8_live_process.py:494` raises `OWNED_SERVICE_UNVERIFIED` (live E2E cannot verify its owned editor) and the served Images Edit qualifier (`images_edit_qualification.py:3641`) refuses. Fail-closed, but it blocks the 8 GB Qwen edit qualification and live runs on committed profiles. | Add `reference_generation` to `_INFO_OPTIONAL_KEYS` with a typed `_info_exact` projection (capability literal, `enabled` bool, `path == IMAGES_EDIT_PATH`, `declared_extension == {"canvas": "none"}`, `max_reference_images` int 1..10, `generation_mode` in the fixed mode set), plus a tracked test that `project_service_info` accepts a listener carrying the committed block. | reproduced |
| F2 | P2 | `tasks/R3_GEN_WIRE_TASK.md:91-97` (requalification list); root causes `flux2_editor.py:162-165,302-306`, `config.py` edits, `image_generation.implementation_files()` closure | Incomplete evidence-scope sweep; `implementation_*` digests outside the `*IMPLEMENTATION_FILES` constants | Computed in base and head copies: `image_generation.implementation_digest()` `dfd1d092…` -> `9b47e47d…` (198 -> 199 files); `flux2_smoke._implementation_sha256()` `e38ce35e…` -> `742f2aeb…`; `gemini_smoke._implementation_sha256()` `fb5f334c…` -> `2fc0a59d…`; `embedding_live_smoke._implementation_sha256()` `38054611…` -> `a759d064…`; `editor_smoke` (SDXL) unchanged `657ee408…` | The list omits: (1) text-generation evidence (`require_generation_evidence`, `image_generation.py:674`) of every Qwen/FLUX `images_generations` route and FLUX global-edit evidence (`flux2_operations.py:114`); (2) the FLUX native-mask base report, which the task file explicitly calls "Not touched" (it is stale because `flux2_editor.py` changed); its staleness cascades to `flux2_private_http.py:917`, `flux2_service_concurrency_smoke.py:243,355`, `images_edit_qualification.py:3170`, `private_flux_evaluation.py:197`; (3) Gemini editor smoke and embedding live smoke (`config.py`). Wrong outcome: the PM schedules no GPU requalification for these and the handoff asserts a false "Not touched"; at runtime the reports fail closed ("FLUX report is stale", `generation_evidence_invalid`). | Correct the list (PM can do it at integration). Cheaper alternative for the FLUX base scope: keep `flux2_editor.py` untouched by moving the cap and its validation into `Flux2ImageBackend` (or a derived argument), so the native-mask base report stays current and no GPU base requalification is needed. | reproduced |
| F3 | P3 | `editor_service.py:1780-1783` | Untested qualification gate | Mutant M2 (`if False and evidence is not None ...`), focused `test_reference_generation.py -k listener` | 22 passed (mutant survived). Expected a test where qualified generation evidence lacks a sent field and the canvas route returns `runtime_field_unsupported`. Current code is correct. | Add one listener test with recorded evidence whose `supported_fields` omits `seed`. | reproduced |
| F4 | P3 | `reference_generation.py:258-269`, `flux2_image_backend.py:146-150`, `qwen21_editor.py:1316-1320`; task file pre-mortem row WIRE-CON-02 | Pre-mortem deviation not recorded (resource budget) | Pre-mortem CON-02 invariant: total reference pixels <= a configured budget. Code bounds per image (`max_image_pixels`, `source_max_pixels`) and count only. | The mapping table marks CON-02 covered by per-image tests. The real bound is count x per-image cap (Klein area-caps each image to 1024*1024, `pipeline_flux2_klein.py:774-775`; Qwen resizes to `condition_resolution`). OOM fails closed in the transient child. No wrong result while the capability is disabled. | Record it as a justified deviation, or add a configured total budget before enabling on 8 GB. | reasoned |
| F5 | P3 | `reference_generation.py:132-133` (`le=32_768`), `:299` (`"/v1/images/edits"`), `editor_service.py:1829` (`"none"`) | Unclassified or duplicated literal (config audit) | Literal scan of the diff | `32_768` has no audit row. The path and `"none"` duplicate `IMAGES_EDIT_PATH` and `CANVAS_NONE`. | Classify `32_768` as a protocol-bound parser bound, and use the named constants. | reasoned |

Sibling sweep (F1): `set(info)` and service-info consumers in `src`. Only `images_edit_qualification.project_service_info` is closed, and it is used by `fetch_service_info` (qualifier and `wp8_live_process`). `flux2_private_http` reads service-info loosely. The `global_edit` key that FLUX listeners with `flux_global_edit` emit is already refused in base (pre-existing; see residual R1). Sibling sweep (F2): every `implementation_*`, `_IMPLEMENTATION_FILES` and `asdict(config)` digest in `src`. Whole-package digests (`reviewed_placement.placement_implementation_sha256`, `wp8_evaluation.implementation_closure`) change on any edit by design. `flux2_reference_smoke` (evaluation only) also hashes `flux2_editor.py`.

## Notes (non-blocking)

- **FLUX ceiling 4 (PM decision pending):** a primary source is already in the repo notes. N018 line 28 cites the BFL Klein guide ("up to four reference images"), and N072 (BFL API skills guide) says Klein supports up to four references. The installed Diffusers `pipeline_flux2_klein.py:766-782` has no count cap, only a per-image area cap of 1024*1024. With no canvas, all four positions are references. The code comment (qualified edit route, SOURCE plus three) and the task file (vLLM-Omni) give different reasons. Suggest classifying it as `artifact-bound` and citing the BFL guide through N018 and N072, instead of "safety-bound, provisional".
- Reference requests never share a batch, so one worker serializes them. The advertisement does not report this capacity (CLAUDE.md section 8: report real capacity). Suggest adding `worker_count` capacity and "per-request n only" to the `reference_generation` advertisement.
- The Configuration impact row names a client key `qualified` that does not exist (`enabled` is the flag). The Research table gives no Diffusers version (path only). The `test_auto_reference_off_golden.py` docstring says only four profiles carry the blocks; seven do, and four are pinned.
- On listeners that cannot have the capability (SDXL), a request carrying `canvas` now gets 503 `reference_generation_disabled` instead of 400 `unsupported_field`. This is intended per the code comment; 400 may be more accurate for listeners that can never enable it.
- Enhanced-prompt provenance: `ReferenceGenerationClient` accepts no `enhanced_prompt` (wave 2 wiring must bind it, R-232).
- `test_json_depth::test_closed_capability_inventory` fails on head: 7 rows missing from the fixture and 2 stale, none in `reference_generation.py`. The author reports the same failure on base; I did not run base myself.

## Residuals (pre-existing, not counted against this attempt)

- R1: FLUX listeners with `flux_global_edit` emit `global_edit` in service-info, which `project_service_info` already refuses in base (`probe`: base FLUX service-info refused). This is the same class as F1, so fix both in one change.

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| `canvas=none` only on `/v1/images/edits`, only when enabled | Read route `editor_service.py:1808-1833`, `/v1/edit` reader, generations JSON route; tests `test_listener_disabled_*` | clean |
| `image[]` order to pipeline `image=` | Real openai 3.13.0 SDK multipart (MockTransport) -> real parser -> builder (`probe_sdk.py`): fields exact, order preserved, positions 1..3, roles all `reference`; backend list tests | clean |
| No SOURCE semantics, mask refused, `size` required, over-limit refused (4 layers) | Code read: parser, builder, service, backend, client; tests | clean |
| Multipart allowlist (unknown, duplicates, path tricks, mixed names, truncation) | Parser unchanged except `canvas`; tests; explore-profile property run | clean |
| Unchanged edit and text generation without `canvas` | Differential probe, base vs head (fresh FLUX listener per case): global edit (pipeline args, seeds, output bytes), over-limit, `n`, size mismatch, unknown field, masked edit, text generation, capabilities, service-info, Qwen edit with 2 references (received EditRequest descriptors). Identical except pid and timing; with the committed block, service-info gains `reference_generation`. Projection probe: `edit_evidence_projection`, `global_edit_listener_projection`, `generation_listener_digest` and client `deployment()` are identical for all committed profiles | clean, except the F1 consumer |
| Batching isolation, seeds and `n`, slot release, one heavy model | Code read (`reference_generate`, `_process_batch`, adapter `_validate_items`, worker child); tests | clean |
| Client bytes, order, identity, receipt binding, unqualified external | Code read; mutant M3 killed; SDK probe | clean |
| Evidence scopes and requalification | Sweep of all digest definitions plus a base/head digest probe | F2 |
| Profile digest recomputation | Diff shows only block additions; golden test passes on head | clean (legitimate) |
| Config: strict blocks, disabled in profiles, override and refusal tests | Schema read; profile diffs; tests pass | clean except F5 |
| `QWEN21_MAX_CONDITION_IMAGES=10` | Comment cites the model card; N018/N027 | clean |
| `FLUX2_MAX_CONDITION_IMAGES=4` | Notes and installed Diffusers | Note above |
| `tests/conftest.py` precision list | Read fixture: same in-process ownership simulation as sibling FLUX/Qwen double files | clean |
| Import cycles | Fresh-interpreter import of 16 changed or affected modules | clean |
| Secrets, path containment, lifecycle cleanup | Credential via existing loader; no new paths; transient child unload in `finally` | clean |
| Tests and pre-mortem | Mapping read against the catalogue; mutants | F3, F4 |

## Mutants (copied allowlist trees, focused tests, `-n 2`, slot limiter)

| ID | Mutation | Tests | Result |
|---|---|---|---|
| M1 | `config.py` `edit_evidence_projection` stops excluding `reference_generation` | reference_generation, image_generation_followup, auto_reference_off_golden, flux2_generation | killed (`test_edit_projection_preserves_all_shared_and_edit_fields`) |
| M2 | Canvas route skips the evidence supported-field gate | `test_reference_generation.py -k listener` | **survived** (F3) |
| M3 | Client `_verify_receipt` returns early | `test_reference_generation.py -k client` | killed (`test_client_refuses_a_receipt_bound_to_different_reference_order`) |

## Commands (all through `.tmp/pm-scripts/test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_*` removed, import origin asserted)

- Delta tests (worktree `src`): `pytest tests/unit/test_reference_generation.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_auto_reference_off_golden.py tests/unit/test_image_generation_followup.py tests/unit/test_image_generation.py::test_client_optional_fields_are_exactly_the_documented_ones tests/unit/test_json_depth.py -n 2`: 503 passed, 1 failed (`test_closed_capability_inventory`, pre-existing, see Notes).
- `pytest tests/unit/test_reference_generation.py -k property --hypothesis-profile=explore`: 2 passed.
- Probes (copied trees from `git archive`): differential edit and generation probe (appended to a copied `test_flux2_generation.py`), `probe_info.py`, `probe_sdk.py`, `probe_proj.py`, digest probe, import-order probe.

## not_run

- `ruff`, `mypy`: no concrete suspicion (decision 111).
- Full suite: worktrees never run it.
- The author's 11 mutants: not replayed (targets unchanged since).
- Live GPU, external SGLang and vLLM-Omni runtimes: no hardware or authorization; nothing in this attempt is live evidence.
- The `external-sglang-qwen-image-2-1.example.yaml` projection: the profile does not load standalone in either tree (it is covered by the author's `test_example_profiles_declare_the_client_block`).
