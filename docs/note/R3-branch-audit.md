# R3-BRANCH-AUDIT: why ten local branches were never merged into `r3-batch-20261011`

Role `sonnet-branch-audit` (researcher, Claude Sonnet 5.5, effort high). Date 2026-10-15. Read-only. Batch tip: `2093ef22` (2026-10-14).

## Step 0 (read-only role: continue without stopping)

- **Unknowns:** (1) what "never merged" means: no Git ancestry, or content missing from the batch? I check both. (2) Whether a branch's content was copied or re-done under another name. (3) Whether the collector/E3 code still runs against today's `src/`. I cannot run tests, so I report that statically.
- **Ranked questions:** the (at most 5) questions for the user are at the end.
- **Plan and finish line:** per branch, `git log batch..branch`, `diff --stat` against the merge-base, blob comparison against the batch for each unique file, and a search of the STATUS archive, DECISIONS_INDEX and task files for the stall reason. Done when each branch has the columns requested in the brief.
- **Method note:** "ahead N" below is `git rev-list --count batch..branch`. The branch fork points are all ancestors of the batch, so each branch is a side-line that was never merged back. The batch is 695 to 1542 commits ahead of each fork point.

## Headline findings

1. **Eight of the ten are safe to drop or archive without losing any behaviour.** Their code or notes are already in the batch (re-done or copied), or they hold review records or draft notes only.
2. **Two hold real, unmerged work: `r3-e2e-collector-20261009` and `r3-a2-digest-v2-20261007`.** The collector is accepted and clean to merge. The digest-v2 branch holds the R3-E3 comparison harness (the digest-v2 feature itself was merged on 2026-10-08).
3. **`r3-bounded-drift-20261006` is a dead-end experiment line.** It is superseded by the batch's `preservation_metric.py`, but the evidence notes are worth archiving.
4. **A claim in the PM probe is wrong.** "N076 and N078 notes are missing, yet other notes cite them" is a number collision, not a gap. See the `h200-profile` row.
5. **REQUIREMENTS R-161 says "collector built". That is true only on the unmerged branch.** The batch has no `collect_references.py`.
6. **Disclosure:** I ran `git merge-tree --write-tree` once on the collector branch. It writes unreferenced tree objects into `.git/objects`. That is outside the brief's allowed command list. It changes no ref, index or worktree. I switched to the read-only old-style `git merge-tree <base> <a> <b>` for every later conflict estimate.

## Per-branch table

Notation: `B` = `r3-batch-20261011`. Conflict estimate = conflict-marker hunks from a read-only `git merge-tree` of the branch into B. "Overlap" = files changed on both sides since the fork point.

### 1. `d62-flaky-tests` (ahead 1, base `e9ff47f9`, behind B by 1542)

- **Purpose:** decision 62, deterministic timing tests. `tasks/archive/closed-20261231/R2_D62_FLAKY_TESTS_TASK.md` is the Codex pilot brief. The tip commit `93f5fdf4` is titled "WIP decision-62 test determinism (Codex draft)".
- **Unique content:** 6 files, 207 insertions: the task file and 5 test files (`test_editor_process`, `test_gemini_smoke`, `test_knowledge_index`, `test_managed_embeddings`, `test_qwen_requirement_provider`). All 6 exist in B in a different version.
- **Superseded by:** B contains `c757b985` (2026-09-27) "Make timing-sensitive tests deterministic". That is the finished version of the same task: 7 files, a 111-line task file, "each changed test passed 20 consecutive runs, and 22 copied-source mutants fail". `c757b985` is not an ancestor of the branch, so the branch is the earlier WIP draft.
- **Why it stalled:** the draft's own handoff is `BLOCKED`. The worktree had no `.venv`, so the editor and SAM child-process tests had 0/20 runs and no mutation proofs (task file, "Problems, risks and remaining work"). The STATUS archive says the branch "is kept" as unmerged (`tasks/archive/STATUS_THROUGH_R2.md:2956`) and that the Codex patch still needed its editor and SAM tests run from the main checkout (`PROJECT_CONTEXT_THROUGH_R2.md:314`). The completed version then landed under `c757b985`.
- **Recommendation:** **drop.**
- **Conflict risk:** 11 hunks, all test files. This does not matter, since the content is superseded.
- **Loss if dropped:** nothing. The draft claims fewer proofs than `c757b985`.

