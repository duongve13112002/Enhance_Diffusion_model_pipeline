> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES B1 review (fresh Claude Sonnet 5.5 reviewer, decision 243; Gemini pass after quota reset)

Reviewed `73063dc0` against `a0b43de8` in the `r3-service-resources` worktree. Read-only role: no code edits, no Git writes, no network, GPU or paid calls.

## Step 0 (read-only role)

- Unknowns: (1) whether the committed admission is enforced anywhere at load time; (2) whether `warm` is bound to an approved block for embedding; (3) whether the nine re-pinned digests moved only because of B1; (4) whether the two "pre-existing" failure groups fail identically at the base.
- Plan and finish line: read the diff and the B1 task sections; run the B1 delta test files once; run 3 reviewer mutants; rebuild the base commit from `git show` into a scratch tree and run the claimed pre-existing failures and the nine profile digests there; report P0-P3 with a coverage table.
- Questions for the PM: none blocking. The `warm` decision (F1) is the one that needs a PM answer.

## Evidence run

| Check | Result |
|---|---|
| B1 delta test files (30 files, `-n 2`, one run through the limiter) | `1673 passed, 7 skipped` (skips: transformers 5.19.0 venv, POSIX symlink/ownership, Windows symlink privilege) |
| Mutant R1 `resource_admission.admit_static` `need > total` -> `need >= total` | killed (`test_a_single_claim_fits_at_equality_and_is_refused_one_byte_over[1]`) |
| Mutant R2 DINO `refuse_removed_resource_keys` call removed | killed (`test_pre_resources_keys_are_refused_by_name[device_ids-...]`) |
| Mutant R3 DINO CUDA capability table accepts `warm` | killed (`test_cuda_capability_refusals[... unload=warm]`) |
| `test_b3_response_boundary::test_typed_shapes_...` at the base tree | fails identically at `a0b43de8` (`warm` extra item in `EditorServiceConfig`); confirmed pre-existing |
| Four `test_smoke_*` rows (`test_image_generation`, `_fix_round`) at the base tree | fail identically (`AttributeError: preflight_profile`, `scripts/qwen21_generation_smoke.py:44`); confirmed pre-existing |
| `test_auto_reference_off_golden` at the base tree | **fails at `a0b43de8` already** (dev: actual `12a572eb`, pin `223b23d1`); see F2 |

Base tree: copy of the worktree `src/tests/configs/prompts/contracts/scripts/tasks` with every file of `git diff a0b43de8 73063dc0` restored by `git show a0b43de8:<path>` (76 files). No `git archive`, no checkout.

## Findings

### F1 (P2, reproduced): embedding accepts `lifecycle.unload: warm` with no approved `warm_pool` binding

- `src/image_correction/embedding_resources.py:21` and `:27`: both embedding capability tables list `unloads={"on_drain", "warm"}`. `check_warm_binding` (`resource_admission.py:294`) has no caller outside its own test (`grep` over `src` and `tests`), and the embedding settings have no `warm_pool` block.
- Input: `embedding_resource_block([0], share="time_shared", idle_timeout_seconds=7200.0)` inside an otherwise valid standalone `embedding` payload. Observed: loads, `managed.idle_timeout_seconds == 7200.0`, model stays resident 2 hours past queue drain (`managed_embeddings.py:622-627` honours it) on a `time_shared` GPU. This is pinned as expected behaviour by `tests/unit/test_embedding_resources.py:110` (`test_a_warm_lifecycle_has_no_source_idle_ceiling`, passes in the delta run) and `:355`.
- Expected (task Q5 proposal, design decision 3 at task line 497, CLAUDE.md section 8 "a warm pool needs an explicit, user-approved profile"; the existing editor and SAM paths refuse a warm pool on a shared GPU unless `shared_gpu_residency: allow`, `config.py:822-825`, `5686`): `warm` refused without the approved block. The implementer reversed design decision 3 at task line 519 ("PM decision pending"), but the brief's check list and Q5 both say refuse.
- Impact: the removed `le=600` ceiling plus the missing binding turns a bounded idle timeout into unapproved, unbounded residency, including on a shared GPU where it also delays the other `time_shared` holders for the whole idle period (reasoned: the lease is held while the worker is resident; lease timeout 30 s).
- Minimal fix: drop `"warm"` from both embedding tables and change the two tests to a refusal row (the committed profiles all use `on_drain`, so nothing else moves); or, if the PM wants warm embedding, wire `check_warm_binding` to an embedding `warm_pool` block and add the shared-GPU residency refusal.
- Bug class: unapproved resident model (lifecycle). Siblings probed: DINO (table is `on_drain` only, mutant R3 killed), editor/SAM warm paths (bound to `warm_pool`), `knowledge.embedding` managed branch (same `validate_embedding_resources`, so same acceptance).

