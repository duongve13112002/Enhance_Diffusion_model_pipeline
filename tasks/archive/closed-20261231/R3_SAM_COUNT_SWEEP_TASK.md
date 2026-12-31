> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SAM-COUNT-SWEEP task (decision 330, R-256)

Role `sonnet-sam-count-sweep` (Claude Sonnet 5.5, effort high). Worktree `r3-sam-count-sweep`, branch
`r3-sam-count-sweep-20261014`, based on 8313c7f6. No GPU, no model load, no paid call, no push.

## Handoff note

- **Current status:** attempt 3 (fixes for the review F1-F6, docs once) implemented, self-reviewed, CPU checks green; the offline sweep re-run on the r2 dump is done (`sam-count-sweep-bf16-r3`); see the commit line of the last reply for the Git state. A live dump rerun is `not_run` and not needed (the dump code changed only in failure handling and `reuse_vision_features`, which the profile sets to true).
- **What was already done:** attempt 1: dump tool, offline recount, example profile, CPU tests, 8 mutants, lint and type checks (e28c7006); attempt 2: precision ownership, error text, `-r2` names (below). Attempt 3: F1-F6 and the docs (`scripts/README.md`, `configs/README.md`, `docs/verification.md`, the `docs/note/` section 5 line and index row), see the Attempt 3 log. `implementation-notes.md` and the PM files are PM-owned and untouched.
- **What the next agent (PM) must do:** review the hand-labelled `oracle_nouns` in the example profile; stop the SAM serve and any other GPU service; run the dump (below), then the sweep; read `sam-count-sweep-bf16.md`; integrate docs (a `docs/note/` entry and its index row, `docs/verification.md`).
- **What must not be repeated:** reading `count_qualification.py` / `sam_count_route.py` / `sam3_adapter.py`; re-running the focused checks on the same bytes; an fp32 dump or a bf16-vs-fp32 comparison (decision 331: bf16 only; `dump.dtype` stays a profile value).
- **PM message (decision 331):** the live dump runs bf16 only; the sweep reads one dump.
- **Design decisions:**
  - The dump reads the stored `sam` report (`report-sam-v2.json`) for the route phrase of every claim (no VLM, no translator call). The header binds set sha, report sha, profile sha and model identity (repository, revision, transformers version, dtype, attention backend, TF32, mask and floor thresholds, devices).
  - Per-candidate data (score = `sigmoid(pred_logits) * sigmoid(presence)`, object score, per-query presence, box, RLE mask) come from the raw model outputs through `Sam3Adapter.with_runtime` (new, +14/-1 in `sam3_adapter.py`: runs an action under the inference lock). The kept set is exactly what HF `post_process_instance_segmentation` keeps at the floor (parity asserted per query; a mismatch is `malformed_postprocess_output`).
  - Translation variant: `not_run` always (SAM-only tool; translation is a VLM call). Oracle variant = hand-labelled English nouns from the profile (`dump.variants.oracle_nouns`); empty means not run.
  - The recount scores with the production `sam_reading` and `row_flags` on the set's own `Trial`s, so exact, over, under, attested and false attestation mean what the qualification report means. Thresholds are rounded to the dump dtype (research row 4).
  - Overlap dedupe is a probe of this tool only: HF applies no NMS, so the route does not dedupe.
  - Selection: pre-registered ordered criteria in the profile; leave-one-entity-out by the case-id group regex (9 groups); the earliest grid cell breaks a tie. The sweep also lists the baseline (`route`, t0.5) and checks the recount against the stored report (`baseline_parity_differences`).
- **Open points for the PM:**
  1. Oracle nouns are a hand-labelled input.
  2. No per-image hard timeout, only `run_deadline_seconds` checked between dispatches (a hung CUDA call is not interruptible from Python).
  3. (closed in attempt 3, review F3) the queue poll is the profile field `dump.queue_poll_seconds`.
  4. Multi-GPU workers share the process-global TF32 policy; `allow_tf32` comes from the runtime profile, one value for all.
  5. The floor is 0.1 while the grid starts at 0.3, so a later grid can go down to 0.1 without a new dump.

## Files