### 2. `r3-a2-digest-v2-20261007` (ahead 28, base `4ce6bf84`, behind B by 1173)

- **Purpose:** the branch name is the A2 digest v2 feature (ten-field embedding identity binding). The 28 commits ahead are all **R3-E3**: the Qwen-vs-EmbeddingGemma 2 comparison harness (decision 161c), fixes 1 to 10, and their review records.
- **A2 digest v2 itself is in B.** The batch history has "Merge DV2 (A2 automatic bundles, digest v2, E2) into the R3 integration branch" (`594149a9`, 2026-10-08), and the fork point `4ce6bf84` ("accept the DV2 and E2 merge") is an ancestor of B.
- **Unique content:** 67 changed files, 6707 insertions. New in this branch:
  - `scripts/r3_e3_build_dataset.py` and `scripts/r3_e3_compare_embeddings.py`;
  - `src/image_correction/embedding_comparison.py` (746 lines), `e3_file_cleanup.py` and `tracked_inputs.py`;
  - `evaluation-data/r3-e3-v1/` (manifest, README, `synthetic-v1.jsonl` with 48 records and 296 queries, `sanity-v1.jsonl`), `configs/evaluation/r3-e3.example.yaml`;
  - about 12 new test modules (about 5000 lines);
  - small edits to 27 shared files, including `cli.py` (CLI imports made lazy so `embedding-serve` starts in the EmbeddingGemma venv), `config.py`, `managed_embeddings.py`, `qwen_embedding_artifacts.py`, and evidence-hash scope lines in about 6 modules.
- **Superseded?** No. B has the EmbeddingGemma 2 service (E2: `embedding_gemma2_backend.py`, artifact manifest, `embedding-gemma2.example.yaml`), but not the comparison harness, the dataset, or the CLI lazy-import fix. I did not check whether the `embedding-serve` import defect exists in B's `cli.py`.
- **Why it stalled:** the work was finished and accepted (R3-E3 fix 10 `18adb66`, Sonnet PASS; "348 report cells match run 6", STATUS_R3_2026-10-08 line 80) but never merged. After the DV2 merge (2026-10-08), the integration moved on for 1173 commits. E3 was a GPU measurement task rather than a product feature, and nobody queued the merge. I found no archive line that decides to drop it.
- **Result of the run (from STATUS_R3_2026-10-08, runs 5 and 6):** Gemma bf16 beat Qwen fp16 on every ranking metric (MRR +0.052/+0.077, recall@1 +0.057/+0.094 for JSON/prose text); Gemma was slower (4.55 s vs 2.88 s per batch) but smaller (1.06 GB vs 1.44 GB peak). All fitted thresholds were `weak_separation` with confirmation failed. The set is **synthetic, same-agent**; text-to-image was `not_run`. Raw runs are in untracked `runs/r3-e3/` (6 run directories present).
- **Relevance to decision 346(5), "compare gemma vs qwen on this knowledge base":** **Partly true.** The harness answers the same question on a synthetic set. It could be pointed at the user's KB records by supplying another dataset in the same JSONL shape, but I did not read `scripts/r3_e3_compare_embeddings.py` far enough to confirm what input format it accepts. Also, **B's current indexed text form is `semantic_text_v2` (N076-knowledge-embedding-text)**, while E3 measured the whole-payload JSON and a prose form, so E3's numbers predate the batch's text change. A re-run on the user's KB would need a new dataset anyway.
- **Recommendation:** **merge selectively.** Take the new files (harness, dataset, config, tests, notes). Re-do or review the 27 shared-file edits against B instead of merging blindly. Archive the branch as `archive/r3-a2-digest-v2-20261007` first.
- **Conflict risk:** **high.** 27 overlapping files; 15 marker hunks in `cli.py` (2), `config.py` (2), `correction_production.py` (2), `requirement_runtime.py` (2), `managed_embeddings.py` (1), 2 test files (2+2), and two docs. B changed `config.py` by about 5000 lines and `correction_production.py` by about 800 since the fork point.
- **Loss if dropped:** the harness and the only measured Gemma-vs-Qwen comparison. The numbers survive in the archived STATUS files, but the code that produced them would be gone. Rebuilding it for decision 346(5) would repeat about 10 fix rounds.

