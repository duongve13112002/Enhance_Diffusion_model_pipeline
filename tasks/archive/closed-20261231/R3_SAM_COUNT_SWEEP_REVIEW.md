> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SAM-COUNT-SWEEP review (decision 332)

Reviewer `sonnet-sam-sweep-rev` (Claude Sonnet 5.5, effort high), one pass (decision 112), on `git diff r3-batch-20261011 8195789c` (15 files). Nothing tracked was changed except this file. Probes and mutants ran on scratch copies under `.tmp/rev/` (deleted).

**Verdict: RETURN** (one P2 lifecycle defect; everything else is P3 or a doc item). The recount, the dedupe, the bands, leave-one-entity-out and the adapter change are sound.

## Findings

### F1 (P2, lifecycle) A dead worker gives a false `complete` or an endless hang with the model loaded

- **Where:** `src/image_correction/sam_count_dump.py:607` (`writer.write(record)` in the worker's `else:` branch, outside the `try`); the dispatch loop at `:660-668`; the `finally` at `:672-680`.
- **Bug class:** an exception that escapes a worker thread is neither fatal nor visible to the producer. Sibling forms: `writer.write(ImageErrorRecord ...)` in the worker (`:625`), `sizes[work.sha256]` (`:597`), `error_detail` on an odd exception.
- **Reproduction (scratch copy of the test module, `Run` helper, `_Writer.write` patched to raise `OSError("labelled disk full")` for image records, run in a daemon thread, 20 s join):**
  - Default profile (`queue_depth` 4, 3 images, one CPU worker): `run_dump` returns `DumpOutcome(status='complete', images_written=0, images_failed=0, reason=None)` and writes a `complete` footer. The script prints `complete` and exits 0. Only `read_dump(...).complete` (image count) catches it.
  - `dump.queue_depth: 1`: the thread was still alive after 20 s, `unloaded == []`. The producer's `put` loop (`:664-668`) retries on `queue.Full` and only breaks on `cancel` or `halt`, and the `finally` loop (`:672-676`) retries forever. The adapter keeps the model loaded.
  - The live profile has 60 images and `queue_depth` 4, so one write failure (disk full, `fsync` error) on a single-GPU run hangs after the fifth image.
- **Observed vs expected:** a false `complete` and exit 0, or a hang with VRAM held. Expected: footer `failed`, exit 1, adapters unloaded (rule 8 lifecycle; the brief's cleanup on failure).
- **Minimal fix:**
  - Wrap the worker body in `try/except BaseException`: append a `worker_crashed` code to `fatal`, `halt.set()`, and keep draining the queue (as the `halt` branch already does).
  - Make both producer `put` loops also break when no worker thread is alive.
  - Add two tests: a failing writer with the default queue and with `queue_depth: 1`, asserting `failed` and `unloaded`.

### F2 (P3, test gap) Status-only parity differences are untested

- **Mutant M3:** drop `or stored_status != score.status` in `baseline_parity` (`sam_count_sweep.py`). All 38 tests in `test_sam_count_sweep.py` pass, so it **survived**.
- **Impact:** the comparison is dead as tested. Add a case where the candidate count matches and the status differs.

### F3 (P3, configuration) `_QUEUE_POLL_SECONDS = 0.25` is mislabelled "protocol-bound" (`sam_count_dump.py:99`)

- **Classification:** it is a stop-latency timeout (the wait of a blocked `put`), not a wire or parser limit. By decision 315 a timeout is `configurable`. It does not change results.
- **Fix:** a `dump.queue_poll_seconds` profile field with the example value, a refusal test and an override test. Do it in the F1 fix round, since both touch the same loops. Otherwise the PM may accept it as an internal wait and correct the comment.

### F4 (P3, configuration) `reuse_vision_features` is ignored by the dump

- **Where:** `dump_image` always calls `get_vision_features` once per image and reuses it (`:384-399`). Production `_infer` honours `config.reuse_vision_features` (`sam3_adapter.py:333`).
- **Impact:** the live profile has `true`, so today's evidence is unaffected. With `false` the dump would differ from the route silently, which is the "ignored setting" case of the audit gate.
- **Fix:** refuse (`DumpRunError`) when it is `false`, or honour it.

### F5 (P3, design) The `oracle` policy competes in selection and can win a leave-one-entity-out fold

- **Where:** the `cars` fold chose `oracle/band0.4-0.5-0.6/containment0.7` and contributed 2 of the 3 held-out false attestations. Oracle nouns are hand labels, so the policy cannot be deployed.
- **Impact:** the headline held-out row (3 false attestations, gate "no") mixes a non-deployable choice. A deployable-only held-out figure may differ.
- **Fix:** run the folds with the oracle policy excluded (mark it non-selectable in the profile or add a second held-out row), and say so in the markdown.

### F6 (P3, hygiene) Minor items

- `dump_image` imports the private helpers `_move_tensor`, `_select_vision_rows` and `_sizes_to_tuples` from `sam3_adapter`.
- `singular_of` strips `-ses` to `-s` (`houses` becomes `hous`); it is a probe only.
- `read_dump` does not check that each image record holds every planned phrase of the header. A missing phrase reads as "no reading", so it fails closed.
- `dump.max_candidates <= 128` is labelled protocol-bound for `SamQuery`, but the dump never builds a `SamQuery`. It is true only through the route's `max_count + 1 <= 128`. Reword the comment.

## Answers to the brief's questions

### 1. Shared code (`sam3_adapter.py`)

- **Production behaviour: unchanged.**
  - The diff adds `with_runtime` and the module-level `TypeVar T`; `process_batch`, `_infer`, `unload` and the loader are untouched.
  - `with_runtime` takes `_inference_lock` and then `_ensure_loaded` (takes `_load_lock`), the same order as `process_batch`, and `unload` takes them in that order too. No new lock order and no deadlock.
  - Nothing in `src/`, other than the new dump module, calls it.
- **Evidence hashes.** `sam3_adapter.py` is hashed byte for byte (`_files_sha256`, `implementation_sha256`) in four closures:
  - `flux2_private_http.IMPLEMENTATION_FILES` (`:386`): Flux2 private HTTP qualification reports.
  - `gemini_reference_smoke.IMPLEMENTATION_FILES` (`:375`): Gemini reference-influence matrices.
  - `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (`:390`, so also capacity-one and global-edit): images-edit qualification and served-evidence reports.
  - `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (`:498`): Qwen HTTP qualification reports.
- **Already stale at the base.** The last base commits touching the file (`af2e1a6f` 10-14, `d4dec3ab` 10-14, `41fe0186` 10-09) postdate the stored runs in `runs/` (09-23 to 10-01). This change goes stale nothing that was not already stale.
- **What to do:** any evidence meant to bind the merged tree must be produced after the final merge, because this merge changes those four digests again.
- **No pinned digest** of these files exists in `tests/`, `src/`, `docs/` or `configs/`; I grepped for 64-hex implementation digests.
- **Precision ownership.** The dump takes the same `initialize_owned_torch_precision((allow_tf32,), "cli")` as the CLI and the SAM worker before any adapter or file.
  - In a process that already owns it under the same policy it returns the existing marker (`resources.py:531-537`).
  - Under another policy it raises `TorchPrecisionError`, mapped to `DumpRunError` before any file.
  - Inference runs in `torch_tf32_scope`, as `_infer` does.

### 2. Recount correctness

- **Scoring parity.**
  - HF compares `scores > threshold` on the model-dtype tensor (`image_processing_sam3.py:913`). The recount uses the strict `>` on the same stored scores. The dump's kept set equals HF's at the floor (checked per query), and the live dump had 60/60 images.
  - The production adapter keeps at most `max_count + 1` candidates and turns more into `review_required` (`sam3_adapter.py:471-541`); the recount gives `over_limit`. Both are no reading, so they agree.
  - The recount runs the production `sam_reading` and `row_flags`.
  - Totals against the stored `report-sam-v2.json`: exact 106, attested positives 37 and unverifiable 20 equal the stored values (59+47, 20+17, 0+20). False attestations are 5 against the stored 4.
- **The 6-claim baseline difference** (`baseline_parity_differences`). It is one image: the `cups-05` candidate, six claims, phrase `tazas`.
  - Stored count 3; recount 5 (two claims flip to `satisfied`, and one of them is a false attestation, which is the +1).
  - Dump scores for that query: `0.5469, 0.5273, 0.5156, 0.5039, 0.5039, 0.4746`, presence 0.71875. Two candidates sit 0.004 above 0.5.
  - **Cause (reasoned, not reproduced):** bf16 numerical noise at the boundary. The same artifact, dtype, revision, attention and thresholds are in the stored route block. The dump runs up to four phrases per forward (`tazas, taza, cups, cup`), while the route sent the claim's own concept(s), so padding and batch shape differ.
  - The 59 other images match exactly. The tool lists the difference as designed. Consequence: scores within about 0.01 of a threshold are not reproducible across batch shapes, which supports the stability bands.
- **bf16 rounding.**
  - Probe on CPU, torch 2.14: for every representable bf16 and fp16 value in [0,1] and for fp32 random values, `quantize_threshold(t)` gives the same keep set as `tensor > t` for t in 0.1, 0.3-0.9, 0.123, 0.55. Zero mismatches.
  - **Not run:** the CUDA comparison semantics (no GPU). In the live dump, scores that equal a quantized value exist at 0.8, 0.9 and 0.7, and one score of exactly 0.5 sits at the baseline cell. At 0.7 the quantized value is below the nominal one, so both readings agree. Only the 0.8 and 0.9 cells could differ if CUDA does not round the scalar. No stored score equals the quantized 0.3, 0.4 or 0.6, so the selected configurations (t0.6, band 0.5-0.7) cannot be affected.
- **Dedupe.** Greedy in descending score; a candidate is dropped when it overlaps a kept one by more than the threshold. Because a candidate's fate depends only on higher-scored ones, thresholding after dedupe equals deduping the thresholded set. `sam_mask_rle` is right: the run intervals, `encode_array` with a leading 1, empty and full masks, IoU and containment on runs. Mutant `<=` to `<` (the implementer's) was killed.
- **Bands.** `image_count` requires status and count to agree at every threshold of the band; otherwise `review_required`. Policies with several variants need all clean counts equal. A missing query or image is no reading, so it fails closed.
- **Leave-one-entity-out.** Training totals exclude the held-out group exactly (`leave_one_group_out`), the chosen configuration is scored only on that group, and ties go to grid order. No leakage inside the fold. Mutant M1 (include the held-out group) was killed. The grid and criteria are fixed before the run; the only outside-the-fold information is the grid design itself. See F5 for the oracle policy.

### 3. Lifecycle

- **Load and unload.** Adapters load lazily and `unload` runs in `finally` after the join (cancel, deadline, fatal setup error, `KeyboardInterrupt` are tested). The exception is F1.
- **Fatal setup.** `setup_required`, `dependency_mismatch` and both precision codes halt on the first image and keep its error line.
- **Queue.** Bounded by `queue_depth`. Workers drain after `halt` or `cancel`. Hangs only with a dead worker (F1).
- **Partial JSONL.** `read_dump` drops a torn tail and fails closed on any other defect, a repeated image, records after the footer or a second header.
  - A damaged final newline-terminated line counts as torn, which is conservative. `complete` needs a `complete` footer, no errors and every planned image.
  - There is no resume; the output file must not exist (opened with `xb`, so no overwrite).
- **Path containment.** `ProjectPaths.resolve` with approved directories: the dump output and the sweep input and output under `runs/`, the profile under `configs/`. Profile paths are also checked for `..` and drive letters. Refusals leave nothing written and are tested.

### 4. Decision 315 and the configuration audit

Every choice is a profile field with a refusal test: dtype, device, `gpu_ids`, floor, `max_candidates`, `max_queries_per_forward`, `queue_depth`, `max_attempts`, `run_deadline_seconds`, the variants and tables, the thresholds, bands, dedupe, policies, baseline, group pattern, selection order, the false-attestation limit, output paths. Missing fields are refused (`extra="forbid"`, strict types, no defaults).

Retained literals:

| Literal | Class |
|---|---|
| `FATAL_ADAPTER_CODES` | `protocol-bound` (the adapter's own error vocabulary; the set decides which failures stop the run, and not retrying a setup error is a safety invariant) |
| `PRECISION_ENTRYPOINT = "cli"` | `protocol-bound` (vocabulary of `resources.PRECISION_ENTRYPOINTS`) |
| `MAX_PROFILE_BYTES`, `MAX_ERROR_DETAIL`, `max_candidates <= 128` | `protocol-bound` (parser and record bounds; see F6 for the 128 comment) |
| `DUMP_DIRECTORIES`, `INPUT_DIRECTORIES`, `RUNTIME_PROFILE_DIRECTORIES` | `safety-bound` (project containment) |
| `_QUEUE_POLL_SECONDS = 0.25` | wrongly labelled; `configurable` (F3) |
| `cpu` forces `float32` | `safety-bound` (device and dtype compatibility) |

Ignored setting: `reuse_vision_features` (F4).

### 5. Tests and docs

- **Tests.** About 50 tests across four new files cover the behaviour above. The implementer's 14 mutants were killed. My three: M1 killed, M2 (truncated-query check inverted) killed, **M3 survived** (F2). Missing: a worker-failure test (F1), the `reuse_vision_features` refusal (F4). I did not re-run the full set of focused tests on the final bytes (the implementer's `292 passed` stands, run once); I ran only the new test file for the mutants.
- **Docs still missing** (written once at acceptance, so not a defect now):
  - `scripts/README.md`: both scripts, their exit codes and `--confirm-live`;
  - `configs/README.md`: the example profile;
  - a `docs/note/` entry and its index row in `docs/note/README.md` (the index has no mention; `R3-sam3-counting-analysis.md` references the tool);
  - `docs/verification.md`: the offline recount and its limits (translation variant `not_run`, oracle hand-labelled, held-out result);
  - `implementation-notes.md` and the PM files (decision 332, the batch-shape noise at `cups-05`);
  - the example profile: the `r3-count-sam-run.local.yaml` path and the `-r2` names are run-local, so say so in the docs.

## Coverage table

| Dimension | Result |
|---|---|
| Shared adapter change, production behaviour, locks | clean |
| Evidence hash staleness | listed (four closures; already stale at the base) |
| Precision ownership | clean |
| Scoring parity and the 6-claim difference | explained (reasoned) |
| bf16 threshold rounding | clean on CPU; CUDA `not_run` |
| Dedupe and mask runs | clean |
| Bands and policies | clean |
| Leave-one-entity-out leakage | clean (F5 on the oracle policy) |
| Load, unload, cancel, fatal paths | clean except F1 |
| Worker death, hang | **F1 (P2)** |
| JSONL recovery | clean |
| Path containment | clean |
| Decision 315 audit | F3, F4 |
| Tests | F2; no worker-failure test |
| Docs | list above |
| Secrets, `.secrets/` | not touched; no secret handling in the diff |
| GPU, network, paid calls | none |

## Checks run

- Probe `quantize_threshold` against torch (CPU), through `test_slot.py`: 0 mismatches.
- Probe F1 on a scratch copy: two scenarios reproduced.
- Mutants M1, M2, M3 on `test_sam_count_sweep.py` (`-n 2`): killed, killed, survived.
- Read-only analysis of the stored dump, report and sweep JSON in the main checkout.
- `ruff`, `mypy`, the full suite and a live run: `not_run` (the implementer ran them once on these bytes; the live dump is the PM's).
- Scratch `.tmp/rev/` removed; nothing left running.

## Delta re-review (`git diff 8195789c ef948f15`, decision 112 step 4)

**Verdict: ACCEPT.** F1-F6 are fixed and I found no regression in the changed lines.

| Finding | Result |
|---|---|
| F1 (P2) | **Fixed.** `worker` wraps `serve` in `try/except BaseException`: it records `worker_crashed: <class: message>` in `fatal`, sets `halt`, and drains the queue up to its own sentinel. `workers_running()` is checked before every image and on every `queue.Full` of the producer. The sentinel loop breaks when no worker is alive. After the join, `done < submitted` with no cancel gives `worker_exited`. Adapters unload, the footer is `failed`, and `writer.close()` is in a `finally`. The tests cover default queue and `queue_depth: 1` (a write error in the worker, a vanished worker, a vanished worker while the producer waits, a writer that cannot close), all with a bounded join. |
| F2 | Fixed: `test_a_status_only_difference_to_the_stored_report_is_listed` (the M3 form). |
| F3 | Fixed: `dump.queue_poll_seconds` is required and validated (`gt=0`), is in the example, and has an override test (`timeouts == {0.5}`). |
| F4 | Fixed: `reuse_vision_features` from the runtime profile is honoured (`pixel_values` path when `false`), with a test. |
| F5 | Fixed: `selectable` is a required policy field. Selection and folds use selectable policies only. The oracle is reported once as `upper_bound_not_deployable`, and at least one selectable policy is required. |
| F6 | Fixed: public `move_tensor` and similar aliases in `sam3_adapter.py` (additive), `-sses/-zzes` plural rules with tests, and the `max_candidates` comment. |

**Mutants (F1 only, scratch copy, `test_sam_count_dump.py`, `-n 2`):**
- MA, which drops the `fatal.append` of a crashed worker: killed (2 tests failed).
- MB, which drops the `done < submitted` check: killed (1 test failed).

**Checks:** on the unchanged committed bytes, `test_sam_count_dump.py`, `test_sam_count_sweep.py` and `test_sam_count_sweep_profile.py` gave 165 passed (`-n 2`, through `test_slot.py`). `ruff`, `mypy` and a live run: `not_run`.

**Note, not blocking:**
- The F4 note on `sam3_adapter.py`: the extra public aliases add 7 lines to the file, so the four closure digests change once more than counted before. The same rule applies: regenerate bound evidence after the final merge.
- Scratch `.tmp/rev/` removed.