| File | Change |
|---|---|
| `src/image_correction/sam_mask_rle.py` | new: run-length masks, IoU and containment on runs |
| `src/image_correction/sam_phrase_variants.py` | new: singular and plural of the last token, profile irregular table |
| `src/image_correction/sam_count_sweep_profile.py` | new: validated profile, containment, digest |
| `src/image_correction/sam_count_dump_records.py` | new: JSONL records, `read_dump` (torn-tail recovery, fail closed) |
| `src/image_correction/sam_count_dump.py` | new: plan, per-image capture, queue, workers, lifecycle |
| `src/image_correction/sam_count_sweep.py` | new: recount, grid, leave-one-entity-out, markdown and JSON |
| `src/image_correction/sam3_adapter.py` | `Sam3Adapter.with_runtime(action)` (+14/-1) |
| attempt 2: `sam_count_dump.py`, `sam_count_dump_records.py`, `sam_count_sweep_profile.py`, both scripts, the example profile, `test_sam_count_dump.py` | precision ownership, `detail`, `refusal_text`, step-named refusals, `-r2` names |
| `scripts/sam_count_dump.py`, `scripts/sam_count_sweep.py` | new CLIs |
| `configs/evaluation/r3-sam-count-sweep.example.yaml` | new: every field |
| `tests/unit/test_sam_mask_rle.py`, `test_sam_count_sweep_profile.py`, `test_sam_count_dump.py`, `test_sam_count_sweep.py` | new |

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What does HF keep, and how is the score built? | `transformers` 5.17.0 `Sam3Processor.post_process_instance_segmentation` and `Sam3Model` outputs, installed in the project `.venv` | raw source | `scores = pred_logits.sigmoid() * presence_logits.sigmoid()` (presence `(B,1)` broadcast); `keep = scores > threshold` (strict), query order, no NMS; masks sigmoid, bilinear resize, `> mask_threshold`, long ints | source-verified |
| Which artifact does the route load? | `src/image_correction/sam3_adapter.py`, `config.py` (`sam3_adapter_config_from_settings`), `facebook/sam3` revision `3c879f39826c281e95690f02c7821c4de09afae7` | raw | the dump uses the same adapter, loader and snapshot; `Sam3Adapter` needs an existing snapshot (`setup_required`) and runs under an inference lock | source-verified |
| What does the route do with a count? | `sam_count_route.py` (`sam_reading`, `CLEAN_SAM_COUNTS`, `max_count`), `count_qualification.py` (`Trial`, `row_flags`) | raw | more than `max_count` is `over_limit`; clean statuses are `counted` and `not_detected`; a relative claim needs the candidate and the source count | source-verified |
| Does a bf16 score compare with a Python float in bf16? | experiment, CPU, torch 2.14: `torch.tensor(x, dtype=bfloat16) > 0.3`, same for fp16 | raw output | the float is cast to the tensor dtype: bf16 `0.3` acts as `0.30078125`, `0.7` as `0.69921875`, `0.9` as `0.8984375`; fp16 behaves alike. The recount rounds thresholds to the dump dtype (`quantize_threshold`, property-tested against torch for bf16, fp16, fp32) | experiment (CPU; the GPU kernel path was not run) |
| Is the count monotone in the threshold? | reasoning on the code, Hypothesis property in `test_sam_count_sweep.py` | n/a | greedy dedupe by descending score depends only on higher scored candidates, so thresholding after dedupe equals deduping the thresholded set; the count never grows with the threshold | assumption backed by a property test |
| Which phrases to ask? | `docs/note/N056-semantic-negation-and-count-truth.md`, `docs/note/R3-method-metrics.md`, stored `report-sam-v2.json` | summary | route concept phrase, singular, plural, hand-labelled oracle noun; translation needs the VLM, so `not_run` | documented |
| Run cost? | `report-sam-v2.json` row latencies (13.5 to 39 s per claim in the earlier route run); the plan: 60 images, 172 queries | raw | see expected run time | assumption (estimate, not measured for the dump) |

## Configuration impact

Affected values, all in `configs/evaluation/r3-sam-count-sweep.example.yaml` (schema `sam-count-sweep-profile/1`, validated by `sam_count_sweep_profile.py`; every field required, unknown fields refused):