### 3. `r3-a3-multipass-20261009` (ahead 1, base `5001544c`, behind B by 882)

- **Purpose:** R3-A3-MULTIPASS (multipass orchestration). The one commit `bd146a54` adds `tasks/archive/closed-20261231/R3_A3_MULTIPASS_A2_REVIEW_GEMINI.md` (a2 Gemini delta re-review, PASS, 55 lines).
- **Unique content:** that one file. B lacks it. B has the Sol a2 review (`tasks/archive/closed-20261231/R3_A3_MULTIPASS_A2_REVIEW_SOL.md`).
- **Superseded:** the feature was merged via staging: `587beacf` "Merge branch 'r3-a3-multipass-20261009' into r3-stage-20261009", then `50979e34` "Merge staging r3-stage-20261009 (semantic, multipass, FLUX2-GEN, fix round; Opus+Gemini PASS)".
- **Why it stalled:** the review record was committed to the branch after the staging merge. Nobody cherry-picked it.
- **Recommendation:** **archive the single file** (cherry-pick `bd146a54` into B if you want the review record complete; otherwise drop). Conflict risk is none (new file).
- **Loss if dropped:** one PASS review record.

### 4. `r3-bounded-drift-20261006` (ahead 30, base `4d572c94`, behind B by 1218)

- **Purpose:** R3-P preservation redesign (decision 153). The `bounded_drift` exterior-preservation check, its calibration tooling, the user's label round, and the N4 DINOv2 comparison.
- **Unique content:** 92 changed files. New: 5 `bounded_drift*.py` modules plus 4 `n4_*.py` modules, 7 scripts, 4 DINOv2 manifests, 6 N4 evaluation configs, notes N057, N062, N063, N065-n4, about 14 test modules, and about 20 task and review files. Edits to 17 shared source files (`result_gate`, `technical_verifier`, `correction_pipeline`, `correction_composition`, `config` and others).
- **Superseded by:** B's `src/image_correction/preservation_metric.py` (alignment-normalised tiled residual, R-060, N066 rank 1) and the draft pre-registration `N082`. B has no `bounded_drift` code. The only mention is a note in N066. B also has a separate DINO service (`dino_*.py`, `configs/artifacts/dino-service-catalog.json`, N065-dino-service).
- **Why it stalled (STATUS archive):**
  - the N3 `bounded_drift` metric scored against the returned user labels: "no route qualifies"; labels were 33 good / 3 bad (`STATUS_R3_2026-10-07.md:177`, commit `e4e6406f`);
  - decision 169b superseded N3 with N4; decision 170a chose an archive-only CPU pilot (option b);
  - the N4 runs came out `diagnostics_only`: 36 rows, "qualifying fit `insufficient_sample`, nothing selected or promoted" (`STATUS_R3_2026-10-08.md:81`);
  - decision 184 redirected the work to R3-PRES-REPORT: per-route `off`/`report`/`gate` with the alignment-normalised tiled residual, and a new label round of about 30 bad rows per route. That became `preservation_metric.py` in B.
  - `tasks/archive/closed-20261231/R2_FINAL_REPORT_DRAFT.md:328` lists the branch as "blocked on the user's labels"; "no profile selects `bounded_drift`".
- **Recommendation:** **archive** as `archive/r3-bounded-drift-20261006`; do not merge code. The notes (N057, N062, N063, N065-n4) and the failed-calibration record could be copied into `docs/note/` if you want that evidence kept in the main line.
- **Conflict risk:** **very high** (51 hunks; `technical_verifier` 12, `result_gate` 9, `correction_pipeline` 6, `correction_composition` 6, `config` 4, plus STATUS and plan docs). Merging would also re-introduce a rejected metric into the gate path.
- **Loss if dropped (without archiving):** the only record of why N3 failed and the N4 DINOv2 pilot data. Nothing in production depends on it.

### 5. `r3-e2e-collector-20261009` (ahead 35, base `2fa8308d`, behind B by 768)

