> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# B3 lease budget pre-mortem: attack catalogue (decision 130)

Author: fresh Claude Opus 5.5 (`opus-qa-high`), read-only, 2026-10-06, worktree `r2-b3-best-effort-20261006` at `7669023`. `B3` = `src/image_correction/b3_cluster_smoke.py`. PM rulings on the brief issues are in `tasks/R2_B3_BEST_EFFORT_TASK.md`, section "PM rulings after the pre-mortem".

## Probe facts

These were reproduced on base `7669023` with the canonical `.venv`; the import origin was the worktree.

- `validate_shared_gpu_budgets` accepts a NaN hold on a shared GPU. Its checks are written as "raise if violated", and every comparison with NaN is False.
- With two violating pairs, it reports only the first one.
- Shipped example budgets (hold/own deadline/wait, in seconds): VLM 740/600/480, SAM 424/600/480, editor 490/480/420, embedding 620/600/480.
- B3-owned caller deadlines are shorter than those waits: correction SAM caller 300 s, SAM probe 420 s, editor probe 300 s, correction VLM client 120 s, knowledge embedding client 60 s.
- Admission limits: VLM gateway `max_concurrent_requests` 2; embedding API and scheduler 4; knowledge embedding client 8; embedding idle 0 s with a 0.01 s batch window.

## 1. Budget arithmetic and boundaries

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| A1 | F1 chain: N=2 callers send requests back to back. The VLM keeps its lease while `_leases>0` (`qwen_service.py:334-348`). | A hold of N×R is labelled guaranteed while the lease covers the whole workload. | An overlap count bounds concurrency, not chain length. A finite bound needs a total request bound K per busy period; otherwise the hold is unbounded. | Hypothesis over schedules; an N×R formula with K>N must fail. |
| A2 | Overlap count taken from `len(settings.jobs)` (dry run has `jobs: []` with `job_count` 2). | N=0 means hold 0, so the pair is wrongly covered. | Derive from `job_count`, concurrency, admission and probe counts, never from the input list. | Shared-GPU dry run gives the same verdict with empty and filled jobs. |
| A3 | The gateway decrements `active` on a 504 while the `_forward` thread still holds its lease (`vlm_gateway.py:256-285,302`). | Admission cap undercounts live holders. | An admission cap bounds overlap only if orphans are counted too. | Labelled double: orphan plus admitted request equals 2 on cap 1. |
| A4 | Embedding idle timeout > 0 keeps the backend and lease across idle gaps and the batch window (`managed_embeddings.py:461-469,349-350`). | Requests that do not overlap still chain. | A chain includes idle gaps and the batch window. | Idle override 10 s changes the bound, or `guaranteed` refuses. |
| A5 | Embedding drains load, encode and close past the request deadline. The lease is acquired with no deadline (`gpu_lease.py:541`). | The hold formula is not an upper bound. | Any component with no configured bound makes the hold `unbounded`. | Embedding is classified `hold_unbounded` unless a bound is proven. |
| A6 | Three or more sharers on one GPU; the lease is a non-FIFO try-lock (`gpu_lease.py:243-256`). | Pairwise rule passes but the waiter starves. | `guaranteed` requires `effective_wait(w) >= sum of H(h)` over all co-sharers. `best_effort` reports kind `multi_hold`. | Three on GPU 0, each wait ≥ every single hold but below the sum: `guaranteed` refuses. |
| A7 | NaN from new arithmetic. Reproduced: today's validator accepts it. | Fail-open. | `covered ⇔ isfinite(H) ∧ isfinite(W) ∧ W ≥ H`, evaluated as True; anything else is uncovered. | NaN and inf under both policies; Hypothesis includes non-finite values. |
| A8 | An unbounded hold serialized as `inf`. | `ClusterReport` validation fails after scratch exists. | The report carries a `kind` enum; numbers are finite or absent. | A `best_effort` dry run with an unbounded hold writes a valid report. |
| A9 | Exact boundaries: `W==H`, `W==D`, `nextafter(D,0)`, `D_caller==D_server`. | Inclusive and strict edges swapped. | `W ≥ H` inclusive; `W < D` strict. | Parametrized tests plus mutants. |
| A10 | Float sums, or an epsilon added to make tests pass. | Hidden tolerance. | No epsilon; tests use exactly representable values. | Literal scan plus boundary tests. |
| A11 | Multi-GPU intersections. | Phantom or missing pairs. | Pairs come only from intersections and record their shared IDs. | Hypothesis against a brute-force oracle. |
| A12 | Directed pairs and self-pairs. | Merged or self pairs. | Pairs are directed, `w≠h`, unique. | Four services on GPU 0 give exactly 12 pairs. |
| A13 | F2: the SAM lease deadline is the earliest request deadline (`sam3_service.py:379-380,638-641`); correction caller 300 s, probe 420 s. | Coverage overstated with W=480. | `D_sam` = min over every B3 SAM caller, clamped by the server end-to-end limit. Coverage uses `min(W, D)`. | Correction 300 s: W=480 refuses; probe override 250 s. |
| A14 | A SAM request queues behind batches before it asks for the lease. | Effective wait below W. | Unbounded queue time means `guaranteed` does not claim coverage. | Derived queue bound, or kind `queue_unbounded`. |
| A15 | F2 sibling, VLM: the server wait is `min(W, startup, gateway)` (`qwen_service.py:434-441`); the client gives up at 120 s. | The caller times out first, so the timeout is untyped and an orphaned wait can take the lease. | Sweep table per service: which deadline bounds the server wait, and which bounds the observing caller. | Sweep assertions; classified `deadline_exceeded`, never `passed`. |
| A16 | F2 sibling, editor: probe 300 s is below wait 420 s; correction route 480 s. | Same as A15. | Same. | Same. |
| A17 | F2 sibling, embedding: wait is W only; the knowledge client gives up at 60 s. | Same as A15. | Same; the own-deadline rule uses the server bound. | Same. |
| A18 | Chain-inflated holds applied to services on disjoint GPUs, or to the own-deadline rule. | The shipped distinct-GPU example is refused. | Holds constrain intersecting pairs only. | Shipped dry run is valid and `guaranteed`. |

