> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-SET-GEN: count-set and edit-source generation tooling (R-073, R-253, R-252)

## Task brief

- **Task name:** R3-COUNT-SET-GEN.
- **Responsible role:** `sonnet-count-set-gen` (implementer).
- **Task difficulty and assigned model:** medium risk (tooling that feeds the user-confirmed count set); Claude Sonnet 5.5 (`claude-sonnet-5-5`), Claude Code.
- **Reasoning effort and reason:** high, as set by the PM brief.
- **Preloaded skills:** none.
- **Objective:** a tracked generation plan, a resumable FLUX.2 generation driver, a review page and CSV, and a `--build-set` step that turns the user's filled CSV into a `CountVerifierSet` (decisions 308a, 309; PM change 2026-10-13: 60 images, cycles, edit-source reuse, chunked generation).
- **Current status:** attempt 2 done (see the attempt-2 section at the end).
- **Scope and affected files:** `configs/evaluation/count-verifier-generation-plan.example.json`, `scripts/r3_e2e/generate_count_sets.py`, `scripts/r3_e2e/count_review_page.template.html`, `tests/unit/test_count_set_generation.py`, `scripts/README.md`, `scripts/r3_e2e/README.md`, `tasks/R3_GPU_BATCH_RUNBOOK.md` (5a(a) commands only).
- **Constraints:** CPU only; no GPU, network, model or paid call; no `.secrets/`; no Git writes; PM-owned files untouched.

### Research required before code

| Question | Answer (source) |
|---|---|
| Which claims does the production reader accept? | `count_qualification.read_claim` = `attested_total` (English closed phrase grammar, entity must be an ASCII noun phrase: "3 Tassen" reads, "3 Äpfel", "3 cốc", "3 œufs", every Japanese noun do not) or `application_change` (`count_claims.CHANGE_FORMS`; reads non-ASCII nouns). Probed with the installed source (`.tmp/count-set-gen/probe.py`, source-verified). |
| What does a case need? | `CountCase.validate_case` / `case_trials`: for each claim kind used, the totals N-1, N, N+1 (valid 1..999; a relative claim never names the source total M). So claims depend on the user's true counts, not on planned ones (source-verified, `count_qualification.py:274-353`). |
| Which generation path does the dev profile use? | `generation_pipeline.generators.flux2-klein` (`kind: openai_images`, `client.runtime: managed_weellm`, `http://127.0.0.1:8101/v1`) served by the `editor-serve` FLUX listener (`images_generations.mode: qualification`); client `AsyncImageGenerationClient.from_resolved(..., with_enhancer=False).generate(prompt, n=1, seed=, size=)` returns `images` (bytes), `image_sha256s`, `qualified` (source-verified, `image_generation_client.py:216-300, 301-500`; `scripts/generation_batch_measure.py`; runbook section 7). |
| Runbook `Cool` rule? | `nvidia-smi --query-gpu=temperature.gpu`; wait while `>= 60` in 10 s steps, at most 300 s (runbook line 145). |

### Configuration impact

All values below are plan `defaults` (validated), overridable by CLI; the committed example is the profile.

- Image size (`size`, 1024x1024), seed per image, prompt per image, chunk size (10), per-image timeout, retries, cool threshold, cool max wait, cool poll interval, GPU index, listener start timeout, re-seed stride, max regenerations, minimum candidate images (60).
- Generator profile, generator id and optional managed-listener service id are CLI inputs (`--config`, `--generator`, `--listener-service-id`); nothing is hardcoded.
- Output locations are fixed project areas `runs/count-verifier/<set_id>/` and `runs/r3-e2e-edit/sources/` (brief), contained by `ProjectPaths`.

## Decisions and deviations (PM decision pending user review)