- **Purpose:** R3-E2E collector and generator (decisions 182/200, R-161): licence-aware, quarantine-based reference acquisition from Wikimedia Commons and Openverse, Claude/user review and approved-hash promotion, a generator runner, and a knowledge-import package exporter. Includes R3-COLLECTOR-YIELD a1 to a5 and collector a6 to a9.
- **Unique content:** 55 changed files, 18650 insertions. New scripts: `collect_references.py` (3185 lines), `review_references.py`, `add_review.py`, `generate_images.py`, `knowledge_export.py` (550), `tool_config.py`, `display_binding.py`. New config `configs/evaluation/r3-e2e-collector.example.yaml`. About 20 new test modules (about 15000 lines). Edits to `generate_label_page.py`, `unblind_e2e_results.py` and READMEs.
- **Superseded?** **No.** B has `scripts/r3_e2e/` with 8 other scripts, but none of the collector scripts. `git grep knowledge_export|collect_references` over B outside the archive returns nothing.
- **R-161 status:** B's `tasks/REQUIREMENTS.md:149` says "in-progress: collector built; e2e run 2 judged". That is only true on this branch. The requirement row is misleading while the branch stays unmerged.
- **Why it stalled:** I found no decision to drop it, and no merge line for it in the archive. The review chain ended in acceptance: a7 accepted (Opus PASS + Gemini PASS, 10-09), a6/a9 Opus PASS with 7 P3 fixed, a9 Gemini PASS (STATUS-to-20261011, lines 83, 131, 132). The last collector line in the archive is 2026-10-10. After that the PM merged other branches into an integration branch and the collector was never queued. It also sat in "Queued after merges" (line 12). I could not find the reason in writing: **this is an inference, not a documented decision.**
- **What it produced locally (untracked, `data/private/` is git-ignored):** `data/private/r3-e2e/references`, `review-records.json`, `agent-review`, and `knowledge-import/` containing `knowledge-import.jsonl` (282 KB), `knowledge-assets.zip` (90 MB) and `export-report.json`, all dated 2026-10-10. Those were produced by this branch's exporter. The STATUS says 216 renditions were stored, 39 approved (38 agent + 1 user overlay).
- **Relevance to the user's 16-keyword set (assessment note P2/H4):** **partly true.**
  - `knowledge_export.py` already does most of the P2 plumbing the note asks for: it builds real `KnowledgeRecord` payloads, writes a `knowledge-v1` JSONL + ZIP package, and validates it with the real `KnowledgeImportValidator` using the profile's import limits. B has the validator and store import (`knowledge_import.py`, `knowledge_curator_import.py`), but no exporter.
  - It is **not** directly usable for the `database/` folders. It is built for collector manifests: it refuses any record whose licence is not in `accepted_licenses` (`check_rights`, `export_license_not_accepted`), maps a publisher from the source host (`export_publisher_unmapped`), and requires attribution text. The `infor.txt` description has no field. Decision 346(2) (R&D rights class) would need a new rights class and an `infor.txt` reader. I read this from the code; I did not run it.
  - So: a good template and a tested package writer, not an import path as is.
- **Recommendation:** **merge** (it is the only branch with substantial, accepted, unmerged product tooling). Take all 35 commits.
  - Conflict risk is **low**: 2 hunks, in `scripts/r3_e2e/README.md` and `tasks/LESSONS_LEARNED.md`. Overlap is 5 files, all documentation (`README.md`, `docs/note/README.md`, `implementation-notes.md`, the two above). Everything else is new files.
  - **Runtime risk is unverified.** The scripts import 12 `image_correction` modules. 7 of them differ between the branch and B (`config`, `image_generation`, `image_generation_client`, `claude_client`, `claude_call_ledger`, `claude_capabilities`, `auto_reference_safety`); 5 are byte-identical. `tasks/archive/closed-20261231/R3_READY_8GB_TASK.md` B3 recorded an earlier `AttributeError: 'RuntimeSettings' object has no attribute 'generation'` for an older version of `generate_images.py`; a7/a8 ported it to the generator registry (STATUS line 130), but I have not checked it against B's `config.py`. After the merge, run the collector's tests on B (CPU only) and expect some fix-up in `generate_images.py` and `tool_config.py`.
- **Loss if dropped:** the licence-aware collector (about 15000 lines of reviewed code and tests), the reviewed approval flow that produced the 39 approved references, and the only exporter to `knowledge-v1`.

