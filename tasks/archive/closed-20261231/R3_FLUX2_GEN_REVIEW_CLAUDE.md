> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FLUX2-GEN a1: independent high-risk review (Claude)

- **Reviewer:** Claude Opus 5.5 (Claude Code), first of two high-risk reviewers; agent review under user delegation, not a human review.
- **Candidate:** commit `c2305c0` against its parent `4b673bd` (N073/N074 on R3 integration `1173d30`), worktree `.tmp/worktrees/r3-flux2-gen`.
- **Inputs read:** brief `.tmp/codex-prompts/r3-flux2-gen-sol.md` (PM corrections 1-7), handoff `tasks/R3_FLUX2_GEN_TASK.md`, pre-mortem `.tmp/pm-input/flux2gen-premortem-gemini-20261009.md`, the full source/config/docs diff, affected callers (`qwen21_editor.py`, `qwen21_qualification.py`, `editor_process.py`, `editor_worker.py`, `managed_service_server.py`), installed Diffusers `pipeline_flux2_klein*.py` and installed WeeLLM builders.
- **Verdict: FAIL** (one P1, two P2; all reproduced or full-path reasoned).

## Findings

### F1 (P1, reproduced): Qwen-Image-2.1 edits never micro-batch any more

- **Where:** `src/image_correction/editor_service.py:423`
  `if reference_admitted or request.selected_mask_transport is MaskTransport.NONE: key = (key, object())`
- **Bug class:** operation discriminator by proxy attribute. "Unmasked" was used to mean "FLUX global edit", but every Qwen-Image-2.1 request is `MaskTransport.NONE` (`qwen21_editor.py:882`), so every Qwen edit now gets a unique scheduler key.
- **Reproduction:** probe `test_qwen_same_source_requests_micro_batch` (copied tests tree, labelled `RecordingBackend` double from `test_images_edit_endpoint.py`, `_qwen_capabilities(2)`, `_service(..., batch_window_seconds=0.5, references=2)`; two threads behind a barrier call `managed.edit` with two same-source, reference-free Qwen requests). Ran through `test_slot.py` with the canonical interpreter, once with `PYTHONPATH` on the candidate `src` and once on a `git archive c2305c0~1` copy:
  - parent: `Qwen batch sizes: [2] snapshot max_batch_size: 2`, 1 passed;
  - candidate: `Qwen batch sizes: [1, 1] snapshot max_batch_size: 1`, failed.
- **Expected:** compatible Qwen requests (same source and ordered references, `qwen21_editor.py:417-440`) share one call, as the `dev.yaml` `qwen-image` listener (`max_batch_size: 2`) and its service-concurrency evidence assume.
- **Wrong outcome:** silent serialisation of a qualified micro-batching route (CLAUDE.md s8). The mandatory Qwen requalification after this source change cannot pass: `qwen21_qualification.py:1524-1540` requires `BATCH_COUNT == 1`, both service IDs in one batch and `MAX_BATCH_SIZE == 2`; the HTTP report requires one observed batch of both callers (`qwen21_qualification.py:914`). No existing test covers Qwen batching through `EditorManagedService.edit`, so the handoff's "Qwen tests unchanged" did not detect it.
- **Sibling sweep:** `_validate_request` `instruction_only` (`editor_service.py:608`) keeps the old Qwen semantics (correct); `editor_process.py:1036` uses a backend-ID allowlist (correct); `Flux2ImageBackend` uses `selected_mask_transport` only inside the FLUX backend (correct); the Images Edit route's unmasked branch is F2(a).
- **Minimal fix:** isolate only the global operation: `if reference_admitted or (self.global_capabilities is not None and request.capabilities == self.global_capabilities)`. Add a tracked regression test that two concurrent same-source Qwen edits form one batch of two.

### F2 (P2, reproduced (a) / reasoned (b)): FLUX-only operation blocks are accepted where they have the wrong consumer or none