## 2. Policy semantics and evidence labelling

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| B1 | `best_effort` where every pair happens to be covered. | Labelled guaranteed. | `best_effort ⇒ not_guaranteed`, enforced by the model validator. | Unit test. |
| B2 | A stored v1 report without the new fields. | Defaults relabel it guaranteed. | A missing field never means guaranteed; read it as `not_recorded`. | Validate a v1-shaped document. |
| B3x | A run refused or never evaluated. | Defaults to guaranteed. | `guaranteed ⇔ policy=guaranteed ∧ budgets evaluated ∧ no uncovered pairs ∧ reason not a budget reason`. | Hypothesis over report-field combinations. |
| B4 | Reporting all pairs. | Duplicates, nondeterministic order, ambiguous flattening. | Structured `{waiter, holder, gpu_ids, kind}` list; `kind` allowlisted; equal to the oracle; ordered by `GPU_SERVICES`. | Property against the oracle. |
| B5 | `guaranteed` with mixed violation types. | Nondeterministic reason; legacy `lease_budget_services` breaks. | Fixed reason precedence plus the full list; the legacy field keeps the first pair. | Mixed-violation unit test. |
| B6 | `best_effort` refusal rule. | It refuses on uncovered pairs, or misses an own-deadline violation. | Refuses ⇔ some `W ≥ D`, or W or D is non-finite. | Hypothesis. |
| B7 | A probe catches the lease timeout and returns normally. | Recorded `passed` (`B3:1715-1718`). | A typed error maps to `incomplete` + `lease_wait_timed_out`; `passed ⇒ reason None`. | Labelled double. |
| B8 | 429 "overloaded" means both admission overload and a lease timeout; embedding returns `managed_embedding_backend_unavailable`. | Overload and lease timeout confused. | `lease_wait_timed_out` only when the waiter's `service-info.gpu_lease.timeouts_total` rose in the window (deduplicate VLM replicas). Ambiguous means `failed`. | Doubles with and without a counter change. |
| B9 | A lease timeout inside a correction job; `JobCheck` accepts any terminal state. | Cluster `boundary_observed` with the timeout invisible. | Read the final `timeouts_total` per service before teardown. If any count is above 0, the outcome is not `boundary_observed`. | Doubles. |
| B10 | Counters never read. | Unknown treated as 0. | Unknown ≠ 0; `boundary_observed` requires observed counters. | Unit test. |
| B11 | "Naming the services". | The report claims a cause. | Name the waiter and its configured co-sharers as "sharing", never "cause". | Field and label test. |
| B12 | Renaming `lease_timeout_below_probe_hold`. | Stored reports fail the `Reason` Literal. | Old literals stay readable. | Old-name report validates. |
| B13 | A new code missing from `LAUNCHER_PROBE_REASONS`. | Mapped to `unexpected_failure`. | Every new code is mapped explicitly. | Allowlist walk. |
| B14 | The CLI prints only outcome, reason and services, and exits 0 on `dry_run_validated`. | Exit 0 read as guaranteed. | Stdout includes policy, `lease_budget` and the uncovered-pair count. | CLI test. |