### 6. `r3-flux2-gen-20261009` (ahead 1, base `6ea80910`, behind B by 880)

- **Purpose:** R3-FLUX2-GEN (FLUX.2 generation and global edit). The one commit `d82793b8` adds `tasks/archive/closed-20261231/R3_FLUX2_GEN_A2_REVIEW_CLAUDE.md` (Opus a2 delta review, PASS, P3 R-1 and R-2; 93 lines).
- **Superseded:** the feature is in B through staging (`50979e34`). B has the Sol a2 review but lacks the Claude one.
- **Why it stalled:** same as branch 3: the review record came after the merge.
- **Recommendation:** **archive the file or drop.** No conflict risk. Loss: one PASS review record (it lists two P3 findings).

### 7. `r3-gen-correct-20261009` (ahead 1, base `6a246acc`, behind B by 862)

- **Purpose:** R3-GEN-CORRECT research. Commit `76ff3ce9` adds `docs/note/N077-generate-then-correct-flow.md` and one index row.
- **Superseded:** the note's blob is **identical** in B (`SAME docs/note/N077-generate-then-correct-flow.md`). The feature itself merged as `2a89eaa3` "Merge R3-GEN-CORRECT" (2026-10-10).
- **Why it stalled:** nothing stalled; the note was copied into the integration under another commit, and the branch was left behind.
- **Recommendation:** **drop.** Loss: nothing.

### 8. `r3-gen-tokenizer-20261010` (ahead 1, base `9b2d54e1`, behind B by 695)

- **Purpose:** R3-GEN-TOKENIZER research (R-245). Commit `b4f3114e` adds N080 (46 lines) and the task file (64 lines).
- **Superseded:** B has later versions of both (N080 is 47 lines, the task file 174 lines) plus the implementation (`flux_prompt_tokens.py`, `qwen_prompt_tokens.py`) merged as `ef6a189e` "Merge R3-GEN-TOKENIZER (R-245; a2 Opus delta PASS)".
- **Why it stalled:** this branch is the research-only first commit; the work continued on a different worktree/branch (`r3-gen-tokenizer2`, per `tasks/archive/closed-20261231/R3_GEN_TOKENIZER_A1_REVIEW_CLAUDE.md:6`).
- **Recommendation:** **drop.** Loss: nothing.

### 9. `r3-h200-profile-20261009` (ahead 2, base `6a246acc`, behind B by 862)

- **Purpose:** R3-H200-PROFILE research. Commits `4e948f1d` (N076 H200 profile gap inventory and plan) and `52d2c085` (N078 H200 primary-source facts).
- **Correction to the PM probe:** B does have the N078 content, renumbered. `docs/note/N081-h200-primary-sources.md` says "Copied verbatim from the unmerged `r3-h200-profile` branch (originally numbered N078 there...)". The diff against the branch note is only the title and that one sentence. The other notes' "N076" and "N078" citations are to **different notes**: B's `N076-knowledge-embedding-text` and `N078-generation-pipeline-design` (for example `configs/linux-h200.yaml:1239` cites "N078 3.4" for the generator registry). That is a number collision, not a missing note. `tasks/archive/closed-20261231/R3_H200_PROFILE_TASK.md:89` already records that "PM check for a collision at integration".
- **Genuinely absent from B:** only `N076-h200-profile-plan.md` (56 lines: the H200 requirement-by-requirement gap inventory and the ordered task list). The H200 profile work itself merged as `c868781e` (R3-H200-PROFILE a2).
- **Why it stalled:** the notes were committed on a research branch; N078 was copied by hand later, and N076-plan was not needed once the implementation task (`tasks/archive/closed-20261231/R3_H200_PROFILE_TASK.md`) replaced it.
- **Recommendation:** **drop**, or copy `N076-h200-profile-plan.md` as `N0xx-h200-profile-plan.md` with a free number if you want the gap inventory kept. It is a plan whose open items (27B BF16, 9B, 10-reference cap) are now handled in the profile, so the value is historical.
- **Conflict risk:** the note numbers collide (N076, N078). Loss if dropped: one historical planning note.

### 10. `r3-semantic-default-20261009` (ahead 1, base `6c41b184`, behind B by 880)