- **Bug class:** configuration field accepted without binding it to the listener that consumes it (ignored or misapplied setting; CLAUDE.md s5 gate).
- **(a) Qwen listener outage.** `config.py:1931-1935` only waives the key for non-FLUX listeners, and `config.py:2013-2018` refuses only non-disabled modes, so a Qwen listener accepts `flux_global_edit: {mode: disabled, ...}`. `managed_service_server.py:288` forwards it (the Qwen listeners declare `images_generations`), and `editor_service.py:1622-1627` then answers every unmasked Images Edit request with 503 `global_edit_disabled`. Every Qwen request is unmasked.
  - Probe `test_qwen_listener_accepts_flux_global_block`: `LocalEditorSettings.model_validate(dev qwen-image + FLUX global block)` passed.
  - Probe `test_qwen_images_edit_refused_when_flux_disabled_block_is_present`: `create_editor_app(qwen service, images_edit none, images_generations disabled, flux_global_edit disabled)` then a valid Qwen POST `/v1/images/edits` returned `503 {"code":"global_edit_disabled"}` (expected 200).
- **(b) Global block ignored on a FLUX listener.** `config.py:1936-1937` requires the `images_generations` key but accepts `null`. With `images_generations: null`, `guidance_scale: 1.0` and `flux_global_edit.mode: qualification`, validation passes (probe `test_flux_global_enabled_without_generation_block_is_accepted`: `accepted: images_generations= None global mode= qualification`). `managed_service_server.py:284-297` builds `generation_options`, including `flux_global_edit`, only when `images_generations` is not None. `create_editor_app` therefore gets `flux_global_edit=None`, and unmasked edits fall through to the native capability (400 `mask_required`). `service-info` omits `global_edit` and startup gives no setup error, so the configured operation is silently absent. (Reasoned through the full path above.)
- **Minimal fix:** refuse `flux_global_edit` in any mode unless `backend == flux2_klein_native_mask` and the listener is `managed_local`; refuse a non-disabled global block when `images_generations` is null (or pass `flux_global_edit` independently of generation settings in `serve_editor_service`); gate the 503 `global_edit_disabled` branch on the FLUX backend. Add tests for both shapes.

### F3 (P2, reproduced): global edit cannot be enabled on committed FLUX listeners without staling the native-mask evidence

- **Where:** `config.py:2019-2021` requires the shared listener `guidance_scale == 1.0` for any non-disabled global mode. The global operation has no guidance setting of its own (`flux2_image_backend.py` `edit_batch` uses `self.config.guidance_scale` and `self.config.inference_steps`). `dev.yaml` and the new H200 FLUX listener use `guidance_scale: 8.0`.
- **Reproduction:** probe `test_enabling_global_requires_native_guidance_change`:
  - dev FLUX listener with `flux_global_edit.mode: qualification` was refused with `Value error, distilled Klein global edit requires effective guidance 1.0`;
  - setting `guidance_scale: 1.0` validates, but `edit_evidence_projection()` changes (`{'guidance_scale': 8.0} != {'guidance_scale': 1.0}`). That projection is bound by native FLUX HTTP evidence (`flux2_private_http.py:663`) and served evidence (`images_edit_served_evidence.py:799`), and `flux2_smoke._config_sha256` hashes `asdict(Flux2BackendConfig)`, which includes `guidance_scale`.
- **Wrong outcome:** GEN-9/10 qualification of global edit on the 8 GB listener (correction 7: "enabling them ... must exercise the real code path") forces a change to the qualified native-mask route's bound configuration. The native route then refuses its evidence until it is requalified. This contradicts the operation note ("`images_generations` and `flux_global_edit` are explicit, independent policies") and decision 188a/R-004 (qualification gates only the capability being qualified). The note does not mention this coupling.
- **Context:** installed Diffusers ignores guidance above 1 for distilled Klein in both pipelines (`pipeline_flux2_klein.py:587-596`, `pipeline_flux2_klein_inpaint.py:798-807`). The native 8.0 is ineffective but evidence-bound (pre-existing residual).
- **Minimal fix:** give `FluxGlobalEditSettings` its own validated `guidance_scale` (distilled: exactly 1.0), and `inference_steps` if steps should also be independent. Use them in the global `edit_batch` and bind them in `global_edit_listener_projection`. Keep the shared native value out of the global gate. Add override and refusal tests.