## 3. Concurrency and lifecycle

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| C1 | First reason wins (`B3:2234-2259`): the lease timeout masks a later `cleanup_failed`/`gpu_not_returned`. | `incomplete` while children are unreaped or the GPU was not returned. | A lease-timeout `incomplete` requires every cleanup, port, GPU-return and scratch proof; otherwise `failed`. | Lease-timeout plus unreaped-child doubles. |
| C2 | `guarded()` aborts on any exception; the loop re-raises `future.result()`. | Undefined continuation; futures outlive teardown. | Explicit decision; teardown always runs; running probes are sealed `aborted`, never `passed`. | Mid-run lease timeout via doubles. |
| C3 | A child is blocked in `acquire` (W up to 3600 s) when stop is requested. | `best_effort` relaxes stop. | Graceful stop then Job/guardian kill; `reaped ∧ tree_reaped` stays required. | Double that ignores graceful stop. |
| C4 | GPU memory not returned under `best_effort`. | Accepted. | `gpu_return` unchanged and independent of policy. | Unit test. |
| C5 | Orphaned server work holds the lease at teardown. | Scratch (including the lease directory) is removed early. | Scratch is removed only after every tree is reaped. | Lease-holding double. |
| C6 | A lease timeout during `qualify_embedding` or `runtime.qualify`. | Mapped to `child_crashed` or setup refusal. | Typed the same as for probes. | Double. |
| C7 | Readiness idle-lease check and `observe_devices`. | Skipped under `best_effort`. | Unchanged; never-observed means `incomplete`. | Existing tests under both policies. |

## 4. Configuration and validation

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| D1 | Policy omitted. | Becomes `best_effort`, or breaks existing JSON. | Default `guaranteed`, documented. | Omission test. |
| D2 | `"best-effort"`, wrong case, padded, empty, null, bool, int. | Coerced into a valid value. | Strict Literal; `setup_refused`. | Parametrized test. |
| D3 | Field accepted but ignored. | Ignored setting. | The same shared layout refuses under `guaranteed` and passes under `best_effort`. | Override test. |
| D4 | `run_cluster` creates scratch before budgets; only the CLI preflight refuses first. | "Refused before scratch" is false for the API path. | One pure budget function, called before `OwnedScratch.create` in both paths. | `run_cluster` on a refusing layout creates no `.tmp/b3-*`. |
| D5 | `editor.gemini: null`, `requirement_planner` null or omitted, omitted `policy` or `segmentation`, route ID `editor-images-edit`. | TypeError/KeyError after scratch exists. | None stays None (cloud stays off); unsupported shapes return `setup_refused` in preflight. | Each shape, plus a raw-read sweep of `build_overlays`. |
| D6 | GPU IDs come only from the profiles. | A single-GPU example still points at multi-GPU profiles. | New tracked profiles put every GPU service on GPU 0. | Dry run: all `gpu_ids==(0,)`, 12 uncovered pairs, `not_guaranteed`, `W<D` everywhere. |
| D7 | After F2, shipped waits exceed caller deadlines. | "Shipped unchanged" cannot hold. | Shipped JSON and README table change; the example stays valid and `guaranteed` (distinct GPUs). | Shipped dry run with the new values. |
| D8 | Hidden constants (overlap factor, orphan allowance, epsilon, default N). | Unclassified literal. | From validated settings, or named and classified. | Literal scan plus override tests. |
| D9 | Overlap source read from raw YAML or a None default. | Omission silently changes the bound. | Effective validated values only. | Omission tests. |
| D10 | `best_effort` alters overlay waits. | Child wait differs from configuration. | Overlay waits equal the configured waits. | Overlay assertion. |