- inputs: runtime profile, count set, source report;
- dump: output path, dtype, device, GPU ids, floor threshold, max candidates, queries per forward, queue depth, **queue poll seconds (attempt 3)**, attempts, run deadline, variants (irregular plurals, oracle nouns);
- sweep: dump path, output directory and name, partial-dump policy, size bound, thresholds, stability bands, dedupe settings, phrase policies (each with **`selectable`**, attempt 3), baseline, group regex, selection rule, false-attestation limit, table length.

From the runtime profile (not copied): SAM 3 snapshot path, revision, attention backend, TF32 policy, mask threshold, `segmentation.reuse_vision_features` (now honoured by the dump), `count_verification.sam.max_count`. No new environment variables, dependencies, network calls or secrets.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Model family, artifact, revision, attention, TF32, mask threshold | `inputs.runtime_profile` -> `segmentation`, `count_verification.sam` | `load_runtime_settings`; the adapter refuses a missing snapshot | `r3-gen-8gb.example.yaml` | `test_a_setup_failure_stops_the_run_unloaded...`, `test_a_runtime_profile_without_the_sam_route_is_refused` | artifact-bound (read from the profile) |
| dtype | `dump.dtype` | one of the three torch dtypes; cpu needs float32 | bfloat16 (decision 331) | `test_every_value_is_read_from_the_profile...` (float16), cpu profile test | configurable |
| Device, GPU ids, topology | `dump.device`, `dump.gpu_ids` | non-negative, distinct; cpu has none | `cuda`, `[0]` | `test_many_devices_run_images_in_parallel...`, `test_inconsistent_values_are_refused_by_name` | configurable |
| Floor threshold | `dump.floor_threshold` | `[0,1)`, at or below every sweep threshold | 0.1 | override test; `below the dump's floor` refusal | configurable |
| Candidates kept per query | `dump.max_candidates` | `1..128`, must exceed `max_count` | 128 | `test_candidates_beyond_max_candidates...`, `max_count` refusal | configurable (128 is the `SamQuery` wire limit: protocol-bound) |
| Queries per forward | `dump.max_queries_per_forward` | `>= 1` | 4 | capture test with 2 per forward | configurable |
| Queue depth, attempts, run deadline | `dump.queue_depth`, `dump.max_attempts`, `dump.run_deadline_seconds` | `>= 1`, `>= 1`, `> 0` | 4, 2, 3600.0 | retry test (2 attempts), deadline test, depth-1 worker tests | configurable |
| Queue poll interval (F3) | `dump.queue_poll_seconds` | finite float `> 0`, required | 0.25 | `test_the_queue_poll_interval_is_the_profile_value` (0.5 reaches every put), profile override 0.5, missing-field and non-positive/non-finite refusals | configurable |
| Vision-feature reuse (F4) | `inputs.runtime_profile` -> `segmentation.reuse_vision_features` | the runtime profile's strict bool | true (runtime profile) | `test_the_vision_features_are_reused_only_when_the_runtime_profile_says_so` (false: pixel path, no cached call) | configurable (read from the profile) |
| Which phrase policies may be selected (F5) | `sweep.phrase_policies[].selectable` | strict bool, required; at least one selectable | true, `oracle` false | `test_the_oracle_policy_never_competes_and_is_reported_as_an_upper_bound`, `test_selectable_is_required_per_policy_and_one_policy_must_be_selectable` | configurable |
| Phrase variants and tables | `dump.variants.*` | lowercase tokens, one-to-one plurals, non-blank nouns | listed in the example | plan tests, variant property tests | configurable |
| Dump and sweep paths | `dump.output`, `sweep.dump`, `sweep.output_directory`, `sweep.output_name` | project-relative, under `runs/`, no link escape, new files only | `runs/count-verifier/count-verifier-r3/sweep/` | path-containment refusals, existing-output refusals | configurable |
| Partial-dump policy, size bound | `sweep.allow_partial_dump`, `sweep.max_dump_bytes` | bool, `>= 1` | false, 1 GiB | `incomplete` refusal and the partial run | configurable |
| Grid: thresholds, bands, dedupe, policies | `sweep.thresholds`, `stability_bands`, `dedupe`, `phrase_policies` | ascending, distinct, bands of two or more, kinds enabled | 7 thresholds, 3 bands, 6 dedupe, 6 policies (420 cells) | grid test, band and policy tests, missing-variant refusal | configurable |
| Baseline, selection, group, gate, table length | `sweep.baseline`, `selection`, `loeo_group_pattern`, `max_false_attestations`, `markdown_top_configs` | baseline is a grid cell; each metric once; named group | route t0.5; false attestations min first | selection and LOEO tests, `no leave-one-out group` refusal | configurable |
| Lifecycle | the dump run | load once per adapter, unload in `finally` after success, failure, cancel, deadline | n/a | `unloaded == [...]` in the four lifecycle tests | safety-bound |

