# Decision 401 (1): bf16 measurement plan and script design (no code, no config flip)

Status: **plan only** (PM answer, 2026-10-23). The kit entry belongs to the Vast branch; this note gives it exact steps. The config flip waits for the report. Evidence: code inspection of this worktree; no run, no model call.

## What decision 401 (1) says

The concept reranker (float16) and the diacritics restorer (float32) move to bf16 (decision 222), only after a fit-set measurement shows identical restorations and no reranker rank change. Any difference goes back to the user first.

## Where the dtype lives today (verified in code)

| Item | Place | Today |
|---|---|---|
| Restorer dtype | `configs/services/diacritics-restorer.example.yaml:18-19` (`identity.dtype`) | `float32`; the card's weights are float32, trained in bf16; float16 is not used (T5 overflow) |
| Restorer admission | `diacritics_restorer_backend.py:517` (`_admit_resources`) | any dtype other than `float32` halves the admitted weight bytes; the RAM and VRAM budgets stay profile values |
| Reranker dtype | `configs/services/reranker.example.yaml:21` (`dtype`), type `RerankerDtype = Literal["float32","float16","bfloat16"]` (`reranker.py:79`) | `float16`; `bfloat16` is already an allowed value |
| Prior restorer measurement | `runs/concept-b6b/rs26-fit.out`, `runs/retrieval-eval/restorations/rs26-fit/report.json` | peak 950 009 856 B reserved, float32, 592 model calls (a different fit set) |

The dtype is part of each profile's identity digest, so a flip changes the pinned digest of every profile that carries it. That is one more reason the flip is a separate, reviewed change after the report.

## Steps for the Vast branch (kit entry `dtype-bf16-measure`)

1. **Entry.** Add one GPU step to the L40S host plan (`configs/vast/l40s-host.json`, phase `plan`, `gpu: true`, `blocking: false`, fallback "step becomes `not_run`; the flip stays pending"), depending on the artifacts of both models. It runs after the existing restorer and reranker steps so the weights are already local.
2. **Script.** New `scripts/vast/dtype_measure.py` (or under `scripts/retrieval_eval/`), arguments: `--project-root`, `--config` (the restorer profile), `--reranker-config`, `--query-set` (the fit set, a pre-registered list), `--candidate-dtype` (profile value, committed `bfloat16`), `--output-dir` (under `runs/`). No dtype is written in source; both arms are two profile files that differ in `dtype` only, and the script refuses a pair that differs in anything else.
3. **Restorer arm.** Reuse `restore_prompts.run` twice on the same selected prompts: baseline profile (`float32`) and candidate profile (`bfloat16`), decoding unchanged (greedy, `num_beams: 1`). Load, run, unload each arm in turn (one residency at a time, under the host GPU lease).
4. **Reranker arm.** Reuse `rerank_pool` twice on the same pool run: baseline (`float16`) and candidate (`bfloat16`). Record the full ordered list per query, not only the top-k.
5. **Compare.**
   - Restorer: per prompt, byte-for-byte equality of the restored text (and of the kept/rejected status under fold integrity).
   - Reranker: per query, equality of the order of the whole pool; also the maximum absolute score difference (reported, not a gate).
6. **Report.** `dtype-report.json` with: both profile digests, the manifest digests, the query-set digest, counts (prompts, queries, calls), `restorer_identical` (count and list of differing prompt ids with both texts), `reranker_rank_changes` (count and list of queries with both orders), peak VRAM and latency per arm, and `verdict`: `identical` or `different`. A missing arm, a refused load or a count mismatch is `not_run` with the reason, never `identical`.
7. **Stop rule.** `different` stops here: the report goes to the user with the differing rows. No flip, no second attempt with other settings, no tolerance added in source.
8. **VRAM accounting.** The same report gives the measured peak per dtype; the Vast branch records it against the L40S 45 GB pool (row 401(2)) and, if the user later accepts the flip, updates the pool footprints in the profiles in the same change as the dtype.

## Examples (input -> result)

| # | Input | Result |
|---|---|---|
| 1 | All fit-set restorations equal and every reranked order equal | `verdict: identical`; the PM proposes the dtype flip (profiles + digests) to the user |
| 2 | Restorations equal, one query swaps ranks 4 and 5 | `verdict: different`; report to the user with both orders; no flip |
| 3 | One restored text differs by a single diacritic | `verdict: different`; both texts shown; no flip |
| 4 | The bf16 arm fails to load (`restorer_ram_unavailable`) | `not_run` with the reason; flip stays pending |
| 5 | The two profiles also differ in `max_new_tokens` | script refuses before loading; nothing runs |

## Open points

- The fit set is not named in code; the Vast branch must pre-register it (query-set digest in the report). The `rs26-fit` set is a candidate, not a decision.
- bf16 on the L40S (sm_89) is supported by the pinned torch; this note does not claim bf16 matches float32 numerically; that is exactly what the measurement tests.
- Status: **unverified plan**; nothing here was run.