### F2 (P2, reproduced): the nine re-pinned digests did not move only because of B1; the migration notes mis-attribute them

- Probe (`runtime_config_sha256`, first 8 hex) at the base tree versus the head:

| Profile | pin at `a0b43de8` | actual at `a0b43de8` | actual at `73063dc0` (new pin) |
|---|---|---|---|
| dev | 223b23d1 | 12a572eb | 439970f5 |
| linux-h200 | 193d2861 | 4a1dd215 | c55633fb |
| services/correction.example | 047f4d09 | 12a8bd9a | 12a8bd9a |
| external-vllm-omni-flux2-klein-9b | 08450b40 | 0b36f8c9 | eac59c8f |
| external-vllm-omni-flux2-klein | 659e1e1a | 3031c7f2 | 8ca56aa1 |
| r1-c06 | 8c447ff6 | 4218adb0 | 42e42a08 |
| r1-gemini | e4d169d3 | 1f4493ad | bc791bd6 |
| r1-private | d7ab44dc | 7bebeeda | 273986a4 |
| r1-white-mug | 4c831e6a | bc928ae8 | 7743abe1 |

- Observed: all nine pins were already stale at `a0b43de8`; `test_auto_reference_off_golden.py:140-143` lists those stale pins as "pre-change digests". `correction.example.yaml` has no B1 key and its digest is identical at base and head (`12a8bd9a`), yet its pin is rewritten and the comment says "all nine pins are recomputed" because "every profile declares" `resources`. The task's U11 line 589 repeats "all nine profiles changed".
- Cause (reasoned, not bisected): S4 `b19684c3` added the required `scaling` block to every committed profile (`scaling` is in the identity payload); the golden test was last edited at `f68db715`, before S4, and was not in S4's focused runs. B1's re-pin silently absorbed the S4 delta.
- Impact: the "old-digest" half of the U11 list is wrong for 9 profiles: reviewed authorizations bound to the real base digests (above) are stale because of S4 and B1 together; nothing records the S4 part, and a reader trusting the comment believes eight digests moved once.
- Minimal fix (documentation only): replace the comment and U11 line with the real base digests above, state that correction.example moved with S4, not B1, and add S4's `scaling` effect to the stale-scope list. No code change; the new pins themselves are correct for the head (the test passes there).
- Bug class: evidence-binding honesty (stale baseline absorbed by a re-pin). Siblings probed: `test_evidence_hash_scopes` (green on head), implementation manifests (5 modules added, listed in U11), `config_sha256` of the 20 changed profiles (listed).

### F3 (P2, reasoned): retained DINO ceilings are not classified; one ceiling is labelled protocol-bound against U10