1. **Claims depend on the user's counts.** The plan stores per-language claim forms and, per case, the claims for the PLANNED counts (checked equal to the forms' output and readable by the production reader). `--build-set` regenerates the claim ladder from the forms and the user's TRUE counts (N-1, N, N+1; add and remove relative claims against the user's source count), so a FLUX miscount never makes the set unbuildable; true totals come only from the CSV. With matching counts the ladder equals the planned claims.
2. **Claim readability limit.** Totals are only readable for ASCII nouns; Japanese and non-ASCII nouns (cốc, Äpfel, œufs) are relative-only cases. "three cups on the table" does not read (a location tail needs ledger entity names the set does not pass); totals are plain `N noun` or English `exactly/there are` forms.
3. **CSV extra columns.** The seven required columns plus `source_sha256`, `candidate_sha256` and `unusable_images` (binds each count to the image bytes the user saw; a regenerated image invalidates the old count; an unusable image is listed, never counted).
4. **Edit sources.** `edit-rel-007` (2 dogs on a lawn) has no count counterpart (no dogs entity among the nine types), so it is generated: 62 images by default (60 count + dogs + park); a reuse entry whose confirmed count does not match (for example the red-cup apples) adds one image via `--edit-fallback`. Reuse needs entity, tag and a CONFIRMED count; no match -> `--edit-fallback`.
5. **Cooling stops, never continues hot.** The runbook `Cool` proceeds after 300 s; this driver stops resumably instead (laptop protection requested by the user).
6. **Languages of image prompts.** Image prompts are English; the case language only selects the claim and entity text.

## Progress

- [x] Plan (`configs/evaluation/count-verifier-generation-plan.example.json`: 60 images, 9 cycles, 11 edit entries; `--dry-run` valid, 62 jobs, 7 chunks)
- [x] Script (`generate_count_sets.py`: dry-run, generate, review, build-set, resolve-edit; `ManagedListener`; page template beside it)
- [x] Tests (`tests/unit/test_count_set_generation.py`: 96 passed with `-n 2` through `test_slot.py`)
- [x] Docs (`scripts/README.md`, `scripts/r3_e2e/README.md`, runbook 5a(a))
- [x] Checks, each once on the final bytes: `ruff check` (All checks passed), `ruff format --check` ("2 files already formatted"), `flake8` (exit 0), `mypy --strict` on the script for `--platform win32` and `--platform linux` (Success: no issues found in 1 source file; the project mypy covers `src/` only, so the test file is not type-checked)
- [x] Mutants: 10 on the changed lines, all KILLED (`tasks/R3_COUNT_SET_GEN_MUTANTS.txt`): M1 re-seed offset ignored, M2 relative claim for the source total, M3 source is the next image, M4 empty count accepted, M5 unusable images pass, M6 reuse ignores the confirmed count, M7 no cool-down before a chunk, M8 refusals retried, M9 create-only write overwrites, M10 reply size not checked
- [x] Audit (below)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Image size | plan `defaults.size`, `--size` | `WIDTHxHEIGHT` pattern; PNG reply must match | example plan 1024x1024 | `test_defaults_can_be_overridden_from_the_command_line`, `test_a_wrong_reply_is_refused`, `test_plan_refusals[size]` | Configurable |
| Chunk size | `defaults.chunk_size`, `--chunk-size` | 1..1000 | 10 | override test; `test_chunks_cool_down_before_each_chunk_and_a_failure_stops_resumably` (chunk 5) | Configurable |
| Per-image timeout, retries | `defaults.image_timeout_seconds`, `defaults.image_retries`, CLI | finite, bounded | 600 s, 1 | `test_timeouts_and_retries` | Configurable |
| Cool-down threshold, max wait, poll | `defaults.cool_*`, `--cool-*` (`off` disables) | 20..100 C, positive, bounded | 60 C, 300 s, 10 s | `test_cool_down_waits_until_below_the_threshold_and_can_be_disabled`, `test_a_hot_gpu_stops_the_run_before_the_chunk` | Configurable |
| GPU index for the temperature read | `defaults.gpu_index`, `--gpu-index` | 0..63 | 0 | `test_nvidia_temperature_reads_the_selected_gpu` | Configurable |
| Listener start timeout, health poll, stop grace | `defaults.listener_*` (start timeout also `--listener-start-timeout-seconds`) | positive, bounded | 180 s, 3 s, 30 s | `test_managed_listener_*` (start, exit, timeout, stop) | Configurable |
| Seed per image, re-seed stride, max regenerations | plan image `seed`, `defaults.reseed_stride`, `defaults.max_regenerations` | unique seeds; stride above the seed spread; seed range | example plan | `test_plan_refusals[seed, stride]`, `test_regenerate_*` | Configurable |
| Prompt per image, entity, tag, claims, languages | plan `cycles[].images[]` | model validation; claims equal the ladder; every claim read by `read_claim` | example plan | `test_plan_refusals`, `test_languages_and_claim_kinds_are_covered_and_every_claim_reads` | Configurable |
| Minimum count images | `defaults.min_candidate_images` | 1..1000 | 60 | `test_plan_refusals[min_candidate_images]` | Configurable |
| Generator, profile, listener service id | `--config`, `--generator`, `--listener-service-id` | `load_runtime_settings`, `select_generator` (unknown or disabled refused, no fallback) | dev profile `flux2-klein` | `test_cli_generate_refuses_without_confirm_live_and_a_profile`; profile loading not run without a GPU host (`not_run`) | Configurable |
| Output locations | fixed project areas `runs/count-verifier/<set_id>/`, `runs/r3-e2e-edit/sources/`; `--output` | `ProjectPaths.resolve` containment | brief | `test_build_set_output_stays_inside_the_project` | Protocol-bound (brief) |
| Schema names, CSV columns, count text pattern, manifest schemas | module constants | strict header equality; ASCII digits 0..999 | n/a | `test_build_set_refuses_a_wrong_header`, `test_parse_count_*` | Protocol-bound |
| Parser byte bounds (plan, manifest, CSV 4 MiB), prompt length 2000 | module constants | bounded reads | n/a | covered by bounded-read path in every load test | Protocol-bound |
| Retryable HTTP statuses (429, 5xx) | module constant `_RETRYABLE_STATUSES` | a refusal outside the set is final | n/a | `test_timeouts_and_retries` | Safety-bound |
| Largest seed (2**31-1) | module constant `MAX_SEED` | seed range | profile `request.max_seed` | `test_plan_refusals[seed]` | Protocol-bound |
| Review-page script and style | `count_review_page.template.html` | static, no network | n/a | `test_review_page_is_static_and_self_contained` | Protocol-bound |
| Health probe timeout 5 s, `nvidia-smi` timeout 30 s | inline literals in `ManagedListener._healthy` and `nvidia_temperature` | per-call bound | n/a | exercised by the listener and temperature tests | Safety-bound |
| Fake generator, 64x64 test size, test seeds | test file | n/a | n/a | n/a | Test-only |

