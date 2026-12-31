> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES B4 review

Reviewer: Sonnet 5.5, fresh, read-only. Range `e3a8a804..8338bc6c` (38 paths). Decisions 112, 130, 315, 371, 373, 411, 413, 414; R-254, R-255, R-261. Single pass (decision 112).

**Step 0 (read-only role).** Unknowns: none blocking. Plan: read the diff of the pool, loaders, host set, admission, both member models and backends; run the changed and new tests once; reproduce candidate defects with labelled doubles under `.tmp/b4-review/`; at most 3 mutants on a scratch copy. Finish line: findings with severity and evidence, coverage table, READY or RETURN.

## Verdict: RETURN

Three P2 defects with a concrete wrong outcome (F1, F2, F3). Everything else is P3 or a labelled residual. The removed-client work, the capability tables, the refusal tables and the evidence rebinding are clean.

## Findings

### F1 (P2, reproduced): pool members listed in a host file become ghost lease peers, so the warm pool never stays warm

- Bug class: protocol vocabulary mismatch (host-file kinds vs lease-protocol labels).
- Where: `src/image_correction/host_service_set.py:188` (`peer_lease_labels`); consumer `src/image_correction/concept_model_pool.py:474`.
- Input: a host file that lists `reranker` and `restorer` (which `validate_pool_host_members` explicitly allows, "both or neither"), with the warm pool whose own label is `concept-models` (`CONCEPT_POOL_LEASE_LABEL`).
- Observed (probe `.tmp/b4-review/probe_peers.py`): own label `concept-models`; peer labels `('editor', 'embedding', 'reranker', 'restorer', 'sam3', 'vlm')`. `ExecutionGpuLeases.peers_ready()` requires a `protocol-<label>` file for every peer. Nobody publishes `protocol-reranker` or `protocol-restorer` (the pool publishes only `protocol-concept-models`), so `peers_ready()` is never true.
- Expected: the pool's members are not peers of the pool. Warm residency (`peers_ready() and not contended()`) works on a host that lists the members.
- Impact: on the only layout where the host file lists the members, the pool silently falls back to on-demand load/unload for every request (or refuses warm residency). That is the H200 warm profile's purpose.
- Minimal fix: in `peer_lease_labels`, drop `POOL_MEMBER_KINDS` and compare with the pool's own label (or map both kinds to `concept-models` before subtracting). Add a test with a host file that lists both members and asserts `peers_ready()` can become true.
- Siblings probed: `embedding`, `sam3`, `vlm`, `editor` labels are single-owner and fine. A host listing neither member is fine (the committed files). A host listing only one member is refused by `validate_pool_host_members`.

### F2 (P2, reproduced): the allocator-zero release proof is skipped on a failed load

- Bug class: release proof bypass on the failure path (lifecycle).
- Where: `src/image_correction/concept_model_pool.py:531-546` (`_starter`, `except BaseException` at 539) and `:571` (`_prove_allocator_zero`).
- Input and observed (probe `.tmp/b4-review/probe_pool.py`, labelled doubles):
  - S1, on-demand, loader raises after allocating (allocator reads 123456): `_starter` releases the host lease in its `except` before any proof. Output: "PEER ACQUIRED THE GPU while allocator reads 123456".
  - S2, warm, same failed load: the failed member's own reservation is still in `_reserved`, so `_prove_allocator_zero` returns early at the `self._backends or self._reserved` guard. Trace: `lease:acquire`, `lease:release`, no probe call, final allocator 123456.
- Expected: a failed load that left bytes allocated must not give the GPU to a peer. The decision-373 proof (probe is integer 0, else keep the lease) holds on every release path, not only on a clean stop.
- Impact: a peer service loads onto a GPU that still holds the failed member's tensors. This is the exact hazard the proof exists for (OOM of a peer on the 8 GB board, or a wrong budget on H200).
- Minimal fix: run the probe before `lease.release()` in the starter's `except` path (raise `ConceptModelPoolError` and keep the lease on a non-zero reading), and have `_prove_allocator_zero` exclude the stopping member's own `_reserved` entry from the guard. Add one test per path (failed load with non-zero allocator keeps the lease).
- Siblings probed: clean stop (proved, tested), stop after a backend close error (proved), cancellation during load (same `except BaseException` branch, same gap), pool close with members still resident (guard works, no residents).

