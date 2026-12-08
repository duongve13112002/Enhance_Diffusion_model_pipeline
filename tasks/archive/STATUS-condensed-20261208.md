# Status Condensed Archive (2026-12-08)

Verbatim sections moved from `tasks/STATUS.md` to stay within the 20,000-character live budget (`tools/agent-workflow/doc_budgets.json`, decision 263).

## Original open questions snapshot (superseded by decisions 895-902, r15, idxbuildrca)

- Q154 answered A (decision 890: correction on + r13 after requal). Q155 answered: warm must support GGUF and safetensors (decision 891, PERF-001 slice 2). Q156 A (893), AUD-005 Q1-Q4 ok (894).
- **Q157 (2026-12-07)** Run r14 (gen-cnt-01, 1 job, ~2-6 Haiku calls, FLUX correction 1 round)? r13 (2 cones of 4, intent_not_met) failed on a planner-repair lineage defect, fixed in 6e65d363; requal PASS 20261207T081043Z; r14 prepared. PM recommends A.
- **State 2026-12-07 17:0x:** ROOT 6e65d363 (poolres, perf2g, vramadm, aud005, planrca) unpushed. r14 gen-cnt-01 (decision 895): four cones, PM verdict intent_met; pipeline `completed_unverified`, references 0 (route-A picked "traffic police uniform" as same concept as "traffic cones"; retrieval `concept_assets_not_indexed`) -> RCA refrca (Codex). agy full live set running on 6e65d363 (user one-time OK to run in parallel). CI red since 7b51b0ab (2026-10-30, run 41134484537): cired4e port done (review pending); left 19 C25 keys, 176 cap rows.
- **State 2026-12-07 20:4x (PM paused, decision 900: Codex gone, handoff to Antigravity `.tmp/pm-state/HANDOFF-ANTIGRAVITY-20261207.md`):** ROOT has cired4f, idxrebuild, cipins (165 CI fixes). Index rebuild failed on Reader 2 call cap (1 < 2); fix idxbuildrca built in wt r3-rqdiag (review pending), paid run approved <= 10 calls (decision 901, measured 2). cired5 (cap census 156 -> 116) in wt r3-cired4, review pending. 7 runner-code C25 keys PM-owned. CI not rerun since 47810232261.

## Original earlier PM decisions pending user review (November 2026)

- **2026-11-27 agy model (PM decision pending user review)** agy 1.5.18 no longer lists `gemini-4-neon-*`. PM-local probe uses `gemini-4-hydrogen-high`; revert when Neon returns.
- **2026-11-25 gates (PM decision pending user review)** 728 Q1-Q5 and R1-R11, 729 Q1-Q5 (E28/E44 dropped, 725 still failed), T93 Part C A/B/C and cap removal Q41, agy 732 Q1-Q5, and demo706 r2 timeout resolution `cf86f7b0`. [Notes](../implementation-notes.md).
- **T-TEST-UI / C7 / audit branch** Open D4 generation planner-text route needs user decision. HOOK-0171 blocked on `acl` and contained signed-in `codex_home` ([evidence](STATUS-condensed-20261122.md)). User to resolve six unexplained pins and six noun/entity nodes. Review or exclude T-LMF-TRANSFER-STAMP `0fa35b4f`.

## Original open residuals (as of 2026-12-07)

- **Knowledge** Before round 504 activate the current index in the GPU window. Default `current.sqlite3` still points to 2026-10-12, with zero of three approved phở assets. Smoke uses `w439-20261022.sqlite3`. An agent can create a dev curator with its own profile and PIN, so agents never run `set-pin`.
- **Profiles** Local e2e knowledge profile lacks `prompt_budget`. Local Claude VLM YAML breaks four tracked-profile scans, and two editor-route cases need local `runs/` evidence. H200 SDXL claims `live_endpoint` with all-zero digest.
- **Execution** Timed-out submission ownership flake, possible selective-run unowned-loader artifact (`embedding_gemma2_backend`). Hard kill loses in-memory cloud entry, ledger durable. Oversized local refs yield `internal_error`. Leak check misses transliteration/accent stripping. GEN-RESUME and GPU-PREP residuals in task files.

## Original prior CI state note (2026-11 / early 2026-12)

- **CI** Run 47747608203 (`3777dcde`) failed shard 3 on both OSes: xdist collection mismatch (`test_image_references.py` call-cap case). Pushed `20af66f2` (cntfix1, STATUS condense, C13 slices 1-3, rqdiag3, PERF-001 slice 1); run 47756905659 pending. FLUX step-05 evidence is stale after these editor changes: rerun step 05, rebind, then requal 07g/06/07 before the next GPU job. Branch heads are in Git. Batch fixes (277), loop to green (259), and keep the repo private outside CI execution (270). Known flakes: `test_add_dom_export_executes_offline`, `test_cancel_during_reference_worker_revokes_and_drains` (Windows), `test_vast_host_runtime` (Ubuntu).

## Original standing rulings

- **Standing rulings** Provisional 273, T-AUDIT-GATES and T-LANG-MODEL-FIRST [archive](STATUS-condensed-20261123.md). T-E2d/T-PLANNER-OBS and planner/WF-FIX/smoke 517 [archive](STATUS-condensed-20261108.md). Older pending local profiles, fix-round cap and Demo 2 fold [archive](STATUS-condensed-20261121.md).

## Original Q53 note (archived 2026-12-08)

- **Q53** Profile-scoped read-only access to the probe’s own skill directory. Other protected names and writes stay denied. Two reviews required. A3 inconclusive.