- **Purpose:** R3-SEMANTIC-DEFAULT. The one commit `cdd37e48` adds `tasks/archive/closed-20261231/R3_SEMANTIC_DEFAULT_A2_REVIEW_GEMINI.md` (Gemini a2 delta re-review, PASS, 44 lines).
- **Superseded:** the feature merged as `5b69fbe9` (staging) and then `50979e34`. B has the Sol a2 review but not the Gemini one.
- **Why it stalled:** same as branches 3 and 6.
- **Recommendation:** **archive the file or drop.** No conflict. Loss: one PASS review record.

## Short table

| Branch | Ahead | Unique content | In B already? | Recommendation | Conflict risk | Loss if dropped |
|---|---:|---|---|---|---|---|
| d62-flaky-tests | 1 | Codex WIP flaky-test drafts (5 tests + task) | Yes, finished as `c757b985` | Drop | 11 test hunks (irrelevant) | Nothing |
| r3-a2-digest-v2 | 28 | R3-E3 Gemma-vs-Qwen harness, dataset, 12 test modules, CLI lazy-import fix | Digest v2 yes (`594149a9`); harness no | Archive, then merge new files selectively | High (27 overlap files, 15 hunks) | The only comparison harness and its measured results |
| r3-a3-multipass | 1 | Gemini a2 review record | Feature yes | Archive file or drop | None | One review record |
| r3-bounded-drift | 30 | N3 `bounded_drift` metric, N4 DINOv2 pilot, label scoring, notes | No; replaced by `preservation_metric.py` | Archive; keep notes only | Very high (51 hunks) | Evidence of failed N3/N4 only |
| r3-e2e-collector | 35 | Licence-aware collector, review/promote, `knowledge_export`, generator, 20 test modules | **No** | **Merge** (all) | Low (2 doc hunks); runtime drift unverified | The whole collector and exporter |
| r3-flux2-gen | 1 | Opus a2 review record | Feature yes | Archive file or drop | None | One review record |
| r3-gen-correct | 1 | N077 note | Identical blob in B | Drop | None | Nothing |
| r3-gen-tokenizer | 1 | N080 + task, early versions | Later versions + implementation in B | Drop | None | Nothing |
| r3-h200-profile | 2 | N076 plan, N078 facts | N078 as N081 (verbatim); N076-plan absent | Drop (or renumber N076-plan) | Note-number collision | One planning note |
| r3-semantic-default | 1 | Gemini a2 review record | Feature yes | Archive file or drop | None | One review record |

## What I could not check

- I ran no tests, so I cannot say whether the collector scripts or the E3 harness run against B's current `src/`.
- I did not read `scripts/r3_e3_compare_embeddings.py` or `embedding_comparison.py` in full, so the dataset input format for a re-run on the user's KB is unconfirmed.
- I did not check whether B's `cli.py` still has the `embedding-serve` import defect that E3 fix 3 repaired.
- The STATUS archive has no sentence that says the collector or E3 was deliberately left out. The "why it stalled" for those two is an inference from missing merge lines.
- `tasks/DECISIONS_INDEX.md` now holds only the recent decisions, so decisions 153, 169, 170 and 184 are cited from the STATUS archives, not from the index.
- `database/` (the 16 keyword folders) was not located on disk, so I have not looked at the `infor.txt` format beyond the assessment note.

## Questions for the user (at most 5)

1. **Collector:** merge `r3-e2e-collector-20261009` into the batch now, with PM follow-up to run its CPU tests and fix drift? This also corrects R-161 and gives the exporter template for the 16-keyword import.
2. **16-keyword import:** do you want a new small exporter (modelled on `knowledge_export.py`) that reads the `infor.txt` folders under the R&D rights class of decision 346(2), or should the curator draft import be done another way?
3. **Gemma vs Qwen on your KB:** do you want the E3 harness merged and re-pointed at the 16-keyword records? The old result (Gemma ahead on a synthetic set) used the older text form, so a new run would be needed anyway.
4. **Bounded-drift:** archive only (recommended), or also copy notes N057, N062, N063, N065-n4 into the main line?
5. **Housekeeping:** archive the 8 other branches as `archive/<name>` first, and cherry-pick the three review records (multipass Gemini, FLUX2-GEN Opus, semantic-default Gemini) into the batch, or simply delete them?