### F3 (P2, reasoned; narrow): member `gpu_lease` timeout and `host_service_set` are validator-only, but the audit row calls them configurable

- Bug class: configuration key with no runtime effect on the path it names.
- Where: `src/image_correction/pool_member_resources.py` (lease validation) and `src/image_correction/concept_model_pool.py:175-178`. The actual lease wait uses the pool's own `gpu_sharing.lease_timeout_seconds`.
- Input: member profile with `gpu_lease.lease_timeout_seconds: 5.0` while the pool profile says 60.0.
- Observed: the member value is validated (must be below its load timeout) and never read by the wait. The pool wait is 60 s. Changing the member key changes nothing at run time.
- Expected: either the member key governs its wait, or the key is checked against the pool's value, or the audit classifies it as validation-only with the reason.
- Impact: a deployer tuning the member profile believes the wait changed. This is the decision-315 "ignored setting" failure in the gate ("an ignored setting fails the task").
- Minimal fix: compare the member's timeout and host set with the pool's in the pool's `lease_terms` check and refuse a mismatch with a message naming both values. Alternative: classify as `test-only`/validation-only in the audit table and say so in `configs/README.md`.

### F4 (P3, reproduced S3): a STOP_FAILED member holds the host lease and blocks the other member

- Bug class: lifecycle, manager contract.
- Input: transient non-zero allocator reading when the restorer stops. The restorer becomes STOP_FAILED and keeps the lease, as designed.
- Observed: a following reranker use fails with `GpuLeaseTimeoutError` although the allocator now reads 0. The restorer's next use (or pool close) reaps it.
- Expected: acceptable by the manager's contract (a failed stop keeps the lease), but the reranker error does not name the stranded restorer.
- Minimal fix: reap STOP_FAILED members of the same pool at the start of any member acquire, or name the stranded member in the timeout message.

### F5 (P3, reproduced by mutant M3): no test for a `False` probe answer

- `type(allocated) is not int or allocated != 0` is tested with strings and negatives but `False` (a bool, equal to 0) is not in the parametrized answers. Mutant M3 (`type(...) is not int` replaced by `isinstance(..., int)`) survives.
- Minimal fix: add `False` (and `True`) to the parametrized probe answers in the pool test.

### F6 (P3, docs)

- `configs/README.md:314` says "Every member must reference the same host set and lease directory", but pool members carry `host_service_set: null` in the committed profiles, so the sentence is false for them.
- Docs describe the release proof as covering "every release"; see F2 for the failed-load gap. Reword after the fix.

### F7 (P3, labelled residual, not blocking)

- The warm pool's 12 GiB co-residency (H200) is not summed with peers' budgets by `admit_static`, which models the two members as alternating phases for time-shared members and counts the idle context per member (two contexts for one process, conservative). The pool's own `vram_budget_bytes` and contention yield bound it. Record it as a residual in the audit note; the H200 has the margin and the 8 GB board lists no member.

## Deviation judgments

| Deviation | Judgment |
| --- | --- |
| (a) pool-level `allocator_zero_on_drain` instead of per-backend `allocator_zero` | Justified: the proof needs both members drained, a per-backend proof would read the other member's allocations. Subject to F2. |
| (b) committed host files list no member | Accepted. Arithmetic checked: DINO plus both members is about 9 GiB against 7.96 GiB. Budgets not shrunk. But F1 shows the listed layout is untested end to end. |
| (c) single-value `workers_per_gpu`, `share`, `cap` as protocol- or safety-bound | Acceptable: same capability-table pattern as embedding and OCR; refusal tests exist. |
| (d) `lease_timeout_seconds < load_timeout_seconds` as a member rule | Not new: the existing shared rule in `config._validate_gpu_sharing`. See F3 for the key's effect. |

## Coverage table

| Dimension | Result |
| --- | --- |
| Release proof (clean stop, close error, non-int, negative, str) | Clean; M1, M2 killed |
| Release proof (failed load, cancellation) | F2 |
| Release proof (STOP_FAILED reap) | F4 |
| Admission (`admit_free`, boundary, per-device `max_memory`) | Clean; boundary tests exist |
| Admission (`validate_pool_host_members`, `admit_static`) | Clean for the committed layout; F1 for the listed layout |
| H200 12 GiB residual | F7 (labelled) |
| Removed client and keys | Clean: no remaining readers; every old key refused by name with the new home |
| Configuration audit: every new key in every committed profile | Clean; override and refusal tests exist, no clamp |
| Configuration audit: member lease timeout / host set | F3 |
| Single-value fields classification | Clean (deviation c) |
| Evidence: 16 stale hash scopes, two new `config_sha256`, golden digests | Clean: scope hashes are computed dynamically; golden and manifest tests pass with unchanged pins; no re-pin needed |
| Docs match code | F6 |
| Lifecycle and cleanup (stop of members, no leaked processes) | Clean except F2/F4 |
| Security and secrets | Clean: no credential read, no network, no global cache path |
| Tests | Good coverage; gaps F1, F2, F5 |
| Hypothesis explore | Clean (294 passed) |