## 5. Protocol and platform

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| E1 | Adding structure to `b3-cluster-smoke-v1` (`docs/deployment.md:567` assumed only refusal values change). | Undocumented contract change. | Decide version or optional `not_recorded`, and update the doc. | `write_report` round trip. |
| E2 | Pair serialization and order. | Bytes differ by run or OS. | Deterministic lists. | Two dry runs give identical bytes, ignoring run IDs. |
| E3 | Coarse Windows clock. | Flaky boundary tests. | Pure arithmetic; doubles do not sleep. | — |
| E4 | `_checked_json` secret scan. | New fields carry settings or exception text. | Allowlisted names and kinds only. | Existing scan plus new fields. |
| E5 | Hypothesis `ci` profile. | Order dependence. | Oracle-equal under shuffled input. | Property test. |

## 6. Failure paths

| ID | Input / state | Wrong result | Invariant | Test |
|---|---|---|---|---|
| G1 | `LauncherError.services` accepts duplicates and any length. | Malformed pair list. | Validate membership, `w≠h` and uniqueness. | Untrusted-name test. |
| G2 | New `ClusterReport` validators reject a reachable state after teardown. | No report; misleading `setup_refused`. | Every reachable state builds a valid report. | Hypothesis over reachable states. |
| G3 | New validation written as `assert`. | Stripped under `-O`. | No `assert` for validation in new code. | Note. |
| G4 | Gemini null TypeError and siblings in `build_overlays` (`B3:949-960`). | `unexpected_exception` after scratch exists. | See D5. | See D5. |

## Fail-closed invariants

- **`guaranteed`.** Report `guaranteed` only when budgets were evaluated before any scratch exists, and every waiter `w` satisfies both of these:
  - `isfinite(W_w) ∧ W_w < D_w`, where `D_w` is the minimum of the server-side wait bound and every B3-owned caller deadline the server honours;
  - `min(W_w, D_w) ≥ Σ H_h` over all other services that share a GPU with `w`, where each `H_h` is a finite, chain-aware hold derived from validated settings.

  Anything else refuses before scratch, with an allowlisted reason and the full pair list.
- **`best_effort`.** Accept only when every waiter has `isfinite(W) ∧ W < D`. The report is always `not_guaranteed` and lists exactly the uncovered directed pairs, with allowlisted kinds.
  - `passed` requires a successful response with no observed lease-timeout counter increase.
  - A lease-timeout `incomplete` requires every ownership, TLS/ACL, port, GPU-return and scratch proof; otherwise the run is `failed`.

## F1 feasibility without editing hash-scoped files

- **A fail-closed fix is possible inside `b3_cluster_smoke.py`.**
  - Classify VLM and embedding holds as `unbounded` whenever more than one B3-owned request can reach the service in one busy period.
  - Refuse under `guaranteed`, and report under `best_effort`.
  - Type lease timeouts from the existing read-only `service-info.gpu_lease.timeouts_total` counters.
- **Accepting VLM or embedding sharing as guaranteed is not possible** without changing hash-scoped server code: `qwen_service.py`, `vlm_gateway.py`, `managed_embeddings.py`, `gpu_lease.py` or `config.py`. The reasons:
  - orphaned 504 threads keep holding the lease;
  - the lease is non-FIFO;
  - embedding admission is at least 2;
  - embedding drains have no bound.
