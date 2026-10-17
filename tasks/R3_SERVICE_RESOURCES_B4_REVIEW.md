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