## Mutants (scratch copy, import origin verified under the scratch tree)

| Mutant | Change | Result |
| --- | --- | --- |
| M1 | `allocated != 0` to `allocated < 0` in `_prove_allocator_zero` | killed |
| M2 | drop the `self._reserved` condition in the guard | killed |
| M3 | `type(allocated) is not int` to `not isinstance(allocated, int)` | survived (F5) |

## Checks run

- Run 1: changed and new test files via `test_slot`, `-n 2`, `ANTHROPIC_*` cleared: 1094 passed, 2 warnings.
- Explore: `--hypothesis-profile=explore` on the three files with property tests: 294 passed.
- Run 2: golden digests, hash scopes, r1 manifests, reader inventory: 156 passed.
- Probes: `probe_peers.py` (F1), `probe_pool.py` (F2, F4), labelled doubles only.

## Not run

GPU or real CUDA allocator probe (`cuda_allocated_bytes` untested against a device), Linux, the full suite, Ruff and mypy (author's run accepted), any network or paid call.

## Next agent

Current status: RETURN. Done: full review. Must do: fix F1, F2, F3 and add the tests named; optionally F4-F6. Must not repeat: the 1094/156/294 runs on unchanged bytes; re-review only the delta.

## Delta review (fix round 1)

Reviewer: Sonnet 5.5, fresh, read-only. Range `8338bc6c..4b8b4152` (16 paths; source, scripts, two test files, docs). Decision 112 step 4: only the listed findings and the changed lines.

### Verdict: READY

All of F1-F7 and Gemini 1-3 are fixed or classified as claimed. No P0-P2 defect in the delta. Two P3 observations (neither blocks).

### Per-finding verdict

| Id | Verdict | Evidence |
| --- | --- | --- |
| F1 | Fixed | `host_service_set.py:206-210` maps `reranker`/`restorer` to `CONCEPT_POOL_LEASE_LABEL`, then subtracts the caller's own label. The pool (own label `concept-models`) has no peer from its members; sam3, editor and the execution manager see one peer, `concept-models`, which the warm pool publishes (`concept_model_pool.py:486`, label from the same constant). The real-file-lease test passes. |
| F2 | Fixed | See the path table below. |
| F3 | Fixed | The member `host_service_set` must be `null` (refused by name, both members). `lease_terms` (mode, directory, timeout) of each member must equal the pool's in `load_pool_profiles` (the only runtime consumer: `knowledge_server.py:348`) and in `rerank_pool.py`; the message names both. `restore_prompts.py` still builds its lease from `settings.gpu_sharing` (`gpu_sharing_view`, `host_service_set` null works there); the CLI tests pass. No committed profile carries a member `host_service_set` other than `null` (grep). |
| F4 | Fixed (by design: refuse, not unblock) | `_refuse_stranded_peer` runs before `manager.acquire`, so no lease is taken and nothing waits; it names the stranded member; the stranded member itself is not refused (`other != name`), so its own next use or `aclose` reaps it and repeats the proof. Mutant B (drop `other != name`) is killed. |
| F5 | Fixed | `False` is in the probe answers; the review's M3 form is now killed (author M2, and `[False]` rows ran green here). |
| F6 | Fixed | `configs/README.md` and `docs/gpu-execution.md` match the code ("before the lease is handed back", member `host_service_set: null`). |
| F7 / G2 | Residual, truthful | Recorded in `implementation-notes.md`; the H200 margin and the 8 GB host without members hold. |
| G1 | Fixed | The two unreachable `len(device_ids) != 1` checks are gone; the member profile refuses two GPU ids (`validate_pool_member_resources`) and `device_ids[0]` is the only device. |
| G3 | Kept, accepted | The family compare is the artifact pin's reader for the config-effect detector; P3. |

### F2: every release path

| Path | Proof before the release? |
| --- | --- |
| On demand, clean stop | Yes: `_stopper` runs `_prove_allocator_zero` and only then `_held.pop(...).release()` (`concept_model_pool.py:558-561`). |
| On demand, load fails, times out or is cancelled | Yes: `_starter` keeps the lease in `_held` from acquisition (`:537`) and has no `except` release; the manager's cleanup `stop` (`resources.py:773`, shielded) probes first. Non-int/non-zero/raising probe leaves `STOP_FAILED` with the lease in `_held`. |
| On demand, lease wait itself fails | No lease exists; `name not in self._held` skips the probe (correct: nothing to release). |
| On demand, close raises | The close error is raised before the proof and before the release; lease kept. |
| Warm, clean stop / failed / cancelled load | The manager drops the host lease only when every record is `STOPPED` (`_drop_gpu_lease`); a stop whose proof raised settles `STOP_FAILED`, so the lease stays. The stopping member's own reservation no longer disables the probe (`:583`); other members' reservations still do. |
| Warm, `aclose` | `_close` reaps through the same stopper; `_drop_gpu_lease` is again guarded by `_all_stopped`. |
| Retry of a stranded member | Repeats the probe (`acquire` on `STOP_FAILED` re-runs `_finish_stop`). |

### Class sweeps

- F1 (host kind vs published lease label): the pool kinds are fixed for every reader of `peer_lease_labels` (pool, editor, sam3, execution manager). `sam3`, `editor`, `vlm`, `embedding` are published by their services (`managed_service_server.py:114,315`, `qwen_service.py:877`, `gpu_lease.py:800`). Observation O1 below for `dino`/`ocr` and the on-demand pool.
- F2: no other `release()` of a GPU lease in the pool (grep: `:561` only; `:612`/`:722` release the manager's resource lease, not the GPU).
- F3: no member `gpu_lease` key without an effect: directory and timeout are compared with the pool's, the host set must be `null`.

### Observations (P3, nonblocking)

- **O1 (pre-existing, not in the delta):** `dino` and `ocr` are host kinds, but `dino_backend.py` and `ocr_server.py` never call `publish_protocol`, so a warm holder listing them in the host file would see peers nobody publishes. Same for an on-demand pool that is listed in a host file: it publishes no protocol, so a warm peer refuses warmth beside `concept-models`. Fail-closed and not reachable in the committed layouts (the 8 GB host runs an on-demand pool and no warm holder; the H200 host's pool is warm). A B5/GPU-round item if a warm holder is ever added beside them.
- **O2 (wording of residual 2):** the task report says "nothing is allocated in that window". What is unproven in that window is the stopping member's own leftover bytes (its probe is skipped while a peer's load is reserved but not yet `STARTING`), not the peer's. The window is a few event-loop steps and needs a stop to settle exactly then; the consequence (a host peer takes the GPU before the proof) is real but narrow. Labelled correctly as a residual; suggest rewording to "the stopping member's own bytes are unproven in that window" next time the note is edited.

### Checks

- `test_pool_member_resources.py` + `test_concept_pool_loaders.py` via `test_slot`, `-n 2`, `ANTHROPIC_*` unset, import origin verified under the worktree `src`: `184 passed`.
- Neighbours of the changed lines (pool, owned load, host set b2, gpu lease, retrieval eval cli, concept stack parity): `361 passed, 1 skipped` (the skip: `test_gpu_lease.py:697`, Linux mount table, `not_run` locally).

### Mutants (scratch copy, import origin verified under the scratch `src`)

| Mutant | Change | Result |
| --- | --- | --- |
| A | release the lease before `_prove_allocator_zero` in `_stopper` | killed (`test_a_zero_allocator_after_the_last_close_releases_the_lease`, `-x`) |
| B | `_refuse_stranded_peer` also refuses the stranded member itself | killed (`test_a_member_stranded_by_an_unproven_release_blocks_its_peer_by_name`) |
| C | `name not in self._held` skips the probe also on a warm pool | killed (10 tests, incl. the property test) |

### Not run

GPU, a real `cuda_allocated_bytes` probe, Linux, the full suite, Ruff and mypy (author's run accepted), any network or paid call. Scratch `.tmp/b4-drev` deleted.

### Next agent

Current status: READY. Nothing to fix. The PM runs the Ubuntu CI and records O1/O2 and the author's residuals as B5/GPU-round items.