## Non-blocking notes (P3, suspicions and nits)

1. **Test gaps shown by surviving reviewer mutants:**
   - M2: removing the per-request `check_global_evidence()` in the Images Edit route survived 4 focused tests. No test replaces or deletes the global record after startup and expects 503.
   - M3: removing the process-level effective-seed receipt check (`editor_process.py:653-659`) survived. `validate_for` checks only non-None seeds, so a worker result without `effective_seeds` is caught only by that check, and nothing tests it.
2. **Disabled FLUX listeners accept a legacy block.** With `images_generations.mode: disabled`, a FLUX listener accepts a Qwen-shaped `GenerationSettings` (all three FLUX keys absent) through the union. It is refused once enabled, so it is fail-closed. `test_generation_missing_key_refusal` covers only `qualification`.
3. **Generation client identity check skipped.** `RuntimeSettings.validate_managed_generation_binding` (`config.py:5593-5645`) no longer checks the client identity when the profile has no managed listener; it previously required the Qwen identity. Runtime result binding still fails closed.
4. **Global evidence failure takes down `service-info`.** It returns 503 for the whole listener (`editor_service.py:1496-1499`), which couples native-route discovery to the global record. Fail-closed, but an availability coupling.
5. **Global capacity is under-reported.** The global projection reports `capacity_one` and `max_concurrent_requests: 1`, while the shared admission lets one global edit run per worker slot. Conservative, not silent serialisation.
6. **Docs updated early.** README, `docs/editors.md`, the note, the note index, `implementation-notes.md` and `LESSONS_LEARNED.md` were updated in attempt 1, contrary to decision 113 ("docs once, at acceptance"). The note also omits the F3 coupling.
7. **Cleanup hazard.** The worktree keeps `.venv/Lib/site-packages`, a junction to the canonical `site-packages`, plus a root `.pytest_cache`. The PM must remove the junction without recursing.
8. **Regular `_load` dtype check is unverified on the pinned runtime.** It reads `transformer.dtype` and `text_encoder.dtype`. On WeeLLM-streamed components at `f9330d1` that is unverified and could false-refuse at GPU qualification (fail-closed).
9. **Literal instead of the named constant.** `config.py:2051` compares with `32` instead of `GEOMETRY_MULTIPLE`.

## WeeLLM pin claim (verified)

- The installed canonical `.venv/Lib/site-packages/weellm-0.1.0.dist-info/direct_url.json` records `commit_id: de0fa799329d24448fbdad65fcea57eaa6d653ba`.
- The source pins `WEELLM_REVISION = "f9330d1edf9c93424ba156b278245f153abd6cf7"` (`config.py:263-264`), and the profiles carry the same value.
- `_verify_weellm_provenance` (`flux2_editor.py:1031-1049`) refuses with `unsupported_runtime: WeeLLM revision is not approved` before any model work.
- **Meaning for 8 GB:** in the canonical environment no managed WeeLLM route can load, whether FLUX native, generation, global or Qwen. GEN-9/10 on 8 GB are blocked until the PM installs the approved `f9330d1` pin into the project `.venv` as a coordinated dependency change, and then verifies the regular-Klein construction path on that source. The handoff's research row says the `f9330d1` builder behaviour is only summary-derived; the installed `de0fa799` builder's `_is_edit_model` only affects Qwen2.5-VL encoders (`weebasepipeline.py:773-777`). Nothing was installed by this review.