Retained literals in the changed path, all classified above; no `defect`.

## Handoff

- **Current status:** done, ready for review; GPU run and the live profile check are `not_run` (no GPU, no network, no model).
- **What was already done:** plan, driver, review template, 96 CPU tests, docs, checks and 10 killed mutants (see Progress).
- **What the next agent must do:** the PM runs the runbook 5a(a) commands (dry-run, generate with `--listener-service-id`, review, then the user counts, `--build-set`, `--resolve-edit`, `digest`); confirm the PM-pending decisions above (notably 62 images).
- **What must not be repeated:** the grammar probe, the full test run, the mutants.

## Attempt 2 (review `csg-a1-opus.md`, RETURN; fixes the full list once, decision 112)

- **Current status:** done, ready for the delta re-review; the live profile load and a GPU run stay `not_run`.
- **F1 (P2), stale reuse binding:** `_rebound_reuse` re-binds every reuse record on each resolve. It stays `resolved` only while (1) the plan still serves the edit from that count image (entity kind and tag), (2) the confirmed digest of `from_image` equals `record.sha256`, (3) the copy's SHA-256 equals it, and (4) the confirmed count equals `edit.start_count`. Otherwise the status is `stale` with the remedy (`generate --edit-fallback <case> --regenerate <case>`, or delete the copy and its manifest entry). Tests: recount, regenerate, tamper, missing copy, plan change, and a Hypothesis property (resolved iff all bindings hold).
- **Bug-class sweep (stale binding):** every persisted record trusted on a later run was checked. `classify_jobs` re-hashes the file and compares prompt, size, seed and (new) generator; `finished_hashes` and `edit_cards_of` re-hash against the record; `load_confirmed` rebinds each count to the current digest (R1 killed); the generated-edit branch binds the tick to the current file digest; the reuse branch was the only one trusting a record unchecked, now fixed. The `taken` set still counts stale records, so a stale copy never lets a second edit take the same image.
- **F2 (P2), `--limit`:** `check_limit` accepts 1..number of jobs of the run, else exit 2; `run_generation` repeats the check so a negative slice cannot happen. Tests: unit, CLI refusals `0 -1 -10 63 1000`, CLI accepts `1` and `62`, `run_generation` refusal and a limit of 3 writing three.
- **P3-a:** a pending manifest record is not sound (it cannot tell a crashed new file from the previous image of a regeneration without adopting bytes nobody hashed), so the behaviour is documented in the runbook, `scripts/README.md` and the `run_generation` docstring.
- **P3-b:** the manifest records `generator_id` and `generator_identity` (the profile's `provider_id`, `model`, `model_revision`, `runtime_revision`); `classify_jobs(generator=...)` treats a mismatch, or a record without them, as a conflict. The profile is now loaded before classification when `--config` is given; without a profile (plain dry run) the generator is not compared.
- **P3-c:** `qualified` stays `None` (test through `run_generation`; the `generate_live` line is `not_run`).
- **P3-d, P3-e:** the port must be free before `Popen`; the child must be alive after the healthy reply; a `taskkill` timeout falls back to `process.kill()` (Windows-only test).
- **P3-f:** a bad `--cool-below-celsius` exits 2.
- **P3-g:** R2 and R3 are killed by new tests (`edited_prompt`, `threshold`).
- **P3-h:** the example plan carries a `singular` noun for the English cases (optional `CaseSpec.singular`, English only); the ladder uses it for the numeral 1: "1 cup", "one person", "add 1 more cup", "remove 1 cup". The production grammar reads these (probe with the installed source: `read_claim("1 cup", "cups", 3)`, `("add 1 more cup", "cup")` and `("one cup", "cups")` read; "1 Tasse" does not read, so German, French, Spanish, Vietnamese and Japanese keep the plan noun). A Hypothesis test sweeps true counts 0..30 x 0..30 with digit and word numerals, and the example plan test shows no "1 <plural>" or "one <plural>" remains.
- **P3-i:** the runbook places `--edit-fallback` on the generate command, the double space is gone, and `Defaults` documents which options the CLI overrides and which are plan-only.
- **Checks, each once on the final bytes:** `test_count_set_generation.py` 122 passed (`-n 2`, through `test_slot.py`); `ruff check` All checks passed; `ruff format --check` "2 files already formatted"; `flake8` exit 0; `mypy --strict` on the script with `MYPYPATH=src` for `--platform win32` and `--platform linux` (Success: no issues found in 1 source file). 14 mutants all KILLED (`tasks/R3_COUNT_SET_GEN_MUTANTS.txt`).

### Configuration audit, attempt 2 additions

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Session limit | `--limit` (CLI only; bounds one session, decision 310) | `check_limit`: whole number 1..jobs of the run, else exit 2 | runbook generate line | `test_cli_accepts_a_limit_inside_the_range` (override), `test_cli_refuses_a_limit_outside_one_to_the_number_of_jobs` (`0 -1 -10 63 1000`), `test_check_limit_*`, `test_run_generation_refuses_a_limit_*` | Configurable |
| Generator id and model identity recorded for resume | `--config`, `--generator` (profile `client.identity`) | `select_profile_generator`; a mismatch is a conflict | dev profile | `test_the_manifest_records_the_generator_and_a_mismatch_is_a_conflict`, `test_a_resume_with_another_generator_does_not_overwrite`; the live profile load is `not_run` | Configurable |
| English singular noun | plan `cases[].case.singular` | same pattern as `entity`; English only | example plan | `test_the_singular_noun_is_used_for_the_numeral_one_only`, `test_a_singular_noun_is_for_english_only` | Configurable |
| Reuse record validity | confirmed CSV, plan reuse entry, copy file | digest, copy SHA-256, count, plan binding | n/a | the five reuse tests and the property test | Safety-bound |
| Port-in-use probe timeout 2 s | inline literal in `ManagedListener._port_in_use` | per-call bound | n/a | `test_managed_listener_refuses_a_port_that_is_already_served` | Safety-bound |
| `--cool-below-celsius` text | `--cool-below-celsius` | whole degrees or `off`, else exit 2 | n/a | `test_cli_refuses_a_bad_cool_down_value_with_exit_two` | Configurable |

Retained literals added in attempt 2 are classified above; no `defect`.

### Handoff, attempt 2

- **What was already done:** all of F1, F2 and P3-a to P3-i, with tests, 14 killed mutants and docs.
- **What the next agent must do:** re-review the delta only (the changed lines and each listed finding); the PM runs the runbook 5a(a) commands on the GPU host.
- **What must not be repeated:** the grammar probe, the full 122-test run and the mutants.
