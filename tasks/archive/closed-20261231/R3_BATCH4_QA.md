> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-BATCH4 integration QA (decisions 437, 439 B, 447; R-261)

Branch `r3-batch4-20261022`, merges of `r3-gen-ref-downscale`, `r3-pf-fallback`, `r3-multiref-size` (clean). No GPU, no network.

## Step 0 (the brief is the PM-read plan; no stop)

- **Unknowns:** (a) which numbering `roster_basis` / preflight `recompute_roster` bind to `reference_trim.sent` after a downscale drop; (b) whether generation `reference_send.size_policy` and the listener `reference_size_policy` can contradict for one FLUX route; (c) which local profiles lack the new required keys.
- **Plan:** read the interplay code, write the dropped-reference tests, fix the wrong side; add N1-N4 tests; full unit suite once at <= 2 workers; docs once; local-profile list and GPU step list; Ruff + mypy once; 3-6 mutants on my fixes.
- **Finish line:** interplay tests green, full suite green or each breakage listed with its root cause, every committed profile loads, docs inside budgets, audit rows below.

## Log (progress; compaction-safe)

- Conflict 1 resolved (preflight imports + runners). Multiref merged clean (PM `bef1d941`).
- **3a interplay (DONE, fixed on the preflight side):** the runtime composes the roster from the renumbered survivors (`reference_plan.records`, `generation_pipeline.py:3147`), while `reference_trim.sent` lists the whole bundle. `_bind_roster_to_trim` compared the two, so any dropped reference gave a false `prompt_roster_unbound`. Fix: new `_send_plan_survivors` in `scripts/r3_e2e/preflight_check.py` binds the roster to the trim LESS the plan's left-out references, requires `reference_send_problem(plan, trim.sent)` to hold (else `prompt_roster_unbound` field `reference_send`) and the survivors in trim order (field `reference_send.sent`). No plan record: the trim as before. Tests: `tests/unit/test_r3_batch4_interplay.py` (keep_first_size drop, unresizable EXIF drop under per_reference, first reference dropped; real planner + real `prepare_prompt` + real preflight).
- **3b N2 (DONE):** `check_references` FAILs `reference_send_absent` when trim.sent is non-empty, the profile declares `reference_send` and `generator_route != cloud` (test in `test_r3_e2e_preflight.py`). **N3 (DONE):** `GenerationPipelineSettings.reference_send_decode_fits_clients` (config.py) refuses `max_decode_pixels` above an enabled client's `reference_generation.max_reference_pixels`. **N1, N4 (DONE):** tests in `test_generation_reference_send.py` (reseed round sends the recorded sent hashes; text-only call has `transmitted is False`).
- **Policy contradiction check (DONE as a test):** generation `size_policy` vs Images Edit `reference_size_policy` are different request paths (generation = regular `Flux2KleinPipeline`, per image; the listener/binding policy governs the native-mask edit pipeline). Real contradiction = one endpoint with generation `per_reference` and an edit binding `one_size`; test in `test_r3_batch4_interplay.py` finds none (H200: managed listener 8101 vs remote vLLM-Omni 8443).
- **3c full suite (DONE, 4 chunks, <= 2 workers, slot limiter; an earlier single run was stopped by PID after 4 min):** chunk 1 11,421 passed + 18 failed, chunk 2 11,530 passed + 1 failed, chunk 3 19,229 passed, chunk 4 10,780 passed (skips 9/41/80/56 are environment: tokenizer files, `.venv` embedding, symlink privilege, worktree interpreter). 53,000+ tests; the 19 failures are the two integration breakages below, both fixed and re-run green. After the chunk-2 fix, the 30 test files naming `flux2_editor` were re-run on the final bytes: 1,503 passed, 27 skipped.
  - **Breakage 1 (18 tests, `test_auto_reference_off_golden` x9 and `test_auto_reference_a9` x9; chunk 1):** the nine pinned profile digests (`EXPECTED_PROFILE_DIGESTS`) moved. Root cause: both branches added a required, always-dumped profile key (`generation_pipeline.reference_send`, Images Edit `reference_size_policy`), and the identity payload is the full `model_dump`. Proof: stripping exactly those two keys from the payload reproduces every old pin (`.tmp/r3-batch4-qa/digests.py`). Neither branch could see it (each ran focused tests). Fix: nine pins re-computed from the merged settings with the test's own procedure, one comment each naming the previous digest.
  - **Breakage 2 (1 test, `test_json_depth::test_closed_capability_inventory`; chunk 2):** the multiref hook `verify_per_reference_hook_points` (`flux2_editor.py`) called `importlib.import_module(cls.__module__)`, a dynamic import with a runtime argument, which the closed parser inventory records as `UNKNOWN-PARSER-CAPABILITY`. `sys.modules.get` is refused as well. Fix: `inspect.getmodule(cls)` (the class is already imported); a missing module refuses like a wrong one. The pinned-file check and the real-pipeline hook test are unchanged and green.