- `DinoSettings` is a changed class. Its retained source ceilings are absent from "Retained literals in the changed path" (task lines 556-562): `max_batch_size le=64` (`config.py:5118`), `batch_window_seconds le=1.0`, `max_queue_depth le=4096`, `max_images_per_request le=64`, `request_timeout_seconds le=3600`, `close_timeout_seconds le=3600` (lines 5118-5126). CLAUDE.md section 5 requires every retained literal in the changed path to be classified; decision 315 names limits and timeouts as profile values with no source ceiling. The embedding equivalents are listed as `defect`; the DINO ones are simply missing.
- `GpuSharingSettings.lease_timeout_seconds le=3_600` (`config.py:638`) is called `protocol-bound` (task line 557) while U10 (task line 31) lists it as a `defect` to remove in the migrating batch. The new `gpu_lease.lease_timeout_seconds` is documented as ceiling-free, but the derived view still refuses > 3600 s, so the key has an effective source ceiling.
- Minimal fix: add the DINO ceilings to the `defect` row (or remove them in a named batch) and relabel the lease ceiling `defect (B2 removes)` or cite the wire basis. No behaviour change needed in B1.
- Bug class: unclassified literal (audit gate). Siblings probed: embedding ceilings (classified), `max_length_tokens le=32768` (artifact-bound, honest), `workers_per_gpu` (F4).

### F4 (P3, reasoned): `workers_per_gpu == 1` is a capability limit labelled safety-bound

- Reason holds in code: `dino_service.py:177-223` indexes `device_ids[slot]` for `slot in range(worker_count)`, so `workers_per_gpu > 1` would raise `IndexError`; the lease is one lock per GPU (`gpu_lease.py` `_held` per index) and the DINO load asserts `memory_allocated == 0` per device. Refusal is by name (`exactly one worker per device slot`) in DINO and embedding; tests pass (`test_dino_refuses_a_second_worker_per_gpu`, `test_embedding_refuses_a_second_worker_per_gpu`).
- It is a limit of today's schedulers, not a safety invariant, and the key admits one value (the pattern decision 315 warns about). The audit already says "PM decision pending", which is honest. Acceptable for B1; the nearest label in the allowed vocabulary is safety-bound. Fix if the PM prefers: record it as a service capability in the audit row.

### F5 (P3, reasoned): CPU DINO `release_proof: process_exit` is a label with no check

- `dino_backend.py:444-476`: on CPU `_baseline` is unset, so `_close_sync` clears the model, runs `gc.collect()` and `_release_host_working_set()`; nothing proves release and the process does not exit at drain. The block is honest only as the weakest claim (the task discloses "inert"). `claim_from_resources` returns `None` for a CPU block, so admission is unaffected. No outcome is wrong; note only.

### F6 (P3, reasoned): twelve full profiles keep a `knowledge.embedding` that `knowledge-serve` now refuses, plus a dead listener

- `knowledge.embedding_service` has no consumer outside `config.py` validators, port and key-file ownership (`grep` over `src`). `embed-serve` reads `embedding.api`. `knowledge-serve --config dev.yaml` (and the 11 other managed profiles) now fails with `knowledge_service_setup` by design (decision 364(3), `test_knowledge_serve_refuses_an_in_process_managed_embedding`).
- Verdict on the known-defect row: acceptable. It hides no served-path regression: the served embedding path is the standalone section (`embedding_server.py:544`, key file from `api.inbound_api_key_file` at `:558`, tests green), and the removed behaviour is the decision-364(3) removal. The cost is that the 12 full profiles describe a service they cannot serve until the B3 split; the task discloses this at lines 517 and 525.

## Coverage table

