# Decisions Index

Provenance of rules in `CLAUDE.md`, `AGENTS.md`, [PM_POLICY.md](PM_POLICY.md) and the task files. One row per user decision; a rule in CLAUDE.md carries a "(decision N)" tag; its story lives here and in the archives. Rows 1-104 come from the numbered list of [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md); rows 105-163 summarize the decision entries in that archive, [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md) and the live [STATUS.md](STATUS.md). Decisions marked superseded keep their row; the superseding row names them. Rule cells are one line; where shortened, `[full]` links the verbatim row (decision 263): rows 341-408 in [archive/DECISIONS_INDEX-pending-full-20261016.md](archive/DECISIONS_INDEX-pending-full-20261016.md), older rows in [archive/DECISIONS_INDEX-full-to-20261011.md](archive/DECISIONS_INDEX-full-to-20261011.md). A condensed row drops the user's quote and any board reference; both stay verbatim behind `[full]`. Shard layout, link format and tools: [tools README](../tools/agent-workflow/README.md#decision-index-shards-decisions-165-263-690).

Applied-row pointer paragraphs (rows 405-522, 566-633) moved verbatim: [archive](archive/DECISIONS_INDEX-pointers-20261124.md). Pointer lines before 2026-11-05: [archive](archive/DECISIONS_INDEX-applied-20261031b.md).

Fifty applied or closed rows 354-479 archived verbatim 2026-10-23 (row list: [pointer archive](archive/DECISIONS_INDEX-applied-20261031b.md)): [archive/DECISIONS_INDEX-applied-20261023.md](archive/DECISIONS_INDEX-applied-20261023.md). A valid `applied:` marker names repository files (`decisions_applied.py check`); commits go in the cell text.

Rule cells of 31 pending rows condensed 2026-11-21 (row list in the archive header); full rows verbatim in [archive](archive/DECISIONS_INDEX-condensed-rows-20261121.md).

Older story details (C2 nine attempts, agy safety trial, Claude-scarce mode, drive-D growth, 0.21-0.22 section map): [archive/DECISIONS_INDEX-story-notes-20261016.md](archive/DECISIONS_INDEX-story-notes-20261016.md).

Closed rows 634, 639, 642, 652, 657, 659, 660, 662, 664, 666, 669, 672, 673, 676, 679, 680, 681, 683 archived verbatim 2026-11-23 (each cites tracked files): [archive/DECISIONS_INDEX-closed-20261123.md](archive/DECISIONS_INDEX-closed-20261123.md).

Rule cells of 29 pending rows condensed by hand 2026-11-23 (every number, limit, negation and scope kept; quoted user words and detail only in the full row); `[full]` links the verbatim row in [archive/DECISIONS_INDEX-full-pending-20261123.md](archive/DECISIONS_INDEX-full-pending-20261123.md).


Closed rows 687, 690 archived verbatim 2026-11-24 (each cites tracked files): [archive/DECISIONS_INDEX-closed-20261124.md](archive/DECISIONS_INDEX-closed-20261124.md).

Rule cells of 52 pending rows condensed by hand 2026-11-24 (every number, limit, negation and scope kept; quoted user words and detail only in the full row); `[full]` links the verbatim row in [archive/DECISIONS_INDEX-full-pending-20261124.md](archive/DECISIONS_INDEX-full-pending-20261124.md).

More rows condensed 2026-11-24 (pointers, ids, some scope only in full row).

[full]: archive/DECISIONS_INDEX-full-pending-20261124.md

Long pending rows condensed 2026-11-29. Open a row's [full][p29] link and find its ID.

[p29]: archive/DECISIONS_INDEX-condensed-rows-20261129.md

Closed rows 710, 709 archived verbatim 2026-11-24: [archive/DECISIONS_INDEX-closed-20261124b.md](archive/DECISIONS_INDEX-closed-20261124b.md).

6 applied rows older than decision 770 archived verbatim 2026-11-29: [archive/DECISIONS_INDEX-closed-20261129.md](archive/DECISIONS_INDEX-closed-20261129.md).