- **3d docs (DONE once):** `docs/generation-pipeline.md` (new section), `docs/editors.md`, `configs/README.md`, `scripts/r3_e2e/README.md` (preflight rows + fallback paragraph), `docs/note/README.md` rows, `implementation-notes.md` entry, `tasks/STATUS.md` row (19,457 of 20,000 bytes), `tasks/DECISIONS_INDEX.md` rows 443-447 (33,590 of 35,000 bytes; rows 432-434, 438, 440, 441 moved verbatim to `tasks/archive/DECISIONS_INDEX-applied-20261022b.md`). Words for 443 come from NOW-202 (the brief named NOW-204 for 443 and 444; NOW-204 holds the 444 words). CLAUDE.md/AGENTS.md untouched (still byte-identical).

- **Every committed profile loads:** `test_r3_batch4_interplay` and the unit suite load them all (digest tests above cover nine); the 13 ignored local profiles are the only ones failing, section 3e.

## 3e Local profiles that fail to load today (ignored; the PM patches them)

Verified by patching a COPY of each file and loading it with `load_runtime_settings` (project Python, read-only; 13 of 13 load patched, the unpatched control fails validation). Scratch removed. All caps in these files are `null`, so every route and listener policy is `null`. Any other `.local.yaml` under `configs/` (44 more: OCR, concept, collector, preflight-wrapper, host, vlm files) carries none of the changed sections and is unaffected.

**(1) Add to the `generation_pipeline:` block** (two-space indent, e.g. right before `  retrieval:`) in these 12 files:

```yaml
  reference_send:
    max_pixels: 1048576
    size_multiple: 16
    max_decode_pixels: 16777216
    max_aspect_error: 0.02
    size_policy: per_reference
```

Files (all under `configs/evaluation/`): `r3-gen-8gb-w4-edit-haiku-global`, `r3-gen-8gb-w4-edit-haiku`, `r3-gen-8gb-w4-edit-merged`, `r3-gen-8gb-w4-edit`, `r3-gen-8gb-w4-gen`, `r3-gen-8gb-w4-global-q-none-439`, `r3-gen-8gb-w4-global-q`, `r3-gen-8gb-w4-haiku-439`, `r3-gen-8gb-w4-haiku-verify`, `r3-gen-8gb-w4-haiku`, `r3-gen-8gb-w4-qwen`, `r3-w4-s6-flux2` (each `.local.yaml`). Their enabled `reference_generation.max_reference_pixels` is 16777216, equal to `max_decode_pixels`, so the new validator accepts them. Values equal the committed profiles' (the 8 GB FLUX listener `source_max_pixels` 1,572,864 is above the 1 MP cap).