| Dimension | Result |
|---|---|
| Admission (373): `workers x (budget + reserve)` per GPU | Clean. `need_bytes` (`resource_admission.py:154-156`) is correct; Python ints cannot overflow. `test_service_resource_admission` pins x1/x2/x3, equality, one byte under and over, fits-only-at-1, mixed shares (both phases, idle contexts), exclusive alone, `admit_free` at equality and one under. Mutant R1 killed. `admit_static` is not called at profile load or by any service in B1 (B2 wires the host profile); `admit_free`/`allocator_fraction` are used by both DINO and both embedding backends at load |
| Old keys refused by name, no fallback | Clean. DINO (6 keys) and embedding (7 keys) validators run before the model check; tests per key; mutant R2 killed. Missing new keys: `resources`, `gpu_lease` (DINO), `resources`, `gpu_lease` (`KnowledgeEmbeddingSettings`), `engine`, `api` have no defaults and the missing-key tests pass |
| Decision 315 ceilings | F3 (DINO list unclassified; lease ceiling label). Removed ceilings verified gone: `worker_count`, `device_ids`, `cpu_threads`, `idle_timeout_seconds`, `idle_ram_tolerance_bytes`, `resource_probe_timeout_seconds` |
| `workers_per_gpu == 1` classification | F4 |
| Lifecycle: DINO | Clean. `on_drain` + `allocator_zero` only (mutant R3 killed); `_close_sync` fails closed on `memory_allocated != 0`; lease released in `_close_sync` |
| Lifecycle: embedding | F1. `allocator_zero` close proof fails closed for both backends (delta tests); `warm` accepted unbound |
| CPU DINO `process_exit` | F5 |
| Migration honesty / U11 | F2. Profile counts (20 changed profiles) and the 5-module manifest growth match the diff |
| Standalone `embedding` section | Clean. `EmbeddingServiceSettings` (admission <= scheduler concurrency, equality allowed; deadline >= inference deadline; image-carrying body; enabled listener; managed provider) with refusal tests; `STANDALONE_SECTIONS["embedding"] = {"embedding"}` makes a foreign or missing section fail; ports, key owners, GPU sections and component paths cover the section |
| `knowledge.embedding_service` known defect | F6, acceptable |
| Pre-existing failures | Both groups confirmed at the base tree; the golden test is a third base failure not listed by the task (F2) |
| Tooling | Not rerun by design (no concrete suspicion). Reviewer scratch removed |

## Verdict: RETURN

Three P2 findings, all cheap, none touching committed-profile runtime behaviour: F1 (a code decision on `warm` plus two test rows), F2 and F3 (documentation and audit corrections only). Re-review only the delta: F1 refusal (or the `warm_pool` binding), the corrected F2 comment and U11 lines, the F3 audit rows.

## Delta re-review (fix round 1)

Delta `31c51fc0..cfa257a7` (12 files). Fresh Sonnet 5.5 reviewer, read-only; Gemini out of quota (decision 243).

**Step 0 (read-only):** unknowns: whether any path keeps an embedding model resident after drain; whether the F2 claim is true; whether the DINO table is complete. Plan: read the diff, check the lifecycle validators, run the seven changed test files once, two mutants, remove scratch. Finish line: F1-F3 each fixed or not, plus a verdict.

### Evidence

| Check | Result |
|---|---|
| Seven changed test files (`test_embedding_resources`, `test_managed_embeddings`, `test_embedding_gemma2_config`, `test_b3_cluster_smoke`, `test_b3_best_effort`, `test_auto_reference_off_golden`, `test_wp12_service_boundary`; `-n 2`, one run, limiter, worktree cwd, `image_correction` origin = worktree `src`) | `683 passed, 2 skipped` (POSIX ownership and POSIX symlink probe, both win32 skips) |
| Mutant A: CUDA embedding table re-admits `warm` (scratch copy) | killed (`test_a_warm_lifecycle_is_refused_until_a_warm_pool_block_exists[exclusive-5.0]`) |
| Mutant B: CPU embedding table re-admits `warm` | killed (`test_a_cpu_warm_lifecycle_is_refused_too`) |
| ruff, mypy | not rerun (no concrete suspicion) |

### F1: fixed

- `embedding_resources.py:22,28`: both tables are `unloads={"on_drain"}`. `check_capabilities` (`resource_settings.py:147`) runs from `validate_embedding_resources`, which both `ManagedEmbeddingSettings.model_post_init` (`managed_embeddings.py:136`) and the profile-side managed branch (`config.py:4814`) call, so the refusal holds at profile load and in the runtime DTO alone (test `test_the_runtime_settings_refuse_a_warm_lifecycle_on_their_own`).
- No resident path remains for a valid profile: `ResourceUnload` is `Literal["on_drain","warm"]` (other spellings fail validation), and the lifecycle validator (`resource_settings.py:49-55`) requires `idle_timeout_seconds` exactly when `warm`, so an idle timeout without `warm` is refused (row at `test_embedding_resources.py:195`). `on_drain` therefore always yields `idle_timeout_seconds == 0.0`. Grep over `configs/**/*.yaml` finds no `unload: warm`.
- The scheduler idle-wait branch (`managed_embeddings.py:625-630`) is still in production code but reachable only by a test `model_copy` that bypasses validation (P3 note, not a defect).