## Coverage table

| Dimension | Result | How checked |
|---|---|---|
| Research evidence table | present, mostly accurate | Spot-checked the Klein signature (`pipeline_flux2_klein.py:616-637`) and distilled guidance (`:587-596`, inpaint `:798-807`) against the `_REGULAR_PARAMETERS` set; WeeLLM builders read raw |
| Correctness: generation path | clean | Read `flux2_image_backend.py`, `image_generation.py` and the `editor_process`/`editor_worker` generation paths; seeds, count, geometry, precision and encoder bound |
| Correctness: shared scheduler | **F1** | Probe on candidate and parent |
| Edge and failure paths | clean | Regular-load failure unloads (`BaseException`); output count/size/mode checks; deadline; OOM mapping; single-use child |
| Security and secrets | clean | Auth unchanged on new routes; evidence paths contained under `runs/` with a 1 MiB bound; no credential handling; `.secrets/` not opened |
| Evidence and identity binding | clean (two test gaps, notes 1 and 3) | Global record binds schema, gpu_live, identity, config, implementation and deployment; generation schema split from Qwen; advertisement only in `qualified` (M1 killed); Hypothesis `explore` (2000 + 6 examples) passed |
| Configuration audit and literals | **F2, F3**, notes 2 and 9 | Probes on `LocalEditorSettings`; audit rows reviewed; no hidden deployment literal found beyond note 9 |
| GPU/process lifecycle and residency | clean (CPU scope) | One pipeline per transient child; regular/inpaint chosen before load; `unload` in `finally`; lease released after unload (author test); no warm pool |
| Concurrency and capacity | **F1**, note 5 | Generation micro-batch test read; global isolation by unique key; capacity reporting |
| Windows/Linux neutrality | clean | No OS-specific code in the diff; device strings and paths neutral; Linux runtime `not_run` |
| Tests: pre-mortem table and Hypothesis | adequate, with gaps (note 1) | Catalogue mapped to tracked tests; property tests run under `explore`; 3 reviewer mutants (1 killed, 2 survived) |
| Docs | note 6 | Diff of README, `editors.md`, note, index, implementation notes and lessons |
| Scope (correction 1-7, 202e/h) | clean apart from F3 | Managed 9B returns a precise unsupported result; external 9B untouched; dev route order unchanged; H200 FLUX route evaluation-only and not in `ordered_service_ids` |

## Commands run (canonical interpreter through `test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP/basetemp under `.tmp/flux2-gen-review-claude/`)

- `git diff c2305c0~1 c2305c0`; `git archive c2305c0~1 src tests` into scratch (read-only for `.git`).
- Probe F1 on candidate and parent copies: candidate 1 failed (`[1, 1]`), parent 1 passed (`[2]`).
- Configuration probes (copied source; import origin printed as the copy): 2 failed as findings, 2 passed showing acceptance.
- `pytest test_flux2_generation.py::test_request_policy_property ::test_capability_without_qualification_never_advertised --hypothesis-profile=explore`: 2 passed (2000 and 6 examples).
- Mutant baseline: 6 focused tests passed. Mutants on the copied tree: M1 (advertise global in qualification mode) KILLED; M2 (drop per-request global evidence recheck) SURVIVED; M3 (drop process effective-seed receipt) SURVIVED.
- Read-only inspection of the installed WeeLLM `direct_url.json` and builders, and the installed Diffusers Klein sources.

## not_run

- Ruff and mypy: no concrete suspicion; the author's results are accepted (decision 111).
- The author's full selections, process lane and mutant replays: no-redundant-verification rule.
- GPU, model loading, downloads, network, Linux runtime and WeeLLM `f9330d1` behaviour: not authorised or unavailable.
- Hypothesis `explore` for the other property-shaped tests: outside the delta's request-policy and advertisement invariants.

Scratch `.tmp/flux2-gen-review-claude/` was removed after this report; no process was left running.