**(2) In the same 12 files plus `r3-w4-s6-editor.local.yaml`, add `reference_size_policy: null`** on the line after each `reference_max_pixels: null` (every `editor.openai_images_routes.*` binding: 6 routes in the 12 files, 1 in the editor file) and after each `max_pixels_per_reference: null` (`editor.local` and each `editor.local_services.*` block that has the key: 4 lines in the eleven `r3-gen-8gb-w4-*` files, 5 in `r3-w4-s6-flux2`, 2 in `r3-w4-s6-editor`), same indent. In the files that write `sdxl: *id001`, the alias carries it from the `editor.local` line. This matches the committed examples (`configs/evaluation/r3-gen-8gb.example.yaml`: every policy `null`).

**(3) `configs/evaluation/r3-preflight-439.local.yaml`** (the preflight config): add

```yaml
allowed_fallback_reasons: [candidate_ledger_structured_incomplete]
plan_file_name: plan.json
```

Reproduce: `.tmp/r3-batch4-qa/patch_and_load.py` (copy, patch, load) and `scan_profiles.py` (key scan).

## 3f GPU step list for the PM (nothing run)

**Why:** `config.py`, `flux2_editor.py`, `editor_service.py`, `flux2_private_http.py`, `images_edit_served_evidence.py` and nine more `src` files changed, so these hash scopes are stale (union of the downscale and multiref tables, then cut to the 8 GB generation route and the global-edit/served routes): FLUX base (`flux2_smoke`), FLUX service, FLUX private HTTP, FLUX Images Edit (served v8), FLUX global edit (v2). Conflict between the two notes: the downscale task says the HTTP report is required, the multiref note says no for the generation profile. Resolved from the profiles: `configs/dev.yaml`, `r3-gen-8gb-correction.example.yaml`, `linux-h200.yaml` and all 12 local profiles bind `http_evidence_path` on a FLUX route, so it IS required (the plain `r3-gen-8gb.example.yaml` binds none). Not needed on this laptop: SDXL, Qwen-Image (five rows, stale since decision 280), Gemini, embedding smoke (bound nowhere).

Order, commands and measured wall times (round 4 and the 2026-10-12 round; GPU idle, RAM gate 16,000 MB, `nvidia-smi` before and after, board back to 0 MiB, 60 C cool-down between steps; skill `gpu-live-run`). `<P>` = the profile the step runs against (any of the patched local qwen/haiku profiles, e.g. `configs/evaluation/r3-gen-8gb-w4-qwen.local.yaml`; `configs/dev.yaml` for the D family), `<OUT>` = `runs/r3-gpu/<stamp>-b4`:

| # | Step | Command (project `.venv`, `--project-root .`) | Wall |
|---|---|---|---|
| 0 | Patch the 13 local profiles, back them up to `.tmp/local-profile-backup/<date>-b4/` first, then `scripts/verify_evidence_bindings.py` (CPU) | per section 3e | CPU |
| 1 | FLUX base | `python -m image_correction flux2-live-qualification --config <P> --route-id flux2-klein --source-image runs/r2-wp5-flux-base-v2/source.png --prompt "Replace the masked region with a plain blue ceramic cup." --output-dir <OUT>/flux-base --confirm-live` | 316-356 s |
| 2 | FLUX service | `python -m image_correction flux2-service-qualification --config <P> --route-id flux2-klein --base-report <OUT>/flux-base/flux2-qualification.json --output-dir <OUT>/flux-service --confirm-live` | 125-148 s |
| 3 | FLUX private HTTP | `python -m image_correction flux2-http-qualification --config <P> --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live` (redirect `output_directory` to `<OUT>/flux-http`, as `chain-flux6.ps1`) | 150-173 s |
| 4 | FLUX Images Edit (served) | `python -m image_correction.images_edit_qualification --config <P> --route-id flux2-klein-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9 --output-dir <OUT>/flux-images-edit --prompt "Paint the mug cobalt blue." --seed 20260926 --strength 0.6 --concurrent-rounds 3 --poll-milliseconds 200` | 522-598 s |
| 5 | FLUX global edit | `python -m image_correction.flux2_global_edit_qualification --config configs/evaluation/r3-gen-8gb-w4-global-q.local.yaml --route-id flux2-klein-global-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 <as 4> --output-dir <OUT>/flux-global --prompt "Paint the mug cobalt blue." --seed 20260926 --poll-milliseconds 200` (listener `flux_global_edit.mode: qualification`, as `chain-flux7.ps1`) | about 119 s |
| 6 | Rebind each report into every profile that names it (`rebind_evidence.py --target <profile>=1`, as the chains did; set the global listener `flux_global_edit.mode: qualified` with its evidence digest), then `verify_evidence_bindings.py` (failures 0) and `check_evidence_composition.py` on a qwen profile: the `flux2-klein` listener must read `OK ... +http` and its three routes OK; only SDXL and `qwen-image-*` rows may still fail | CPU |