### F2: fixed (documentation)

- Reasoned, confirmed with git: `test_auto_reference_off_golden.py` was last edited at `f68db715`, which is an ancestor of S4 `b19684c3`, which is an ancestor of base `a0b43de8`; S4 added the `scaling` block to `dev.yaml` (absent at `b19684c3^`, present at `a0b43de8`). `runtime_settings_identity_payload` (`config.py:10110`) hashes the full `model_dump`, so `scaling` changes the digest. `correction.example.yaml` is byte-identical at `31c51fc0` and `a0b43de8`, so B1 did not move it. The nine real base digests in the comment and in the U11 bullet (task line 606) match the first review's reproduced table. No probe rerun (the first review's probe is `reproduced`; the head pins pass in this run).
- The U11 bullet states that the re-pin absorbs S4 and lists the stale scope. Fine.

### F3: fixed (classification)

- `DinoSettings` (`config.py:5097-5128`) has eleven `le=` ceilings; the new table has all eleven. Classes: `dimensions le=1536` artifact-bound (checkpoint width); `norm_epsilon`, `max_image_pixels`, `max_image_bytes`, `max_patch_tokens` safety-bound (numerical, decompression and body guards; defensible, `max_patch_tokens` is the weakest); six `defect` rows (`max_batch_size`, `batch_window_seconds`, `max_queue_depth`, `max_images_per_request`, `request_timeout_seconds`, `close_timeout_seconds`), each with an owner and "PM decision pending user review".
- The `le=3600` lease timeout is relabelled `defect (B2 removes)` in the task file (line 557) and `implementation-notes.md`, matching U10. Nothing is hidden: the follow-up is listed in both the task file and the notes.

### Extra fix: the three `test_wp12_service_boundary` tests

- They still test their boundary: key to gateway actor, fail-closed absent key file, bearer 401 matrix, public `/health`, docs routes. The knowledge half builds from `dev.yaml` with the injected never-load factory (an `AssertionError` would fail the test if a model loaded); the embedding half builds from `configs/services/embedding.example.yaml` with `inbound_api_key_file` set. The example's HTTPS listener is replaced by plain loopback in the payload only (key probe, not a TLS probe; stated in the test comment). `gpu_lease.mode == "dedicated"` is a stricter assertion than the old `None or host_lease`.
- No production code changed for them: the source diff is `embedding_resources.py` (two table entries and the docstring) and the `managed_embeddings.py` docstring only.

### New findings

- **P3 (reasoned), `tasks/R3_SERVICE_RESOURCES_TASK.md:574`:** the text says "The five `defect` rows" but the table has six. Wrong count only; fix the word.
- **P3 (reasoned), `max_patch_tokens le=65_536` labelled safety-bound:** the reason (bound on the returned tensor) is closer to a deployment memory choice than a security invariant. Acceptable; the PM may move it to the `defect` rows in the follow-up batch.
- No P0-P2. No regression in the changed lines.

### Coverage (delta)

| Dimension | Result |
|---|---|
| F1 refusal, siblings (idle without warm, spellings, runtime DTO, CPU, committed profiles) | Clean |
| F2 evidence honesty | Clean |
| F3 classification, hidden defects | Clean (P3 notes above) |
| wp12 boundary tests | Clean |
| Lifecycle / configuration audit row | Row updated ("embedding: `on_drain`; `warm` refused"), refusal tests green |
| Scratch | Removed (`.tmp/r3-review2` deleted); no processes started |

**Verdict: ACCEPT.** F1-F3 are fixed; two P3 notes are non-blocking. F4/F5 and the ceiling follow-up stay PM decisions.