A missing field is refused: `test_a_missing_field_is_refused_never_defaulted` (28 paths).

### Literal classification (changed path)

| Literal | Class |
|---|---|
| `"sam-count-dump/1"`, `"sam-count-sweep/1"`, `"sam-count-sweep-profile/1"`, variant kinds | protocol-bound (schema ids) |
| `max_candidates <= 128` | protocol-bound only if the dump's candidates are fed to a `SamQuery`; the dump never builds one, so the cap is a configurable bound kept for the route's wire limit (comment reworded, F6) |
| `FATAL_ADAPTER_CODES` {setup_required, dependency_mismatch, unsupported_precision, unsupported_precision_baseline} | safety-bound (stop instead of failing every image) |
| `PRECISION_ENTRYPOINT = "cli"` | protocol-bound (a member of `PRECISION_ENTRYPOINTS`; the precision policy itself is the runtime profile's `allow_tf32`) |
| `MAX_ERROR_DETAIL = 1000` | protocol-bound (a record line stays small) |
| `MAX_PROFILE_BYTES = 262144`, name and token regexes, `DUMP_DIRECTORIES`, `INPUT_DIRECTORIES` | safety-bound (parser and containment) |
| `WORKER_CRASHED = "worker_crashed"`, `WORKER_EXITED = "worker_exited"` | protocol-bound (footer reasons of a dead or vanished worker, not adapter codes); `_QUEUE_POLL_SECONDS` removed (now `dump.queue_poll_seconds`) |
| `_SIBILANT_*`, `_VOWELS` | protocol-bound (English inflection rules; irregulars live in the profile; `-ses` no longer stripped: `houses` -> `house`) |
| bf16 / fp16 rounding in `quantize_threshold` | protocol-bound (torch scalar-compare semantics, experiment above) |
| test thresholds, `MAX_COUNT = 32`, scripted scores | test-only |
| defects | none known |

## Completion report

- **Work completed:** attempt 1: all five deliverables; attempt 2: the three live-run problems (below); attempt 3: review F1-F6 and the docs (Attempt 3 log; its checks and mutants supersede the attempt-2 ones below).
- **Result and evidence (attempt 2, final bytes):** one focused run through `test_slot.py`, `-n 2`, on the four new files plus `test_sam3_adapter.py` and `test_sam_count_route.py`: `292 passed`.
- **Checks (each once, final bytes):**
  - `ruff check`: `All checks passed!`
  - `ruff format --check`: `13 files already formatted`
  - `flake8`: no output (clean)
  - `mypy`, win32 and linux: `Success: no issues found in 293 source files` (CI mypy covers `src/image_correction` only)
- **Mutants** (scratch copy, focused tests, `-n 2`), all KILLED. Attempt 1 (8): `>` to `>=`, dedupe `<=` to `<`, no dtype rounding, band agreement dropped, policy agreement dropped, set binding dropped, postprocessor parity dropped, truncated query reads short. Attempt 2 (6): n1 no `initialize_owned_torch_precision`; n2 `unsupported_precision_baseline` not fatal; n3 `detail` not written; n4 `TorchPrecisionError` not mapped to `Sam3AdapterError`; n5 fatal image without its error line; n6 refusal without the cause chain.
- **Problems and risks:** the bf16 compare experiment ran on CPU only; the live rerun is the real test of the parity assertion (a mismatch fails the image loudly). Three claims have a concept refusal; their route variant is absent, so a policy that needs it withholds the reading. The stand-in model bypasses the real loader (`runtime_loader`) and its own precision check; the new tests cover the run-level ownership, the `torch_tf32_scope` check and the halt.

## not_run

- Live dump rerun (needs the GPU; the PM runs it, below).
- Translation variant (needs the VLM; recorded in the dump header and the markdown).
- fp32 dump and bf16-vs-fp32 comparison (decision 331: out of scope).
- Multi-GPU execution on real devices (CPU stands in for devices in the parallel test: scheduling only).
- Full suite and CI (worktrees never run it; the Ubuntu CI is canonical).
- Hypothesis `explore` profile (the reviewer's job).

## PM run command and expected run time

Stop the SAM serve and any other GPU process first. The profile must sit under `configs/` of the checkout the command runs from: a `--config` under `.tmp/worktrees/` is refused (`Path is not in an approved project directory`). So copy the example to `configs/evaluation/r3-sam-count-sweep.local.yaml` in the main checkout and set its names to the `-r2` ones (`dump.output` and `sweep.dump` = `.../sam-count-dump-bf16-r2.jsonl`, `output_name: sam-count-sweep-bf16-r2`); `inputs.runtime_profile` is `configs/evaluation/r3-count-sam-run.local.yaml`. From the main project root, project `.venv`, `<W>` = the worktree path:

```
PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<W>/src .venv/Scripts/python.exe -B scripts/sam_count_dump.py --project-root . --config configs/evaluation/r3-sam-count-sweep.local.yaml --confirm-live
PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<W>/src .venv/Scripts/python.exe -B scripts/sam_count_sweep.py --project-root . --config configs/evaluation/r3-sam-count-sweep.local.yaml
```

The dump prints one JSON line (exit 0 complete, 1 incomplete, cancelled or failed, 2 refused; a refusal names the file and the failing field) and writes `runs/count-verifier/count-verifier-r3/sweep/sam-count-dump-bf16-r2.jsonl` (it refuses an existing file; the first, failed dump `sam-count-dump-bf16.jsonl` stays as evidence). The sweep needs no GPU and writes `sam-count-sweep-bf16-r2.json` and `.md` beside it. An `image_error` line now carries `detail` (`ExceptionClass: message`).

Expected: 60 images and 172 queries (at most 4 queries per forward), one GPU. Model load about 0.5 to 2 min. The earlier route run took 13 to 39 s per claim, so estimate 10 to 30 min for the dump (the profile deadline is 3600 s). The sweep (420 cells, 190 claims) takes seconds to a minute on CPU. These are estimates, not measurements.

## Attempt 2 log (PM live run of e28c7006 found 3 problems)

1. **Root cause of 60/60 `unsupported_precision_baseline`:** the process never took torch precision ownership (`initialize_owned_torch_precision`, as `cli` and `sam3_worker` do); my tests hid it with the autouse `configured_cudnn` fixture. Fix: `run_dump` takes ownership (entrypoint `cli`, policy = the runtime profile's `allow_tf32`) before any file or adapter, refusing with `DumpRunError` if the process is owned under another policy; `dump_image` maps `TorchPrecisionError` to the typed `Sam3AdapterError`; `unsupported_precision_baseline` is fatal (the run halts at the first image, which keeps its error line). The new tests run unowned (`unowned_process`).
2. **Error text:** `image_error` gets `detail` (class and message, at most 1000 characters; old dumps without it still read); `refusal_text` gives the subject (file), the cause chain and pydantic field paths, never input values; both scripts name the step (`refused at runtime profile <file>: ...`).
3. **Config path:** the run command documents that the profile sits under `configs/` of the main checkout; names are `-r2`; the example `runtime_profile` is `r3-count-sam-run.local.yaml`.

## Attempt 3 log (review tasks/R3_SAM_COUNT_SWEEP_REVIEW.md, `RETURN`)

- **F1 (P2):** `worker` wraps `serve` in `except BaseException`: it records `worker_crashed: <class>: <message>` in `fatal`, sets `halt` and drains the queue to its sentinel. `workers_running()` (no thread alive and nothing fatal yet: `worker_exited`) guards the producer's head check and both put loops; a post-join `done < submitted` check catches a worker that vanished with images unanswered; the footer write is in `try/finally` so the file closes, and the adapters unload before it. Tests (default queue and `queue_depth: 1` + `queue_poll_seconds: 0.01`): a failing writer for image records (footer `failed`, `worker_crashed: OSError`), a failing writer for every record (the `OSError` is raised, every adapter unloaded), a worker that exits at once, a worker that exits while the producer waits (guarded 20 s daemon thread, so a hang fails the test).
- **F2:** `test_a_status_only_difference_to_the_stored_report_is_listed` (the double agrees as built; one stored status changed; exactly one difference).
- **F3:** `dump.queue_poll_seconds` (finite float > 0, required, example 0.25); `_QUEUE_POLL_SECONDS` removed.
- **F4:** honoured, not refused: `dump_image` mirrors the route's `_infer` (`reuse_vision_features` false: `model(pixel_values=...)` per chunk). The header schema is unchanged, so the r2 dump still reads.
- **F5:** `sweep.phrase_policies[].selectable` (strict bool, required, at least one true; `oracle` false in the example). Selection and the folds use the selectable policies only; the non-selectable ones are reported once as `upper_bound_not_deployable` (JSON) and two markdown rows.
- **F6:** private `sam3_adapter` names are now public aliases (`move_tensor`, `select_tensor_rows`, `select_vision_rows`, `sizes_to_tuples`); `singular_of` `-ses` rule narrowed (`houses` -> `house`, `buses` still via the profile table); the `max_candidates` comment reworded. **Accepted, not changed:** `read_dump` does not check that each image holds every planned phrase: a missing query already reads as `None` (unverifiable) in the recount, so it fails closed; a stricter check needs the plan's phrase-to-image mapping in the reader (follow-up if wanted).
- **Docs once:** `scripts/README.md`, `configs/README.md`, `docs/verification.md`, `docs/note/R3-sam3-counting-analysis.md` section 5, `docs/note/README.md` index text. No separate `docs/note/` file: the existing note is the entry. Run-local names stated as such.
- **Checks (each once, final bytes):** `ruff check`: `All checks passed!`; `ruff format --check`: `11 files already formatted`; `flake8`: no output; `mypy` win32 and linux: `Success: no issues found in 294 source files`; one focused run (`test_slot.py`, `-n 2`; mask_rle, sweep_profile, dump, sweep, sam3_adapter, sam_count_route): `318 passed`.
- **Mutants** (scratch copy, focused tests, `-n 2`; a first batch ran against a copy without `scripts/`, so its kills were import errors and were discarded), final: m1 worker `BaseException` -> `KeyError` KILLED; m2 put loop without `workers_running()` KILLED (after adding the waiting-producer test; it first SURVIVED); m3 post-join `done < submitted` -> `False` KILLED (first SURVIVED, same new test); m4 parity drops the status comparison KILLED (the review's M3); m5 select over the full grid KILLED; m6 `reuse_vision_features` ignored KILLED; m7 poll interval hard-coded KILLED.
- **Offline sweep re-run** (`configs/evaluation/r3-sam-count-sweep-r3.local.yaml` in the main checkout, ignored; outputs `runs/count-verifier/count-verifier-r3/sweep/sam-count-sweep-bf16-r3.{json,md}`; the r2 dump and report untouched): baseline `route/t0.5/nodedupe` 5 false attestations / 37 attested positives / 106 claim exact / 20 unverifiable; selected in sample `singular_plural/t0.6/containment0.7` 0 / 42 / 123 / 29; leave-one-entity-out held out 1 / 41 / 120 / 26 (gate met at the limit 1; the `books` fold gives the 1); upper bound (`oracle`, not deployable) in sample 1 / 27, held out 3 / 29 (gate not met). Baseline parity: 6 claims differ (one image, `cups-05`, bf16 batch-shape noise per the review).
- **not_run:** live dump rerun; translation variant; fp32/bf16 compare; real multi-GPU; CUDA compare semantics; full suite and CI; Hypothesis `explore`.
- **Labels.** Current status: above. Already done: above. Next agent: integrate (`implementation-notes.md`, decision 332 and PM files are PM-owned); decide whether to want the stricter `read_dump` phrase check. Must not be repeated: the focused checks and mutants on these bytes.