Steps 1-5: about 1,230-1,420 s of runs plus five 60 C cool-downs: **35-45 minutes** (matches the round-4 estimate for the 4-step chain plus the base, which round 4 skipped because its scope had not changed; `flux2_editor.py` changed now, so the base is stale). Output directories are fresh per attempt.

**Multiref GPU plan** ([note](../docs/note/R3-multiref-size.md#gpu-test-plan-8-gb-laptop-flux-only-not-run); needs the r1-private FLUX reference route, `configs/r1-private-flux-evaluation.example.yaml` copied to an ignored local profile with the model paths; after step 6): runs A (baseline), B (old behaviour via a scratch driver, `gpu_live_diagnostic`), C and C' (new hook, landscape+portrait both orders), D and E (same-size regression), F (three mixed references, peak <= 6 GiB), then the generation-route mixed runs G, G', G'' (`/v1/images/edits` without a mask, regular pipeline). Each is one fresh child, 1.5-3 min: **14-20 GPU minutes plus about 10 minutes of preflight and writing = 30 minutes** of laptop time. Commands: the note's run tables name the checks; the driver is a scratch script as for earlier WP5 diagnostics (it intercepts `prepare_image_latents`), written by the GPU worker, not product code.

**Total for the PM: about 65-75 minutes of GPU laptop time** (35-45 requalification + 30 multiref plan). After it: the 439 rerun resumes at `req-gen-02` (preflight reports `reference_send` per job).

**Open items for the PM:** (a) the multiref note's P3-1: a `per_reference` qualification requires no mixed-size case; run C/G are the only live evidence for it. (b) External vLLM-Omni per-reference handling stays `one_size` until its source is read. (c) H200 later: `linux-h200.yaml` binds its own FLUX http report; the same steps apply on that host.

## Checks (each run once on the final bytes)

- `ruff format --check` and `ruff check` on the 7 changed Python files (`preflight_check.py`, `config.py`, `flux2_editor.py`, `test_generation_reference_send.py`, `test_r3_e2e_preflight.py`, `test_r3_batch4_interplay.py`, `test_auto_reference_off_golden.py`): all formatted, "All checks passed!". `mypy` (plain, CI form): "Success: no issues found in 397 source files" (re-run on `flux2_editor.py` after the last edit: no issues).
- Full unit suite: section 3c. New tests: `test_r3_batch4_interplay.py` (11), N1/N3/N4 in `test_generation_reference_send.py`, N2 in `test_r3_e2e_preflight.py`; focused set with the mutants' baseline: 273 passed.
- Mutants (scratch copy, focused files `test_r3_batch4_interplay`, `test_r3_e2e_preflight`, `test_generation_reference_send`, `-x`, 2 workers), all killed: M1 `_send_plan_survivors` returns the trim (killed by `..._binds_to_the_trim_less_the_drops[keep_first]`); M2 plan verification skipped (`..._plan_that_does_not_verify_is_refused`); M3 `reference_send_absent` never raised (`test_a_missing_send_plan_fails_...`); M4 N3 validator never raises (`test_the_plan_decode_bound_cannot_exceed_...`); M5 reseed round sends `()` (`test_a_count_reseed_round_sends_the_recorded_downscaled_bytes`); M6 survivor-order check dropped (`test_a_resealed_plan_that_reorders_the_survivors_...`). Replays: none needed.
- `not_run`: any GPU step, any network call, the Windows CI dispatch, the breakage-2 fix on Ubuntu (the push CI is canonical).

## Configuration audit

| Item | Class | Config / evidence | Override test | Refusal test |
|---|---|---|---|---|
| `reference_send_absent` preflight failure | protocol-bound (record contract) | active only when the profile declares `generation_pipeline.reference_send` and the route is not cloud | declared / undeclared / cloud / nothing-sent cases in `test_a_missing_send_plan_fails_...` | same test (absent plan with sent references fails) |
| `reference_send.max_decode_pixels <= client reference_generation.max_reference_pixels` | configurable (both values in the profile); the relation is an integrity invariant | `GenerationPipelineSettings.reference_send_decode_fits_clients` | accepted at equal / lower bound | `test_the_plan_decode_bound_cannot_exceed_a_clients_reference_decode_bound` |
| `reference_send.size_policy` vs edit `reference_size_policy` | configurable (both required keys, profile values) | cross-profile check in `test_r3_batch4_interplay` (no endpoint carries `per_reference` generation and `one_size` edit) | synthetic one-endpoint case flips on `keep_first_size` | the same synthetic case fails on the contradiction |
| Preflight roster binding to the send plan | protocol-bound | `_send_plan_survivors`; no new knob | `keep_first_size`, unresizable, first-drops cases | original numbering, removed / tampered / swapped / reordered plan refused |
| New required profile keys (`reference_send`, `reference_size_policy`, preflight `allowed_fallback_reasons`, `plan_file_name`) | configurable, required, no source default | committed profiles carry them; 13 ignored local files need them (section 3e) | profile tests of the two branches | missing key refused (13 patched copies load, unpatched control fails validation) |
| Pinned digests re-computed (9) | test-only | `EXPECTED_PROFILE_DIGESTS` | n/a | digest tests fail on any profile drift |
| `flux2_editor` hook: `inspect.getmodule` | safety-bound (pinned-file check) | no new literal | real-pipeline hook test | wrong class / module / digest refused (`test_flux2_per_reference_hook`) |

Retained literals in the changed path: the schema id `generation-reference-send-v1` and the `judged_against: original` marker (protocol-bound); no `defect` rows, no new hidden default.

## Handoff

- **Current status:** QA complete and not committed (PM commits). Interplay bug fixed on the preflight side; N1-N4 done; full unit suite green after two fixed integration breakages; docs written once; 3e and 3f below; no GPU, no network, no secrets touched; no process left running.
- **What was already done:** sections 3a-3f above; code in `scripts/r3_e2e/preflight_check.py`, `src/image_correction/config.py` (N3 validator), `src/image_correction/flux2_editor.py` (`inspect.getmodule`); tests listed under Checks; nine digest pins; docs listed under 3d (DECISIONS_INDEX rows 443-447, older rows archived verbatim).
- **What the next agent must do (PM):** (1) commit; (2) patch the 13 ignored local profiles per 3e (back them up first), run `verify_evidence_bindings.py`; (3) run the GPU list of 3f (about 65-75 min) before the 439 rerun; (4) dispatch the push CI (Ubuntu) once; (5) confirm that DECISIONS_INDEX row 443 should quote NOW-202 (the brief named NOW-204, which holds the 444 words).
- **What must not be repeated:** the full suite and Ruff/mypy on these bytes; the 11 interplay tests are promoted tracked tests (no probe replays); do not run two pytest invocations on one `--basetemp`; do not re-derive the digest pins (the cause is the two new required keys).