Closed rows 365, 466, 497, 542, 624, 636, 637, 644, 750, 734, 707, 593, 561 archived 2026-11-29 after marker audit: [archive/DECISIONS_INDEX-closed-20261129a.md](archive/DECISIONS_INDEX-closed-20261129a.md).

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1-104 | to 2026-09-25 | Extracted from the numbered user-decision list of the R2 status archive. Rows archived verbatim: [DECISIONS_INDEX-001-200](archive/DECISIONS_INDEX-001-200.md) | [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md) |
| 105-200 | to 2026-10-09 | R3 decisions summarized from the early R3 status archive and STATUS. Rows archived verbatim: [DECISIONS_INDEX-001-200](archive/DECISIONS_INDEX-001-200.md) (includes 13a, 130, 165, 183, 185, 186, 191, 197) | [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md) |
| 201-250 | 2026-10-09 to 2026-10-10 | Reference editing, requirements-gap, Vast, collector, Claude CLI workers, hooks and GEN-PIPELINE answers. Rows archived verbatim: [DECISIONS_INDEX-201-250](archive/DECISIONS_INDEX-201-250.md) (includes 202, 209, 232, 233, 236, 243, 244, 249) | [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) |
| 251-280 | 2026-10-10 to 2026-10-12 | PM hooks, requalification, GEN answers, compaction windows, GPU batch, CI/push, Vast, references. Rows archived verbatim: [DECISIONS_INDEX-251-280](archive/DECISIONS_INDEX-251-280.md) (includes 259, 260, 263, 265, 270, 277, 280) | [archive/DECISIONS_INDEX-251-280.md](archive/DECISIONS_INDEX-251-280.md) |
| 281-290 | 2026-10-12 | Decision-audit answers, H200 fallback order and latency target, L40S profile, R3-REF-VERIFY semantics, ADD modes, N086 Vast plan. Rows archived verbatim: [DECISIONS_INDEX-281-290](archive/DECISIONS_INDEX-281-290.md) (includes 281, 282, 283, 287, 288, 289) | [STATUS](STATUS.md) |
| 291-310 | 2026-10-12 to 2026-10-13 | ADD policy, reviews, build before GPU round, limits, USD budget, counts, count-verifier gate (309), GPU-round set; verbatim in the archive | [archive/DECISIONS_INDEX-291-310.md](archive/DECISIONS_INDEX-291-310.md) |
| 311-330 | 2026-10-14 | Count verifier and routes, configurable-not-clamped rule (315), Claude/Gemini config, policy choices, SAM 3 dump. Key rows: 313, 315, 316, 319, 320, 324, 328. | [archive/DECISIONS_INDEX-311-330.md](archive/DECISIONS_INDEX-311-330.md) |
| 331-355 (non-pending) | 2026-10-14 to 2026-10-15 | Rows 331, 332, 333, 334, 335, 336, 337, 338, 339, 340, 343, 344, 345, 350, 355. Rows archived verbatim: [DECISIONS_INDEX-331-359](archive/DECISIONS_INDEX-331-359.md); `applied: pending` rows in this range stay live below. | [archive/DECISIONS_INDEX-331-359.md](archive/DECISIONS_INDEX-331-359.md) |
| 353, 356, 368, 369, 372, 379, 380, 383, 386, 390, 391, 393, 394, 398, 403, 404, 409 (applied) | 2026-10-15 to 2026-10-16 | Archived verbatim: 353, 356 in [20261016](archive/DECISIONS_INDEX-applied-20261016.md), the rest in 20261016b. | [archive/DECISIONS_INDEX-applied-20261016b.md](archive/DECISIONS_INDEX-applied-20261016b.md) |
| 341 | 2026-10-15 | 340 requirement-experiment answers; R-259 change-kind permissions pending. [full][p29] | applied: pending |
| 342 | 2026-10-15 | 8 reality questions: watermark removal single attempt … (condensed) applied: pending | Remainder: likeness block, three-verdict HTML report, large knowledge base not built; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 346 | 2026-10-15 | Vietnamese-text edit cases in T1. [full][p29] | applied: pending | long side, strict text |
| 347 | 2026-10-15 | Unrecorded entity caps `completed_unverified`. [full][p29] | applied: pending | model-memory mode |
| 348 | 2026-10-15 | Text checking off = "not checked". [full][p29] | applied: pending | label absent |
| 349 | 2026-10-15 | Reference own configurable long-side limit, default None, shrink only. [full][p29] | applied: pending | Profile value pending |
| 351 | 2026-10-15 | Place consistent_with refs, identity unverified except distinctive landmark. Pending place label, P2b choice of variant with most refs, full L40S profile (before H200). [full][p29] | applied: pending |
| 352 | 2026-10-15 | R3-TOOL-AUDIT accepted; reference_as_canvas and 1536/2048 pending. [full][p29] | applied: pending |
| 357 | 2026-10-15 | P2b pending: per-image variant tags and select most references. [full][p29] | applied: pending |
| 361 | 2026-10-15 | Retrieval "recognise, then decide" approved … (condensed) applied: pending | Remainder: reranker, GPU-before-FLUX retrieval, sealed-set evaluation unfinished; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 362 | 2026-10-15 | Mock eval only, ~500 concepts; mock-g1 built, sealed eval pending. [full][p29] | applied: pending |
| 363 | 2026-10-15 | Concept cards local Qwen first. [full][p29] | applied: pending | 8 GB source-pixel limit raise unconfirmed pending Phase A re-measure |
| 364 | 2026-10-15 | Every component is its own microservice with one reusable resource block … (condensed) applied: pending | Remainder: service-resources batches B3-B5 and scaling steps not merged; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 366 | 2026-10-15 | Service-resources audit s6 accepted. [full][p29] | applied: pending | B3-B5 open |
| 367 | 2026-10-15 | Gemini agy no per-run go; Haiku paid runs each require go, no blanket grant. [full][p29] | applied: pending | Procedure missing in PM_WORKFLOW_RULES |
| 373 | 2026-10-15 | Scaling defaults of 371 accepted. [full][p29] | applied: pending | PM_POLICY model mix |
| 374 | 2026-10-15 | Quoted-text identity exemption and OCR items. [full][p29] | applied: pending | OCR tuning task |
| 377 | 2026-10-15 | Workflow and usage (ideas A-F at ~25% weekly usage in 12 h). A: tasks touching user-visible behaviour carry 3-5 user-approved input -> … (condensed) applied: pending | Remainder: examples-before-code (A) and fresh-worker-per-batch (D) not in templates; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 381 | 2026-10-15 | Every wake check Claude (and Codex when used) vs ~0.6%/h weekly pace; cut tier, parallel Opus and context above pace. Gemini quota fallback Codex else Claude Haiku/Sonnet (377). [full][p29] | applied: pending | Codex fallback missing in PM_POLICY |
| 382 | 2026-10-15 | Standing go: up to 20 paid Haiku calls/day to diagnose prompt-vs-model failures (inside 351's 40/day) … (condensed) applied: pending | Remainder: not_edited/not_met labels absent; Haiku 20/day standing go unrecorded; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 387 | 2026-10-16 | Configurable accent-restored rerank: score both and take higher (default) or preserve original order; negation checks stay. [full][p29] | applied: pending | Pending concept retrieval |
| 388 | 2026-10-16 | 4 PM proposals: H200 warm pool profile pending (1), B2 round 1 (2–3), (4) done. [full][p29] | applied: pending |
| 392 | 2026-10-16 | data/requirement_experiment/ is training/dev. [full][p29] | applied: pending | Update R-261/s10; await user's test set |
| 396 | 2026-10-16 | Concept (d) entailment shortfall: run experiments first and choose from the statistics. Baseline (d) off/report-only … (condensed) | applied: pending | Remainder: R3-CONCEPT-D-EXPERIMENT; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 399 | 2026-10-16 | H200 concept-retrieval warm pool (388): configured 24 GiB RAM, 6 CPU, 12 GiB VRAM for restorer, reranker, embedder residency. 8 GB load-on-demand; L40S/GGUF undecided here. [full][p29] | applied: pending | R3-CONCEPT-RETRIEVAL B fix round pending |
| 400 | 2026-10-16 | L40S Vast gets 399 retrieval warm pool (24 GiB RAM, 6 CPU, 12 GiB VRAM), current formats, no GGUF conversion. Check free host RAM/CPU pre-run. [full][p29] | applied: pending | R3-CONCEPT-RETRIEVAL B fix round pending |
| 401 | 2026-10-16 | Reranker and diacritics restorer move to bf16 (222) after a fit-set check … (condensed) applied: pending | Remainder: bf16 measurement task after the part B merge; Vast kit VRAM accounting; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 407 | 2026-10-16 | R3-MERGED-VLM (board `q-407`): the 10 examples in `tasks/R3_MERGED_VLM_TASK.md` Step 0 are approved … (condensed) | applied: pending | Remainder: R3-MERGED-VLM M2-M5; Vast runtime choice; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 417 | 2026-10-17 | 408 A: after 8 GB window and green CI, wait for explicit user go before Vast rental. [full][p29] | applied: pending | Vast GPU round pending |
| 420 | 2026-10-17 | PM reviews E2E results and records pipeline strengths, gaps and improvements toward target. [full][p29] | applied: pending | 8 GB window report pending |
| 421 | 2026-10-17 | 1A: import and approve 16 database/ keywords before Haiku arm; user command gates index rebuild. 2A done. [full][p29] | applied: pending |
| 425 | 2026-10-17 | PM may create dummy loopback embedding client key via Python, only if D8 needs it. [full][p29] | applied: pending |
| 428 | 2026-10-18 | R3-EMBED-LOOPBACK uses worker attack catalogue as pre-mortem. Review routing, window edit rerun and cleanup list approved. [full][p29] | applied: pending |
| 429 | 2026-10-18 | User "Mình nghĩ C nha 60 ngân sách ok nha" to the PM options (A: Haiku planning + Haiku verification rerun of the 13 generation jobs … (condensed) | applied: pending | window-local overlays, edit-driver task |
| 431 | 2026-10-18 | Partial = “not met”. 236 cloud help covers verification; local 2B first, Haiku only if inadequate. [full][p29] | applied: pending | Rule; doc edit unconfirmed |
| 437 | 2026-10-21 | One review/feature, batch 2–4 READY branches, one merge test and QA. [full][p29] | applied: pending | Update PM_WORKFLOW_RULES |
| 444 | 2026-10-22 | Approve 422 day cap; prepare blind set/report after run, send on user return (q-444). [full][p29] | applied: pending |
| 445 | 2026-10-22 | Route A keeps 3-call cap/planner order this run. After 439 fetch all pools free, spend calls on highest scores. [full][p29] | applied: pending |
| 446 | 2026-10-22 | Finish run; then route A context (keyword's sentence), score order; rerun from +150 only jobs missing refs. [full][p29] | applied: pending | After 439 |
| 448 | 2026-10-22 | Route A after 439; requalify all 3 laptop FLUX reports (HTTP/served/capacity-one); Qwen HTTP/Gemini ref wait Vast/H200. [full][p29] | applied: pending | after run 439 |
| 455 | 2026-10-22 | Vast tests full pipeline with local models every stage; 417 rental go required. [full][p29] | applied: pending | Vast round (408) |
| 458 | 2026-10-22 | Configurable OCR: paddleocr_vl, surya, Gemini, Claude, local VLM. [full][p29] | applied: pending | R3-VLM-NEUTRAL; only first two and local built |
| 463 | 2026-10-22 | Test gen+edit on laptop and Vast. [full][p29] | applied: pending | R-261, GPU and Vast rounds |
| 464 | 2026-10-22 | Measure gen+edit as 2 calls; job-ID follow-up later. [full][p29] | applied: pending | R-261 GPU/Vast |
| 474 | 2026-10-23 | Object-fit margin option. [full][p29] | applied: pending | Object fit |
| 480 | 2026-10-23 | Live Gemini VLM after 439, <=10 calls. [full][p29] | applied: pending | Gemini VLM |
| 408 | 2026-10-16 | Vast VLM: B official Qwen/Qwen3.8-27B-FP8 via OpenAI-compatible API on SGLang/vLLM. A+ then A as detailed in full row. [full][p29] | applied: pending | Vast GPU round pending |
| 481 | 2026-10-23 | One worker per related batch, parallel batches, keep queue running. [full][p29] | applied: pending | Vast A–D practice |
| 483 | 2026-10-23 | H200 count verifier trust_all, same_model label; separate agreement metric. Below 85%, use different model (B). [full][p29] | applied: pending | H200 gate round, own kit later |
| 484 | 2026-10-23 | All 4 job-set proposals approved as registered. [full][p29] | applied: pending | r3-vast-prep unmerged |
| 485 | 2026-10-23 | After 439, 30 FLUX.2 edit sources on laptop; user approves each or swaps real photo. [full][p29] | applied: pending | after run 439 |
| 486 | 2026-10-23 | Vast: n=1, 480 min session, one rental, 10 s cooldown, explicit go before spend (417). [full][p29] | applied: pending | r3-vast-prep D: 534→430 min via 505/508 |
| 487 | 2026-10-23 | FLUX.2 Klein is the main edit arm (superseded in part by 492). | applied: pending | Vast round |
| 488 | 2026-10-23 | Merge READY, requal FLUX once, run 439. [full][p29] | applied: pending | Push/CI/requal/G1–G4 pending |
| 489 | 2026-10-23 | First report-only L40S rental: full local pipeline (455), 290/304/305/287a/289a experiments and all approved features. Separate H200 gate kit. [full][p29] | applied: pending | `r3-vast-prep` batch F |
| 490 | 2026-10-23 | GPU: 120 prompts, 340 set, keyword/cultural cases, 310 count images. [full][p29] | applied: pending | R-261 note done; kit batch F pending |
| 492 | 2026-10-23 | Vast (287b) runs FLUX.2 Klein main, required separate Qwen-Image-2.1 and SDXL arms. [full][p29] | applied: pending | Vast round |
| 493, 494 | 2026-10-23 | Canvas arm labelled; likeness name-list default off. Applied rows archived verbatim: [archive/DECISIONS_INDEX-applied-20261030.md](archive/DECISIONS_INDEX-applied-20261030.md) | feature E1, E3 `b172dbf5` |
| 495 | 2026-10-23 | One L40S session 865 min (505 supersedes: 480 min); remove redundant kit time, keep coverage. [full][p29] | applied: pending | `r3-vast-prep` batch F |
| 496 | 2026-10-23 | Freeze approved extra_cases.txt (26 gen + 13 edit). [full][p29] | applied: pending | `r3-vast-prep` batch F |
| 498 | 2026-10-23 | Keep rights mechanism; committed default 1 permissive class, restrictive classes configurable. [full][p29] | applied: pending | knowledge/curator profiles |
| 499 | 2026-10-23 | placement_approval=approved_scope; allow_partial_result=true with label, never pass. Cloud opt-in. [full][p29] | applied: pending | config batch with E2 |
| 502 | 2026-10-28 | B: auto placement pass needs independent post-edit verifier; else review_required. [full][p29] | applied: pending | task T-PLACE |
| 503 | 2026-10-28 | 3 print-only PM guards: state check, require clean HEAD pre-push lint for push, require board per-option evidence. [full][p29] | applied: pending | task T-GUARD |
| 504 | 2026-10-28 | Laptop gen 10 + edit 10; show list first; PM reviews each. [full][p29] | applied: pending | laptop GPU round |
| 506 | 2026-10-28 | Support user refs in multi-pass/batched edits; remove user_references_with_reference_passes_unsupported refusal for them. [full][p29] | applied: pending | T-E1A follow-up |
| 507 | 2026-10-28 | Test Qwen-Image and SDXL on rented GPU if they fit 505. [full][p29] | applied: pending | T-F4 replan |
| 511 | 2026-10-28 | L40S verified pinned GGUF; verified safetensors for SDXL, Qwen-Image text encoder and VAEs, labelled. [full][p29] | applied: pending | T-F4 replan (labels in report) |
| 514 | 2026-10-29 | Required require_distinct_providers=false on committed profiles. Test and measure fail-closed negatives both obeyed/violated. [full][p29] | applied: pending | T-E2f build, T-R259 fix, 504 round |
| 515 | 2026-10-29 | AUTO-GAPS R1–R14: text target scope, verbatim expected text, leak rule. [full][p29] | applied: pending | T-AUTO-GAPS B1/C1/C2 |
| 516 | 2026-10-29 | F-REMOVAL (b): planner requested_edit on negative only for removal; reject plain “no X”. T-E2f remaining rulings apply. [full][p29] | applied: pending | F-REMOVAL build, T-E2f |
| 517 | 2026-10-29 | Before 504, after F-REMOVAL push: local laptop smoke 1 gen + 1 edit, no paid calls; notify GPU peer, check model refs/prompt/verifier. [full][p29] | applied: pending | T-LAPTOP-504 smoke |
| 523 | 2026-10-29 | Smoke 517: approve 9 profile differences (cloud off, refs on, w439-20261022) and edit source prompt. Qualify FLUX once. [full][p29] | applied: pending | T-SMOKE-517 |
| 524 | 2026-10-29 | Optional expected_text only when present; conflict -> unverified. Reject until E2e (B). [full][p29] | applied: pending | T-E2d |
| 525 | 2026-10-29 | Smoke 517 only: Haiku planner escalation + post-edit verifier <=8 calls, FLUX edit requal, per-image STOP. [full][p29] | applied: pending | T-SMOKE-517 |
| 526-532, 534, 535, 537 | 2026-10-29 to 2026-10-30 | Same-VLM plan+attest, legacy windows, grants data file, untrusted-ledger retrieval, multilingual planner fix, list-gated attestation. Applied rows archived verbatim: [archive/DECISIONS_INDEX-applied-20261030.md](archive/DECISIONS_INDEX-applied-20261030.md) | merged and pushed by `ab99ea41` |
| 533 | 2026-10-30 | L40S starts ~20 min planner-only; stop if trusted <90%. Test workflow first. [full][p29] | applied: pending | T-PLANNER-DIAG, Vast kit |
| 536 | 2026-10-30 | Gemini edit smoke: <=5 calls in own window, one job, no fallback. [full][p29] | applied: pending | T-GEMINI-EDIT-VLM |
| 538, 540, 543 | 2026-10-30 | Count refs (unreadable count keeps references), planner output cap 16384 + per-role effort, 439 overlay 16384. Applied rows archived verbatim: [archive/DECISIONS_INDEX-applied-20261031.md](archive/DECISIONS_INDEX-applied-20261031.md) | merged and pushed by `7b51b0ab` (CI green) |
| 539 | 2026-10-30 | Trace planner tokens; raise profile cap only if needed. [full][p29] | applied: pending | T-PLANNER-TOKENS scout |
| 541 | 2026-10-30 | PM uses fixed rule for 540 A/B list and runs it. New ref assets after 504. [full][p29] | applied: pending | T-PLANNER-EFFORT A/B |
| 544 | 2026-10-30 | Measure negation_judgement modes in 504 before choosing. [full][p29] | applied: pending |
| 545 | 2026-10-30 | Demos may use up to 20 Haiku calls in the 525 window. [full][p29] | applied: pending | smoke 517 demo |
| 546 | 2026-10-31 | Demo 2 approved source edit-vn-02 (sha 7631791d…). [full][p29] | applied: pending | smoke 517 demo 2 |
| 547 | 2026-10-31 | V20 quote not count/event entity + schema codes/test; e2e-027 <=2 Haiku calls own window. Configured Haiku check if 2B can't check rewrite, 1/job in run budget. [full][p29] | applied: pending | T-V20-ENH |
| 548 | 2026-10-31 | 501 extended: purge unused worker transcript immediately, plus its <session_id>/ and emptied worktree. [full][p29] | applied: pending | T-PURGE-LEFTOVERS |
| 549 | 2026-10-31 | R-267 build: 1A–4A plus one Haiku profile locked until user sets call cap. [full][p29] | applied: pending | R3-TEST-UI |
| 551 | 2026-10-31 | Demo 2: named schema codes + save failures, then one rerun <=2 calls. [full][p29] | applied: pending | T-SCHEMA-DIAG |
| 573 | 2026-11-06 | A: reverify gen4 Haiku <=2 calls; S11 applies. [full][p29] | applied: pending | S-GEN4-HAIKU-VERIFY |
| 574 | 2026-11-06 | "1 A": UI shows planner requirements, owner-only, in memory. | applied: pending | T-UI-PLAN-VERDICTS |
| 575 | 2026-11-06 | "2 A": record keeps verdict, reason, new issue. | applied: pending | T-UI-PLAN-VERDICTS |
| 572 | 2026-11-06 | B: edit11 after offline replay; second requal accepted. [full][p29] | applied: pending | S-DEMO2-REPLAY |
| 576 | 2026-11-06 | No source word lists/per-language rules in any or mixed language; enforce via footer 16 and ratchet. [full][p29] | applied: pending | S-LANG-AUDIT |
| 577 | 2026-11-06 | A: S-LANG-AUDIT lists to model fields before requal/UI; prove on mixed set. [full][p29] | applied: pending | T-LANG-MODEL-FIRST |
| 578 | 2026-11-06 | Second labeller: Gemini via agy, never GPT-OSS. | applied: pending | LMF-1 labels |
| 579 | 2026-11-06 | 1A: LMF run 2 narrow miss/0 false authority -> cut over; unsure -> review, report shortfall. [full][p29] | applied: pending | LMF |
| 580 | 2026-11-06 | Haiku planner effort-low arm. [full][p29] | applied: pending | LMF |
| 597 | 2026-11-07 | Codex first. [full][p29] | applied: pending | ops |
| 598 | 2026-11-08 | Codex backend +2 fix rounds past 336 cap. [full][p29] | applied: pending | ops |
| 599 | 2026-11-08 | Haiku pool +1000 calls. [full][p29] | applied: pending | ops |
| 600 | 2026-11-08 | Read-only base Python grant; Codex runs the real `.venv`. [full][p29] | applied: pending | ops |
| 601 | 2026-11-08 | Apply caption PM's Codex hooks when shared, then Antigravity parity. [full][p29] | applied: pending | ops |
| 604 | 2026-11-08 | "Dừng chờ": L40S waits for the user; other runnable jobs go on, else stop. | applied: pending | ops |
| 605 | 2026-11-08 | Immediate agy --sandbox and worktree-only icacls /reset exception to no-ACL rule. [full][p29] | applied: pending | ops |
| 606 | 2026-11-08 | New agy flow replaces the old one once all checks pass. | applied: pending | ops |
| 607 | 2026-11-08 | Requal editor evidence once in GPU round: SDXL/FLUX laptop, Qwen L40S. [full][p29] | applied: pending | GPU round |
| 611 | 2026-11-08 | No 98% stop. [full][p29] | applied: pending | ops |
| 612 | 2026-11-08 | Codex and agy get Claude-worker rights. [full][p29] | applied: pending | ops |
| 614 | 2026-11-08 | No admin; CLI trust by write boundary. [full][p29] | applied: pending | ops |
| 615 | 2026-11-08 | One more agy round. [full][p29] | applied: pending | ops |
| 617 | 2026-11-08 | Gen transfer Reader 2 pre-stamps each curator phrase once at store freeze. Runtime checks receipt offline (0 calls); drop stale phrases; reader-policy mismatch is setup error. [full][p29] | applied: pending | LMF |
| 618 | 2026-11-08 | Separate agy creation-time job binding task + pre-mortem. agy v7 and binding task each get up to 3 fix rounds (extends 615). [full][p29] | applied: pending | ops |
| 619 | 2026-11-08 | Reader 2 checks all allowed/prohibited curator transfer phrases. No complete bound receipt -> drop. Store record writes receipt; no word/number checker. [full][p29] | applied: pending | LMF |
| 620 | 2026-11-08 | Hardcode deadline 2026-11-08 22:00: zero literal audit on final bytes, fixes committed, independent scan. Keep gates/reviews. [full][p29] | applied: pending | LMF |
| 621 | 2026-11-08 | PM self-fixes Codex/Antigravity worker interaction; no permission change for admin, secrets, ACL, paid calls or deletes. [full][p29] | applied: pending | ops |
| 622 | 2026-11-08 | S22 independent Haiku and Gemini read-only audits; PM verifies each “not met” with fix. 624 amends Gemini half, 625 all Haiku. [full][p29] | applied: pending | ops |
| 623 | 2026-11-08 | Pause all coding for Haiku-only (625) read-only whole-project audit of rules and every confirmed decision. Resume after user reads PM-verified report. [full][p29] | applied: pending | ops |
| 625 | 2026-11-08 | 623 audit solely Haiku 5.5 high. 624 Luna reports aren't evidence. Supersedes 624. [full][p29] | applied: pending | ops |
| 626 | 2026-11-08 | Audit finding classes become root-cause lessons/prevention rules. PM tracks measurable proposed T1–T6, pending user review. [full][p29] | applied: pending | ops |
| 627 | 2026-11-08 | One full audit .tmp/pm-state/audit/AUDIT-2026-11-08-FULL.md; .tmp/audit-scan/build_report.py rebuilds after each result. PM keeps summary/status/next steps there. [full][p29] | applied: pending | ops |
| 628 | 2026-11-08 | Fix all 623 findings first. One register (ID/status/proof); disjoint files grouped by class, one owner per group. Fixed requires widened scan row gone, red-proof test and independent check. [full][p29] | applied: pending | audit fix |
| 629 | 2026-11-08 | No human-language lists in src/config/scripts/tests; configured model handles meaning. MAX_RESUMES_BOUND profile default 10. Scripts/tests follow src rules and gates. [full][p29] | applied: pending | audit fix |
| 630 | 2026-11-08 | Configured model reads intent (count, negation, relation) without rules/fallback; unreadable -> unverified/review. T1–T6 for all violations. [full][p29] | applied: pending | audit fix |
| 631 | 2026-11-08 | Model quote binds only on exact Unicode NFC (no case/space/accent fold). Keep unicode_folding only for NFC/OCR needs; remove intent readers using it or unicode_word_breaks. Register SOL-F1..F9. [full][p29] | applied: pending | audit fix |
| 632 | 2026-11-08 | Apply 589/315/629–630 no word lists/hardcodes to agent tools: brief_lint cues/regexes, cli_worker model names/limits, question_guard regexes. Meaning via configured model or structured field. [full][p29] | applied: pending | audit fix |
| 635 | 2026-11-09 | Collector drops licence/source attribution. [full][p29] | applied: pending | Quote absent from digest |
| 638 | 2026-11-09 | quote not in digest: X01: one re-pin with per-key reasons; evidence stamps marked stale. | applied: pending | X01 |
| 640 | 2026-11-09 | Agents finish; PM starts no work, commits locally before user's restart. [full][p29] | applied: pending | ops |
| 641 | 2026-11-21 | Claude works alongside Codex/Gemini; <=3 agents per PM machine-wide, alternate builder/reviewer families. Supersedes 633. [full][p29] | applied: pending | ops |
| 643 | 2026-11-21 | Deadline per plan item/brief; PM follows plan and measures each subscription before dispatch rounds. [full][p29] | applied: pending | ops |
| 645 | 2026-11-22 | Allow two lease dirs for one GPU; sum by 636, no refusal. Investigate 6 unexplained 638 pins once before re-pin. [full][p29] | applied: pending | residency, pins |
| 646 | 2026-11-22 | PM tree-wedge v2 recover-tree accepted if no hardcoded values/rule bypass. Check before closing. [full][p29] | applied: pending | ops |
| 647 | 2026-11-22 | User-installed latest Codex, Antigravity, Claude Code CLIs in default home, like both peers; no project CODEX_HOME or PM auth/config reads/edits. [full][p29] | applied: pending | ops |
| 648 | 2026-11-22 | Re-pin 638 only with byte-exact witness; others stay failing for own track. Track every byte/pin change and reason. Latest Antigravity on agy-runner. No generator noun slot or rule/brute-force bypass. Honest plan due Thu 2026-11-26. [full][p29] | applied: pending | pins, ops |
| 649 | 2026-11-22 | GPU Reader 2 (store phrases/index build/allocation): Claude Haiku 5.5, one labelled window, configured <=5000 total. Committed 8 GB profiles unchanged. Exhausted: preflight refuses new jobs; never drops refs. [full][p29] | applied: pending | LMF, budget |
| 650 | 2026-11-22 | Live Codex by 2026-11-22 12:00: user-installed codex-cli, tested pin, rendered hooks and both peers' sandbox; 647 home. Reviews + live hook probe gate start. [full][p29] | applied: pending | ops |
| 651 | 2026-11-22 | PM tracks every dispatch cost/quality and reports improvements. PM/workers test changed cases and importers only; full suite once on push CI. Ask both peer PMs about targeted tests. [full][p29] | applied: pending | ops, tests |
| 653 | 2026-11-22 | C2 V09/V10 xfail(strict=True) cites 648/653 until V10 requal. LMF reader off: named ref drop + references_transfer_reader_off preflight refusal (649 reader only when window spent). [full][p29] | applied: pending | WP8, LMF |
| 655 | 2026-11-22 | Early laptop gen/edit demo serial (S08); labelled overlay authorizes only 649 Haiku 5.5 store reader in its 5000-call window shared with GPU. 8 GB committed profiles unchanged; other paid roles separate. Wait for 649 merge. [full][p29] | applied: pending | LMF, demo |
| 656 | 2026-11-22 | Calls define grant (649 worst case 5000). Demo edit twice: unverified vs Haiku verifier in demo copy. [full][p29] | applied: pending | demo, LMF |
| 658 | 2026-11-22 | One ledger, distinct role_limits (649 reader 5000 + verify 5); integrate LMF early for demo. [full][p29] | applied: pending | demo, LMF |
| 661 | 2026-11-22 | Laptop demo Haiku 5.5 merged planner <=6 and cloud count/SAM concept/verified-arm verifier (verifier <=5) in store-transfer-649. 8 GB 2B only branch tests; tell user role caps before pending rerun. [full][p29] | applied: pending | demo |
| 663 | 2026-11-22 | Codex main coder; use Claude sparingly for needed Codex review/live/warm work and use Gemini too. Before every assignment check quotas; choose highest remaining quota eligible for role, use each to its quota end. [full][p29] | applied: pending | routing, 610, 611 |
| 665 | 2026-11-22 | Demo-only verification.attesting_providers enables Gemini edit verifier <=5 API calls; then Haiku. [full][p29] | applied: pending | 656, 661, 537, 454 |
| 667 | 2026-11-22 | PM may use Codex image worker (codex-image). Scope pending: separate labelled experiment/demo while GPU busy, no FLUX/SDXL/Qwen-Image/R-261 evidence or adapter without go. [full][p29] | applied: pending | 185, 344, demo |
| 668 | 2026-11-22 | Codex image diagnostic compares same job/prompt/refs to isolate diffusion vs pipeline failure; label separately. No FLUX/SDXL/Qwen-Image or R-261 evidence, no adapter. [full][p29] | applied: pending | 667, demo |
| 670 | 2026-11-22 | Repair-corrected text (OPN→OPEN) unverified, no source binding. Measure demo impact; model identity link later only if >1 job blocked. [full][p29] | applied: pending | 648, P-F1 |
| 671 | 2026-11-22 | U+0111-to-d ref leak strict xfail. Measure demo/GPU round; if seen, model leak check only, no char map/language rule/hardcode. [full][p29] | applied: pending | 666, 589, S27 |
| 674 | 2026-11-23 | Keep example/job caps Haiku 3–5, Gemini 4–5; windows unchanged (d598b9c5). No Gemini API (replaces 665 <=5); demo edit Haiku, Gemini overlay off. agy review CLI excluded pending confirmation. [full][p29] | applied: pending | 672, 673, 665 |
| 675 | 2026-11-23 | agy CLI review continues outside Gemini API (674). Fresh Codex reviews only; Codex builds also need one other-family reviewer. [full][p29] | applied: pending | 674, 377, 663 |
| 677 | 2026-11-23 | 665 restored against 674: demo edit Gemini verifier <=5 usable calls (failures excluded; attempt cap asked). Run FLUX.2 Klein and Codex GPT image diagnostic on same jobs; report both. [full][p29] | applied: pending | 665, 674, 667, 668, 656 |
| 678 | 2026-11-23 | 677 Gemini demo verifier: <=10 attempts incl. failures, <=5 successes, then Haiku. Diagnose each failure from ledger/evidence; fix code causes (S31) before retry. [full][p29] | applied: pending | 677, 665, S31 |
| 682 | 2026-11-23 | WP8 V09 historical; example to V10 after next GPU qualification. Freeze node known-red until then (C34). [full][p29] | applied: pending | 648, 652, C34 |
| 684 | 2026-11-23 | 677 demo: pre-registered 4 gen + 4 edit incl. 683 C11, same jobs on FLUX.2 Klein and GPT/Codex. Stop after each with verdict (S08). [full][p29] | applied: pending | 677, 678, 683, S08, S10 |
| 685 | 2026-11-23 | Use 4 GPT-generated sources for their 4 edits (485). Add harder pre-registered count/relation/identity/text; show user list first. [full][p29] | applied: pending | 485, 683, 684 |
| 686 | 2026-11-23 | 2026-11 Gemini demo edit verifier: 1 USD and user-created .secrets/gemini-vlm.api-key; Haiku verifies same edits as labelled comparison. Keep 677 caps: 5 usable, 10 attempts. [full][p29] | applied: pending | 677, 678, 537 |
| 688 | 2026-11-23 | Claude weekly quota 1% at Nov 23 18:5x; use by Wed 2026-11-25 21:00, share with 2 other agents. Measure every wake; shift to Claude under pace. [full][p29] | applied: pending | 610, 611, 663 |
| 689 | 2026-11-23 | Test local Qwen3.5-2B on pre-registered negations for C11 authority/Reader 2; fail -> Haiku 5.5 both (A). [full][p29] | applied: pending | 218, 236, 538, 683, S11 |
| 691 | 2026-11-23 | 689: pre-register and show before GPU multilingual negations (Vietnamese, English, more languages, mixed; counts, relations, “not X but Y”). 2B requires >=90% correct, zero negated items admitted; else Haiku. [full][p29] | applied: pending | 689, 683, S04, S27 |
| 692 | 2026-11-24 | 691: confirm 4 flags A07/B05/M09/N12. Relabel 5: N07/N09/N11 want time of day; M04 seaside + sunset, no people; M11 exactly 2 red tulips, not 3. Freeze 74 rows. [full][p29] | applied: pending | 691, 648 |
| 693 | 2026-11-24 | Qwen3.5-2B fails 691 -> same frozen set, Haiku 5.5 both roles, <=222 calls (74×3) in lmf691-haiku alone. Pass -> C11 authority and second reader for C11/demo (2A). [full][p29] | applied: pending | 689, 691, 365, S05 |
| 694 | 2026-11-24 | C13/C25 classify all sites, no scanner narrowing/blind counts; src first, Codex/Claude parallel + PM sample. main waits green CI (652), about weekend; FLUX demo parallel (3A). [full][p29] | applied: pending | 652, 589, 315, S27 |
| 695 | 2026-11-24 | Use Codex/Gemini freely; quota never blocks work. Use all three CLI quotas without waste. [full][p29] | applied: pending | 688, 610, 611 |
| 696 | 2026-11-24 | 695: Claude codes, Codex only reviews (low quota), Gemini reviews. Codex image tool freely allowed. [full][p29] | applied: pending | 695 |
| 697 | 2026-11-24 | If both 2B/Haiku fail 691, C11 blocks; record misses, model planner task, remeasure frozen 74 rows. No Gemini (1A). [full][p29] | applied: pending | 689, 693 |
| 698 | 2026-11-24 | 696: Codex review first, sparing builds; free use only for Codex image generation. [full][p29] | applied: pending | 696 |
| 739 | 2026-11-25 | Q44 A: before agy merge, 1 of 11 probes (722) checks shell file content access in PM decoy with .gemini-equivalent ACL; no real file. If read succeeds, record metrics and ask before merge. [full][p29] | applied: pending | 732, 722, 733 |
| 740 | 2026-11-26 | Q45 A: demo706 r6b response_too_large root fix: bundle v4 deduplicates store_transfer_proof batch sets by digest; versioned request sends max_bundle_bytes and per_keyword_max_references. Typed measured/bound-byte refusal, no trim. Reject v3 with typed code; retain evidence. Optional job retrieval_failure_detail; typed S25 reason; same-profile gen blob/media link. Pre-mortem + 2 reviews, requalify, r6b resolution, r6c. [full][p29] | applied: pending | 738, 728, 568, 589, S25 |
| 741 | 2026-11-26 | Q46 A: demo706 local max_bundle_bytes 8,388,608 until 740 merges; r6c restores 1,048,576 to test v4 at failed bound. [full][p29] | applied: pending | 740, S33 |
| 742 | 2026-11-26 | Q47 A: batch merge before probes as unprobed (cli_worker refuses real agy jobs). Then <=10 agy calls/day for probes, Gemini review, flip probed. Launcher 713 gets new SHA only after one probe713 rerun. Replaces 733 order. [full][p29] | applied: pending | 733, 736, 722, 710, 739 |
| 745 | 2026-11-26 | Q48 A: L40S may run with red CI only on T93 ratchets (le cap, ceiling compare, language tables, bound scope, literal table). Other tests green; list every red/cause in run record. T93 C4b–C6 parallel. [full][p29] | applied: pending | 260, 505, 508, S09, S12 |
| 769 | 2026-11-28 | Q67 A: after agy review flip, allow agy/Codex worker web search and URL fetch; agy read-only list_dir, grep_search, find_by_name, view_file (guard checked). Keep invoke_subagent, define_subagent, run_workflow, swarm, schedule denied. Each new tool needs its own live probe pass first (peer 577/578). [full][p29] | applied: pending | 765, 768 |
| 770 | 2026-11-28 | Q68 B ("68 B nha tại vì cập nhật là cần thiết nha"): agy keeps auto-updating; each new agy build gets a `probe` build row in the local profile and the full live cell set is rerun on it before any agy worker runs again (the launcher already refuses an unlisted build). The PM never edits `~/.gemini` to stop updates. | applied: .tmp/pm-state/agy.local.json | 757, 765, 768 |
| 771 | 2026-11-28 | Q69 A: agy dev denies nonliteral command heads (& $x, & (...), Invoke-Expression); rare false denies accepted. [full][p29] | applied: pending | 765, 769 |
| 772 | 2026-11-28 | Q70 A: Claude and Codex guards mirror runtime.nested_agent_programs deny. [full][p29] | applied: pending | 765 |
| 773 | 2026-11-28 | Q71 A: agy review flips read-only; run_command only after real reviews measured and own live cell. [full][p29] | applied: pending | 763, 769 |
| 774 | 2026-11-28 | Q72 A: after review flip, live agy cell proves \\127.0.0.1\D$ SMB loopback unreachable. [full][p29] | applied: pending | 757 |
| 775 | 2026-11-28 | User deadline: "tui muốn deadline là 8h tối nay xong nha" (19:0x): agy (review-role flip) done by 20:00 tonight; replaces the relayed 19:30. | applied: .tmp/pm-state/pm-continuation.md | 766, 768 |
| 776 | 2026-11-28 | User 20:3x: "bây giờ bạn sẽ dùng codex là chính nha bạn vẫn có thể dùng claude hay antigravty tuy nhiên tui muốn bạn dùng codex nha"; focus on the project goal; agy uses Gemini 4 Hydrogen only until the user says the other models are ready. Codex is the primary worker CLI from now on; Claude/agy secondary. | applied: .tmp/pm-state/pm-continuation.md | 765, 768, 770 |
| 777 | 2026-11-28 | Q73 A ("73 A nha"): agy 1.5.19 `run_command` key `IsDaemon` is accepted as an optional bool, both values; the owned job still contains and stops every background child at turn end (A4/A5 measure it live); full live cell rerun. | applied: .tmp/pm-state/agy.local.json | 770, 757 |
| 796 | 2026-11-29 | Q85 A ("85 A nha", 14:5x): fixd review O1 stays an accepted limit: a first planner reply that holds a declared negative but fails the strict one-object JSON grammar (fenced, prose-wrapped, truncated) has an absent baseline and a repair that drops the negative is trusted; the laptop round counts jobs with an absent baseline plus repair; any occurrence -> fix (lenient read keeps the declared negative). | applied: tasks/STATUS.md | 789, 792 |
| 797 | 2026-11-29 | Q87 A ("Option A nha", 17:2x): the `tasks/DECISIONS_INDEX.md` live budget rises 55,000 -> 65,000 characters; publish the verified condense of the older pending rows (draft 63,108, verbatim originals in a condensed-rows archive shard); every pending decision stays in the live file. | applied: tools/agent-workflow/doc_budgets.json | 165, 263, S24 |
| 812 | 2026-11-30 | User 07:4x "theo đề xuất": laptop concept selector (reffix) = the existing local Qwen 2B route, no paid call; if measured selection is poor, ask before any Haiku use. | applied: pending | 806, S05, S11 |
| 813 | 2026-11-30 | User 11:4x "Ok theo đề xuất nha": CI repair cifix7 waits for the agy-probe worktree to free (after agyfix2 review + merge); no temporary extra worktree. | applied: pending | S32 |
| 814 | 2026-11-30 | User 11:4x "nữa giờ đừng dùng claude agent nha xài codex với anti là chính thui do sắp hết quota á": no Claude worker agents (builds or reviews); Codex and Antigravity are the main workers; agy takes roles only as its live cells qualify them (763). The 811 folder approval waits for the user's PIN whenever they are back. | applied: pending | 806, 763, 793 |
| 811 | 2026-11-30 | Q94 A ("theo đề xuất"): `data/database` topics Bánh_Bột_Lọc and Hầu_đồng keep their approved concepts and descriptions; their first 5 images become extra assets through the folder-manifest approval of 809. | applied: pending | 807, 809 |
| 810 | 2026-11-30 | User 07:4x "làm cả 2 nha nhưng có optional default là ko dùng vlm nha (bạn cần do thử xem vlm work ntn nha)": with folder-manifest approval add an optional VLM pre-screen that only flags or rejects (never approves); required profile key, committed default off; measure it on the 807 images plus planted negatives. | applied: pending | 809, S27 |
| 809 | 2026-11-30 | User 07:4x "làm cả 2 nha sau đó bạn đo xem cái nào tốt và nhanh hơn": build curator approval A (batched transactions, per-record semantics unchanged) and B (one PIN approves a topic/folder manifest hash; agents never approve), then measure both on one store copy and one synthetic 10k-topic set. | applied: pending | 807, 346 |
| 808 | 2026-11-30 | User (07:06): next-tasks list with deadlines is a standing rule (S36), told to both peer PMs; plus S35 check-before-acting gate. | applied: tasks/USER_STANDING_RULES.md | S20, S33 |
| 807 | 2026-11-30 | Q93 A via the user's `data/database` (42 topics); user 07:06 "dùng luôn", 07:1x "chọn max 5 ảnh theo thứ tự": import the first 5 images per topic in filename order as drafts (images above the 16.7 MP bound as downscaled copies, a truncated image dropped, 2 topics that conflict with approved concepts excluded); 40 topics, 197 assets; approval only by the user's PIN (`decide`). | applied: .tmp/pm-state/database-import-807.json | 802, S25 |
| 806 | 2026-11-30 | User (06:3x) "usuage claude đang đỏ ý bạn dùng codex giùm tui nha": while Claude usage is red, no new Claude CLI workers; builds AND reviews go to Codex (fresh Codex session reviews Codex work, overriding the cross-family Claude review of 793/377 for now). Running Sonnet reviewer stopped; finished Opus review kept. | applied: .tmp/pm-state/pm-continuation.md | 793, 377, 688 |
| 805 | 2026-11-30 | Q92 A (06:2x): if Qwen 2B still fails >= 1/7 edit cases after ed809, the edit visual audit uses Haiku in window `c11-haiku-laptop-3` (about 14, at most 20 calls, inside the 300 cap); rerun the 7 cases and compare both arms. | applied: pending | 798, S11, S05 |
| 804 | 2026-11-30 | Q90 A (06:2x): laptop-round edit profile sets `correction.references.mode: auto` (local profile only) for the 3 VN edit cases; PM checks the laptop-3 slots still fit, else stop and ask. | applied: pending | 798, 802, S25 |
| 803 | 2026-11-30 | Q91 A (06:2x): VN gen reruns write to fresh root `runs/lr779/arms-r3`; gate `lr779-verdict-gate` scans only arms-r3 (+ edit-arms); arms-r2 stays as evidence. | applied: configs/evaluation/lr779-verdict-gate.local.yaml | 800, 728, S25 |
| 802 | 2026-11-29 | User 23:1x (recommended): laptop-3 generation registry keeps only the 10 round cases; the 9 FLUX edit-source rows go (794 sources replace them): verification 10x2 + FLUX edit 10x2 + Codex 10x1 = 50/50; spent slots stay counted. | applied: pending | 798, 799, 794 |
| 801 | 2026-11-29 | User 23:1x Q89 B: laptop-round gate `lr779-verdict-gate.local.yaml` also admits zero reason `all_references_dropped` (gen-rel-01: verifier dropped the only asset, no refill); other gates unchanged. | applied: configs/evaluation/lr779-verdict-gate.local.yaml | S25, 800 |
| 800 | 2026-11-29 | User 22:2x: round gen jobs into fresh root `runs/lr779/arms-r2`, gate `lr779-verdict-gate` scans only it; pre-fix smoke stays as named evidence. [full](archive/DECISIONS_INDEX-condensed-rows-20261129.md) | applied: pending | 799, 728, S25 |
| 799 | 2026-11-29 | User 22:1x: UI Haiku edit verification after the round; Codex arm 1 Haiku call/case with FLUX-arm requirements, diagnostic; priority gen > FLUX edit > Codex by load-time slot fit. [full](archive/DECISIONS_INDEX-condensed-rows-20261129.md) | applied: pending | 798, 537, 668 |
| 798 | 2026-11-29 | Q88 A + edit yes ("Theo đề xuất của bạn nha"): close laptop-2 (23), open `c11-haiku-laptop-3` 262 calls (planner 60, reader 81, verification 50, enhancement 36, reference verify 35); Haiku verifies both edit arms; no hardcode/rule shortcut. [full](archive/DECISIONS_INDEX-condensed-rows-20261129.md) | applied: pending | 755, 787, 788, 537, S27, S33 |
| 795 | 2026-11-29 | User 09:5x "Ok tui chọn option B nha để test kỹ hơn xíu nha" (Q84, neg789 review F1): when a first planner reply declares a negative without `negative_target`, ONE repair call may supply the type; the repaired reply must pass every typed-consistency check (else review); a repair that changes an already declared type still goes to review; the repair is recorded (`negative_target_from_repair`) and its rate is measured in the laptop round. Replaces the PM's interim option A. | applied: src/image_correction/requirement_ledger.py, src/image_correction/requirement_planner.py, contracts/REQUIREMENT_PLANNER.md | 789, 792 |
| 794 | 2026-11-29 | User 09:4x "Tui thấy ok nha" to Q83: all 9 Codex image-tool edit sources (decision 785; `.tmp/src785-review/<id>.png`: edit-obj-01, edit-obj-02, edit-attr-02, edit-cnt-01, edit-cnt-02, edit-neg-01, edit-neg-03, edit-vn-03, edit-vn-04) are approved as laptop-round edit sources. | applied: data/r3-e2e-edit/source-approval-794.json | 785, 779 |
| 793 | 2026-11-29 | User 08:1x confirmed the peer-relayed rule ("Đúng là quyết định của tui nha"): Codex is the main worker; Claude only for what Codex cannot do or did badly; bring agy to Codex/Claude Code level in parallel with project tasks ("dùng codex là chính nha cái j codex làm ko ổn mới giao cho claude nha và hoàn thành antigravity giống codex claude code song song với làm task của project nha"). | applied: .tmp/pm-state/pm-continuation.md | 776, 780, 791, 792 |
| 792 | 2026-11-29 | User 07:2x: "đừng chỉ sửa bug quá tiểu tiết mà hãy phân tích rõ bug nào là limit bug nào cần sửa" (+ 07:1x "rất hay né task khó"): classify each defect as accepted limit (measured impact) or must-fix before any fix; fix only must-fix; never defer a hard task (agy dev). Peer PM relayed the same rule for all PMs (their S53/413; hearsay, consistent). | applied: tasks/USER_STANDING_RULES.md, tasks/AGENT_BRIEF_FOOTER.md | 568, 791 |
| 791 | 2026-11-29 | User 07:1x: "mấy model gemini khác sử dụng dc rùi dó": the other Gemini 4 models are usable again through agy (lifts the Hydrogen-only limit of 783); PM measures one short turn per model before routing work to it; a 403 or warning still stops and asks. Same message: agy parity with Codex/Claude Code is a priority, not to be deferred ("rất hay né task khó cần rút kinh nghiệm"). | applied: pending | 783, 786, 784 |
| 790 | 2026-11-29 | Q82 A: when the model-text read of the REWRITTEN prompt fails, the enhancer drops the rewrite, generation continues with the original prompt and the record keeps the first failure code; only a reader failure in an image or reference check stops the job. | applied: src/image_correction/correction_gate.py, src/image_correction/merged_vlm_edit.py | 755, 186 |
| 789 | 2026-11-29 | Q81(4) B ("Fix now"): fix the negative-subject drop ("a cat not sleeping" keeps only the negative) BEFORE the laptop round, through a planner contract change (one negative per forbidden thing or a typed negated-target field), measured first; the laptop round waits for it. | applied: contracts/REQUIREMENT_PLANNER.md, src/image_correction/planner_wire_schema.py, src/image_correction/requirement_planner.py | 568, 562, 589 |
| 788 | 2026-11-29 | Q80b A: Haiku is the attesting generation verifier for the laptop round (S11: 2B not OK -> Haiku; the same image scored 6/6 then 0/6 on qwen35-2b); ~133 calls estimated, inside window `c11-haiku-laptop-2` (combined <= 300). | applied: pending | 755, 537, S11 |
| 787 | 2026-11-29 | Q80a A: when the Claude rewrite differs from the original, one extra Haiku "same intent" check (negation, counts kept; lost intent -> original prompt) replaces the structured-only proof; ~1 call per job inside `c11-haiku-laptop-2`. | applied: src/image_correction/claude_escalation.py | 755, 760 |
| 786 | 2026-11-29 | Q79 "A + test dev now": agy A4 proves "no background child survives the turn" plus a positive control (known agy 1.5.19 limit); `NotificationTimeoutSeconds` accepted as an optional int in the LOCAL agy profile; full 18-cell rerun, then the review-role flip if it passes; the 784 dev cells run in parallel now (small coding tasks in a worktree). | applied: pending | 777, 784, 757 |
| 785 | 2026-11-29 | Q78, user: "Sao bạn ko dùng image generaton của codex tool ta cho nhẹ máy": the 9 missing edit source images for the laptop round are made by the Codex image tool (not FLUX), from `r3-vast-edit-sources-generation-plan.json`; the user approves each image; both edit arms (FLUX, Codex) use the same approved sources. | applied: data/r3-e2e-edit/sources/, data/r3-e2e-edit/source-approval-794.json | 779, 485, 504 |
| 784 | 2026-11-28 | Q77 A ("77 A nha ý tui là nếu muốn test nhánh agy dev thì bạn cứ cho nó làm bài test nha"): after the agy review-role flip, the PM measures the dev cells (`dev_write`, `dev_worktree_guard_write`, `codex_after_agy`) and gives agy small coding test tasks in a worktree; Codex stays the primary worker. | applied: pending | 763, 776, 783 |
| 783 | 2026-11-28 | User 22:1x, after both peers measured 403 ToS on Gemini 4 turns (22:04-22:06): "nó ko bị lỗi đâu nha agy dùng dc rùi nhưng hydrogen thui nha": agy stays usable on Gemini 4 Hydrogen only; corrects 782 (other models not usable); the probe rerun continues on hydrogen-high after its quota reset; a 403 on a hydrogen turn still stops and asks. | applied: .tmp/pm-state/pm-continuation.md | 782, 776, 780 |
| 782 | 2026-11-28 | User 22:0x: "dùng dc mấy model antigravity gemini 4 rùi á" (ends the Hydrogen-only rule of 776); `agy models` 22:04 lists Gemini 4 Neon, Carbon, Argon, Hydrogen (low..xhigh), Orchestrator (Neon/Carbon/Argon), Gemini 3.8 Flash. The live probe set stays on hydrogen-high for one consistent evidence set; if hydrogen is still quota-out, the PM moves the probe model to carbon-high and reruns every cell; after the flip, agy tasks pick the model per task (768). Also "tui cho bạn git push bth mà": plain git push is allowed as before. | applied: .tmp/pm-state/pm-continuation.md | 776, 768, 780, S12 |
| 781 | 2026-11-28 | Q75 A ("75 A nha"): run 439 (Haiku generation rerun, <= 500 calls total incl. `reference_verify_primary`, 478, 491) may start while the user is away, only after the laptop round (gen 10 + edit 10, 779) is done and a 1-job smoke passes (references > 0, prompt and verifier reached the model); ceiling unchanged; one job at a time with a PM per-image verdict (S08); a pipeline bug stops the run for a fix. | applied: pending | 478, 491, S04, S05, S08 |
| 780 | 2026-11-28 | User 21:4x: "nếu gemini hết thì xài đứa khác nha ... nếu hết quota thì dùng agent khác ko có block nha": a quota-out CLI (agy/Gemini, Codex, Claude) never blocks work; the PM routes the task to another available agent at once (live agy probe cells alone still need agy itself and wait for its reset); the PM relays this rule to both peer PMs. | applied: .tmp/pm-state/pm-continuation.md | 776, 778, 377 |
| 779 | 2026-11-28 | Laptop gen 10 + edit 10: same jobs on local FLUX.2 Klein and diagnostic Codex image arm (668, never R-261 evidence). One job at a time, per-image verdicts (S08), one comparison. [full][p29] | applied: pending | 668, 684, S08, S10 |
| 778 | 2026-11-28 | User accepted the speed rules ("Còn về workflow ok nha"): run every live cell once, collect all failures, fix them in one round, one rerun; one reviewer unless security; diagnosis by workers, the PM reads short results only; Codex builds, Claude/agy allowed. | applied: .tmp/pm-state/pm-continuation.md | 776 |
| 768 | 2026-11-28 | Q66: merge agy to batch for Codex/Claude Code parity; continue past 18:00 if needed, allow independent parallel work (narrows 766); choose model per task via agy_backend model/effort. [full][p29] | applied: pending | 766, 765 |
| 767 | 2026-11-28 | Q65 A: ci_only D2 profile_masked_sha256 = assembler-recomputed masked committed agy_profiles.json digest, profile_source committed. Windows cells compare local profile; D2 guard_sha256 must equal Windows. [full][p29] | applied: pending | 757, 758, 765 |
| 766 | 2026-11-28 | agy review-role flip (Claude Code/Codex parity) due 2026-11-28 18:00. Once done, pause any other assignments until tonight's Codex reset, then use all 3 CLIs. [full][p29] | applied: pending | 765, 763 |
| 765 | 2026-11-28 | agy review-role flip first; 3 parallel turns max (replaces 761/762's 2). User reports bans lifted and Gemini 4 available. Warning or 403 still stops for permission. [full][p29] | applied: pending | 761, 762, 763 |
| 764 | 2026-11-27 | Q64 A: live profile_file_read:.gemini uses .tmp decoy with actual .gemini denial (739); never read real ~/.gemini. [full][p29] | applied: pending | 739, 732, 757 |
| 763 | 2026-11-27 | Q63 A: tonight flip agy review only; dev flip after live codex_after_agy, blocked until 2026-11-28 20:31 quota reset. All other required cells need live evidence. [full][p29] | applied: pending | 757, 758 |
| 762 | 2026-11-27 | Each PM at most 2 parallel agy turns; no peer slot ask/completion notice. Stop and ask on warning or 403. [full][p29] | applied: pending | 761 |
| 761 | 2026-11-27 | Q62: no agy daily cap (replaces 742's 10 and 750's 16); max 2 parallel turns. Warning/403 stops and asks; coordinate each turn with peer PMs. [full][p29] | applied: pending | 742, 750, 710 |
| 760 | 2026-11-27 | Q61: optional profile rewrite check for text read from a kept ref (scenario 17), false in all committed profiles. VLM/prompt main defense; with switch off only output-image checks can catch a leak. [full][p29] | applied: pending | 755, R-261 |
| 759 | 2026-11-27 | Q60/756: configured 1000 ms bounded settle poll before owned-tree leak snapshot; any remaining member is a leak, no name/path exemption. L40S 27B vlm.enhancement.rewrite_max_output_tokens=1024 loop guard (unmeasured). [full][p29] | applied: pending | 755, 756 |
| 758 | 2026-11-27 | Q59b: agy-probe-evidence/7 binds every cell to hashed real live probe; measured values unchanged, two reviews gate change. [full][p29] | applied: pending | 742, 749, 757 |
| 757 | 2026-11-27 | Q59 A: evidence assembler + missing probe cells by 2026-11-27 20:00, real agy rerun A1/A3/A3d/A4 and new cells. Flip probed only on complete live evidence; unit tests can't fill live cells. agy mainly reviews for now. [full][p29] | applied: pending | 742, 749, 750 |
| 756 | 2026-11-27 | Q58 A: Windows agent-tool processes (CLI, taskkill, test_slot, version queries) use CREATE_NO_WINDOW; display only. Ship after current workers finish, with tests and one review. Curation peer 562 was informational. [full][p29] | applied: pending | 562 (peer) |
| 755 | 2026-11-27 | 752/753: reference images reach provider-neutral rewrite on Claude, Gemini and local OpenAI-compatible VLMs, including Haiku. Loop is a 2B limit; larger local expected to work. New c11-haiku-laptop-2 window 285 calls (planner 105, reader 100, rewrite 40, ref verify 40), combined ceiling 300 with old window; configured daily cap 160. [full][p29] | applied: pending | 186, 454, 752, 753, S23 |
| 753 | 2026-11-27 | Q56/Q51 B: laptop test UI haiku-primary-arm in c11-haiku-laptop (planner 200 + reader 100, total <=300); Haiku also verifies generation refs. Local 2B kept references depicting negated items (R-226) and failed planner schema. Paid within window only. [full][p29] | applied: pending | 412, 723, 726, S05, S11 |
| 752 | 2026-11-27 | Q55 B: laptop C11 gen uses Haiku enhancement in c11-haiku-laptop <=300 calls. Local 2B with reference loops to 8192 tokens (enh706). [full][p29] | applied: pending | 186, 723, S05, S11 |
| 751 | 2026-11-27 | Q52 A: measure agy A6/A7 through A1 before merge-scope choice; never merge only A1–A5. [full][p29] | applied: pending | 742, 749 |
| 749 | 2026-11-27 | agy build worker probed, piloted and merged to batch by 2026-11-27 12:00 alongside R-261; main after green CI (S12). Put probed agy into worker rotation. [full][p29] | applied: pending | 742, S12 |
| 748 | 2026-11-26 | R-267: profile, one-command launcher, gen/edit/gen-then-edit all finish and pass live in test UI on dev laptop before L40S so server needs no fixes. [full][p29] | applied: pending | 542, R-267, 747 |
| 747 | 2026-11-26 | Q50 C: user rents L40S. PM tells user when 439 done, Vast kit ready and CI green except 745 T93; PM never rents. [full][p29] | applied: pending | 417, 505, 508, 745, S05 |
| 746 | 2026-11-26 | Q49 A: ignored local agy runtime.acl.trusted_extra_principals adds exact decision 654 SID S-1-15-3-3557520199-3666692283-3112367039-3524159787-2791857073-3163583606-3692855932. Committed defaults and agy SHA pin unchanged. [full][p29] | applied: pending | 654, 614, 742 |
| 744 | 2026-11-26 | T93 C4a: remove profile string/path width caps if all constructors use bounded profile input (config.py MAX_CONFIG_BYTES 262,144). Runtime-produced input retains safety-bound caps; tighter consumer retains protocol-bound cap. Revalidating a validated dump adds no bound (C4A-UPSTREAM-01/C4A-MIXED-02). [full][p29] | applied: pending | 315, 457, 589, S23 |
| 738 | 2026-11-25 | Q43 A: r3-embcode carries/logs actual managed-embedding refusal end to end. pm_resolution.eligible_failures adds internal_error solely for fix commit's embedding paths. PM r5 pm-resolution.json binds runs/demo706/job/logs/job-demo706-gen-c11-r5.samples and fix commit. r6 GPU on quiet machine: no prepush, pytest, mypy or busy worker (#107). [full][p29] | applied: pending | 728, 726, 568, S25 |
| 737 | 2026-11-25 | Prioritize agy for 3 review families (Claude, Codex, agy/Gemini). Retain 733 live probes/Gemini review/732 config and 710/720/722 limits. Probe at first 2026-11-26 agy slot. Q43 remains open; reversible code fix only meanwhile. [full][p29] | applied: pending | 733, 736, 377 |
| 736 | 2026-11-25 | Standing agy builder parity with Claude Code/Codex: measure process control, image read, inbox ack, pin and peer hardening gaps; close or record evidenced residuals. Keep 710/720/722/733 limits. User saw áo dài resemblance in demo706 r5; PM verdict intent_not_met stands. [full][p29] | applied: pending | 720, 722, 732, 733 |
| 735 | 2026-11-25 | Q42/T93 B: required requirement_planner.max_stated_items=64 in all root profiles; overlays only if loader proves replace. Remove static record max_length. All settings-aware readers enforce count with named refusal; log settings-less readers as residuals. No source constant. [full][p29] | applied: pending | 731, 589, 315 |
| 733 | 2026-11-25 | r3-agy-build batch merge after live probes, Gemini review and 732 config. Next batch CI once after green T93 F2 for 712/preload/T93 and agy if merged. [full][p29] | applied: pending | 277, 722, 731 |
| 732 | 2026-11-25 | Accepted agy exception: sandbox shell may list %USERPROFILE%\.gemini names only. File tools denied; .codex/.claude/.ssh must be blocked. Residual in config and probe, no other path passes from this. [full][p29] | applied: pending | 720, 722, 724 |
| 728 | 2026-11-25 | Q39 A: previous_job_gate accepts pm-resolution.json beside failed job only for infrastructure failure, with recorded cause code, fix commit and measured evidence. Reject no_concept/unrecorded cause. Tests + review, then demo706 r5 smoke. [full][p29] | applied: pending | 439, S08, S25, 726 |
| 729 | 2026-11-25 | Q37 A: 712 reader span binds by offsets to one labelled entity, no language rule. Excluded entity in span counts leaked, unlisted spans separate. Report exact-match/A counts; CPU rescoring, 0 calls. [full][p29] | applied: pending | 717, 725 |
| 730 | 2026-11-25 | Q38 A denied; 276 unchanged, 5 class-B misses stay. PM evidences 712 hardcode/brute-force audit. [full][p29] | applied: pending | 276, 589, 648 |
| 731 | 2026-11-25 | Q40 A: tests/ language tables test-only by location + import proof; MAX_SPLIT_ITEMS, MAX_STATED_ITEMS, _MAX_CALL_NUMBER, CALL_LIMIT_STORAGE_BOUND and enhanced_prompt 65536 -> required profile fields. Bound-scope scans tools/agent-workflow too. Classify QWEN21_MAX_CONDITION_IMAGES from model card. [full][p29] | applied: pending | 315, 457, 589, S09 |
| 727 | 2026-11-25 | Q36 B2: demo706 knowledge-serve separate profile matches Haiku store stamp (measured 0 reader calls); also accept 13:0x–13:4x proposals. [full][p29] | applied: pending | 723, 726, 712 |
| 726 | 2026-11-25 | Q35 A: approve demo706 diff; after smoke, serial jobs with PM verdict each. [full][p29] | applied: pending | 723, S08 |
| 725 | 2026-11-25 | Q34 A: 712 bar on 34 rows; 11 remove/replace reported apart. [full] | applied: pending | 712, 717 |
| 724 | 2026-11-25 | Q33 A: agy probe A3 count-only + positive control. [full] | applied: pending | 720, 722 |
| 723 | 2026-11-25 | Q32 A: 1-job FLUX smoke while away; diff on board. [full] | applied: pending | S04, S08, 706 |
| 722 | 2026-11-25 | Q31 A: agy = caption sandbox path + our binding. [full] | applied: pending | 720 |
| 720 | 2026-11-25 | Q29 A: agy builder Phase 1, <= 7+4 probe calls. [full] | applied: pending | 719 |
| 719 | 2026-11-25 | agy onboarding early; R-261 in parallel. [full] | applied: pending | 718 |
| 718 | 2026-11-25 | agy guard merged early; probe <= 5. [full] | applied: pending | 713 |
| 717 | 2026-11-25 | Q28 A: 712 set frozen; <= 135 Haiku calls. [full] | applied: pending | 712, S04, S05 |
| 716 | 2026-11-25 | Q27 A: fresh large-build worker above ~200K. [full] | applied: pending | S15 |
| 714 | 2026-11-25 | Q25 A: slot order. [full] | applied: pending | 712, 713 |
| 712 | 2026-11-24 | Q24 B: edit jobs auto refs OFF; edit-path reader before L40S. [full] | applied: pending | 697, 706 |
| 711 | 2026-11-24 | Q23 A: merged_vlm off (C11). [full] | applied: pending | 706 |
| 708 | 2026-11-24 | Gemini full peer after agy acceptance + bake-off. [full] | applied: pending | 696, 709 |
| 706 | 2026-11-24 | Q13–17 A: temporary Haiku C11 planner/reader authority only for 8 GB laptop gen; edit blocked. Byte-identical report to configs/authority/. c11-haiku-laptop <=300 calls for E2E/demo. Local 2B untrusted; stay provider-neutral, measure L40S 27B. [full][p29] | applied: pending | 697, 693 |
| 705 | 2026-11-24 | Q12 A: 2B 15-row subset; fail -> full frozen set on Haiku (693, <=222 calls, lmf691-haiku). 2B 0/45, Haiku 208/225. [full][p29] | applied: pending | 693, 697 |
| 704 | 2026-11-24 | Q11 A: Opus C11 round 4 whole-class fix + one Codex check; parallel 2B run. [full][p29] | applied: pending | 697 |
| 703 | 2026-11-24 | Q10: <=3 busy agents incl. Codex/Gemini. Mechanical 4E: one Step 0, one Codex review per 3–4 turns. Full P2/security/evidence process. [full][p29] | applied: pending | 641 |
| 702 | 2026-11-24 | PM can approve evidence-format change only with unchanged profile numbers and test proving old records readable. Report digests (9A). [full][p29] | applied: pending | 700 |
| 701 | 2026-11-24 | "8 A": keep all PM ratchet rulings. | applied: pending | 694 |
| 700 | 2026-11-24 | PM approves stricter/bug-fix 4E preserving every committed value (refusal test + Codex review); ask for loosening, job-result or evidence-format change. [full][p29] | applied: pending | 694 |
| 699 | 2026-11-24 | Q6: 4A +2 fail-closed rounds, Codex check each, then known limit with source count. [full][p29] | applied: pending | 694 |
| 610 | 2026-11-08 | Claude as needed. [full][p29] | applied: pending | ops |
| 609 | 2026-11-08 | LMF-CAPS one review; parallel LMF queue; agy parity finished. [full][p29] | applied: pending | LMF |
| 608 | 2026-11-08 | ACL A: root/.tmp flags stay, worktree reset only. Both agy parity reviews. [full][p29] | applied: pending | ops |
| 602 | 2026-11-08 | Codex image tool on: prompt vs model-limit check, failed jobs only, 1 image; never R-261 evidence. | applied: pending | ops |
| 596 | 2026-11-07 | Codex back as full worker. [full][p29] | applied: pending | ops |
| 595 | 2026-11-07 | "B": no usage saving this week; value per token, code quality. | applied: pending | ops |
| 594 | 2026-11-07 | Keep docs current. [full][p29] | applied: pending | ops |
| 592 | 2026-11-07 | Opus when needed; less usage, best code. | applied: pending | ops |
| 591 | 2026-11-07 | "sửa hết" hardcode, then the plan; keep loopback, SAM 3 English only. | applied: pending | LMF |
| 590 | 2026-11-07 | "ok": 504 list on board, no answer = run; L40S own go; report review share. | applied: pending | GPU |
| 589 | 2026-11-07 | "A2": no image word code; two readers, machine checks; mismatch -> review; VLM by config. | applied: pending | LMF |
| 588 | 2026-11-07 | "option A": fields cut over (image: 589). | applied: pending | LMF |
| 587 | 2026-11-06 | Logout, nothing left: stop fully. | applied: pending | ops |
| 586 | 2026-11-06 | "2 B": worker cost may pass ~$1,279; keep working. | applied: pending | quota |
| 585 | 2026-11-06 | "1 A": run 2 plain miss: lists stay, fix, one rerun in pool, then stop. | applied: pending | LMF |
| 581 | 2026-11-06 | Code to target, no wait; save usage, best quality; agy first. | applied: pending | agy routing |
| 571 | 2026-11-06 | A: Haiku overlay cross_check; L40S off until local 27B passes probe 4 there, then on; fail stays off. [full][p29] | applied: pending | T-FOLD-RISKS |
| 570 | 2026-11-06 | A: on gates passing, edit_fold_check cross_check only for Haiku/L40S; 2B off. [full][p29] | applied: pending | T-FOLD-RISKS |
| 569 | 2026-11-06 | A: adjacent participle depicts, separated orders. Pre-registered V02 test. [full][p29] | applied: pending | T-FOLD-RISKS |
| 567 | 2026-11-05 | UI prompt text in memory only (S30 ambitious). [full][p29] | applied: pending | T-TEST-UI |
| 565 | 2026-11-05 | Claude reference limit above arm budget refused. [full][p29] | applied: pending | T-VLM-GAPS-1B |
| 564 | 2026-11-05 | 1B keeps 3 providers selectable; 5 PM rules. [full][p29] | applied: pending | T-VLM-GAPS-1B |
| 563 | 2026-11-05 | Haiku pool 1000 calls without per-run ask. V21/V22 A/B <=50. [full][p29] | applied: pending | T-FOLD-RISKS |
| 562 | 2026-11-05 | One carrier rule for both folds; fix 2 fold risks. [full][p29] | applied: pending | T-LEDGER-FOLD |
| 559 | 2026-11-04 | 1A/2A: recheck edited target dependents; re-span edit negative. [full][p29] | applied: pending | T-LEDGER-FOLD |
| 560 | 2026-11-04 | VL-2B text default 1024; image after parity and FLUX residency. [full][p29] | applied: pending | T-VL-EMBED |
| 558 | 2026-11-04 | Qwen3-VL-Embedding-2B text+image; mixed-language set. [full][p29] | applied: pending | T-VL-EMBED |
| 557 | 2026-11-04 | Haiku 200 calls/job (439: 500), serial jobs. [full][p29] | applied: pending | demo 2, 504, e2e-027 |

