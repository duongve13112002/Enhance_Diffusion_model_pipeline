> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Handoff for user review, 2026-09-28 (paused state)

Written by the Claude PM (Opus 5.5) when the user paused work on 2026-09-28, about 14:45 Asia/Saigon.

**How to use this file:**
- It is self-contained, so the user can review it and hand it directly to Codex.
- Nothing continues until the user says so.
- Every claim cites a file, a commit or a Codex job result. The PM has not re-run anything that is labelled "Codex reported".
- Nothing listed as `not_run` has been run.

## 1. Snapshot

| Item | State |
|---|---|
| Branch / HEAD | `main` at `efc7026`, pushed to origin/main. CI stays `not_run`: the GitHub Actions quota has been exhausted since 2026-09-27. |
| Project state | `IMPLEMENTING` R2 |
| Working tree | Uncommitted: the FLUX prompt-budget WP after Sol attempt 2 (55 modified and 6 new files), plus the PM's own `tasks/STATUS.md` edit (decision 100 text). Nothing is staged. |
| Active WP | "FLUX correction prompt budget" (decision 100). Attempt 2 is done; independent QA2 is **not_run**. |
| GPU | No project process was left running. The last GPU work was job `-f` and the G1 re-run; both ended at 0 MiB. |
| Codex jobs | None running. |

## 2. What was done this session

### 2.1 User decisions recorded in `tasks/STATUS.md` (items 93-100)

- **93:** A01 threshold `min_blocking_uncovered_run_units: 1`.
- **94:** trust boundary. In-process callers are trusted; durable and external inputs go through the reviewed-authorization registry.
- **95:** Gemini planner comparison.
- **96:** WP12-B3 dummy TLS material goes in `.tmp/`, not `.secrets/`.
- **97:** no live Gemini arm; the replay (N045) answered the question. The R2 Gemini budget is unchanged: 0 of 50 used, 25 by the PM reading.
- **98:** the WP10 re-review is delegated to an agent. Its `reviewer_id` names the agent, and it is labelled "agent-reviewed under user delegation".
- **99:** two extra Astra attempts for the decision-76 WP. Both were used, and the second passed.
- **100:** a compact, budget-aware FLUX compiler plus early exact-tokenizer checks (A at review-bundle creation, B before dispatch). No truncation and no silent drops.

### 2.2 Commits pushed (none has a `Co-Authored-By` trailer)

1. **`e97c159`** "Harden reviewed authority, coverage and verification for decision 76". This is the D76/78 WP: A01, A03, A08 and the registry trust boundary.
   - Eight attempts: Sol ×3, then Astra ×5.
   - QA8 READY: `.tmp/codex-reviews/d76-qa8.txt`.
   - History: `tasks/R2_D76_AUDIT_FIXES_TASK.md`.
2. **`40d2eee`** "Rebind editor evidence to the post-decision-76 GPU re-run". G1 regenerated 10 editor reports under `runs/r2-d76-g1/20260928-093818/`.
   - All 10 passed, and all 49 candidate PNGs are byte-identical to the B2f run.
   - G2 rebound `configs/dev.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/README.md` and `docs/editors.md`.
3. **`efc7026`** "Record the WP10 re-authorization attempts and the FLUX prompt-length block".

### 2.3 WP13 Gemini replay (decision 95, N045)

The identical-prompt replay of the stored Gemini replies scored:
- Gemini 1/5 effective and 15/31 gold items;
- Qwen 0/5 and 4/31.

Conclusion: this is mostly a Qwen model limit, plus a residual contract limit (planner items are compound, with no verified attribute binding). See `docs/note/N045-wp13-gemini-planner-replay.md`.

### 2.4 WP10 re-authorization (decision 98): two jobs failed, both correctly fail-closed

- **Profile:** `configs/evaluation/wp10-reauth.local.yaml` (git-ignored).
  - SHA-256 `2035683962a586e2154afe77c73e29428a9b319426f5119ec1b1b79e4c2f3c73`.
  - Threshold 1, plus 14 evidence replacements. It differs from `configs/dev.yaml` only in local paths.
  - **The FLUX-budget WP changes this** (see §4 step 3): the profile needs the new FLUX prompt-contract fields and fresh evidence.
- **Job `r2-tags-mug-reauth-20260928-e`:** reviewed and registered by the PM with reviewer id `agent-pm-claude-opus-5-5-user-delegated-20260928`.
  - Codex then POSTed `plan-review` while `sam3-serve` was not running. Support failed with `sam_execution_failed`, and the job became terminal (`candidate_outcome_not_retry_safe`).
- **Job `r2-tags-mug-reauth-20260928-f`:** reviewed and registered the same way (authorization `auth-r2-tags-mug-reauth-20260928-f`). All services were up.
  - The FLUX listener refused the instruction with HTTP 422 `prompt_too_long`, because 810 chat-templated tokens exceed 512. This happened **after** the single-use authorization was consumed, so the job is terminal.
  - Diagnosis: `.tmp/flux-prompt-diag/REPORT.md`. The fixed template alone was 281 tokens, and repeated preservation clauses with ids added 188.
- **What still passed:** the VLM concurrency smokes (overlap 3.894 s and 4.347 s) and the stages planner and audit path.
- **Evidence:**
  - packets under `runs/wp10-reauth/tags-mug-20260928-reauth-{e,f}/packet/`;
  - partial manifest `runs/wp10-reauth/evidence-manifest.json` (`b435c2b3…`), which is **incomplete**: it has no authentic candidate and no verifier stage.
- Records: `tasks/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md` from about line 353 to the end, and two new entries in `tasks/LESSONS_LEARNED.md`.

### 2.5 max_sequence_length research (the user's question)

Source: `.tmp/codex-reviews/flux-maxseq-research.txt`, summarised in N046.
- **Pinned library:** diffusers `0.41.0.dev0` (commit `e0118ade2f60`). Its Klein pipeline defaults `max_sequence_length=512` and accepts a larger value. Code inspection found no architectural cap at 512.
- **Text encoder and tokenizer:** Qwen3 `max_position_embeddings` is 40960, and the tokenizer's `model_max_length` is 131072.
- **Not documented:** there is no model-card statement about the training sequence length. Quality above 512 is therefore an **open empirical question**. The 8 GB VRAM cost of 1024 tokens is also unmeasured.
- **Project label:** 512 is now labelled the "currently qualified project ceiling", not a model maximum.
- **Open user decision:** whether to schedule a GPU experiment comparing 512 and 1024 (quality and memory) after this WP. See §6.

## 3. FLUX prompt-budget WP (decision 100): current detail

- **Task file:** `tasks/R2_FLUX_PROMPT_BUDGET_TASK.md`, sections Attempt 1 and Attempt 2, each with a Configuration audit, stale inventory and handoff.
- **Research note:** `docs/note/N046-flux-correction-prompt-budget.md`.

### Attempt 1 (Sol, `task-muktr7fr-815she`)

- New files: `src/image_correction/flux_correction_prompt.py` (compiler `flux_correction_compact_v1`) and `src/image_correction/flux_prompt_contract.py`.
- Check A (`needs_review` before a review bundle exists) and check B (`unsupported` before network dispatch).
- The route and listener `flux_prompt_contract` settings: a max-token ceiling of at most 512, and a seven-file tokenizer identity plus chat-template identity checked against the approved component manifest.
- The listener advertises the contract in its capability (v5 FLUX evidence), and the route verifies it.
- All 76 FLUX-bearing YAML files were updated: 6 tracked and 70 ignored local ones.
- Job-f plan: 106 tokens. Suite: 5028 passed, 28 skipped.

### QA1 (fresh read-only Sol, `task-mukw7iwy-nueain`): NOT READY

Result: `.tmp/codex-reviews/flux-budget-qa1.txt`.
- **P1:** reference-bearing FLUX routes had no check A. A validated 547-token reference plan could consume an authorization.
- **P1:** a plan could pass check A and then fail final compilation. The compact compiler first ran V06, which rejects literal `{{...}}` text.
- **P1:** edit-to-requirement and target binding was lost. Swapping the red-apple and blue-pear edits produced identical text.
- **P2:** V06's fixed guidance (curvature, occlusion, lighting, geometry, size and aspect) was dropped.
- **P2:** 512 was mislabelled as the model maximum.

### Attempt 2 (Sol, `task-mukwiad0-45bnwb`)

Result: `.tmp/codex-reviews/flux-budget-a2-result.txt`. Codex reported:
- **Reference routes:** new `src/image_correction/flux_prompt_preflight.py`. Each candidate FLUX route counts its own final compiled text before the review bundle. Trusted registration and import recheck the selected route before storing an authorization, and reference check B runs before dispatch. A validated 687-token reference plan is refused.
- **Invariant A ⇒ B:** check A calls the same final compilers as dispatch. The compact compiler no longer depends on V06, so literal `{{REPAIRS}}` compiles on the compact route. The reference route still also runs V06 at check A. B recounts before transport.
- **Binding:** each change carries its linked requirement text and area. The swap test changes the output deterministically.
- **Guidance:** the fixed guidance is restored as one compact clause; dispositions are in N046.
- **Label:** 512 is renamed to the qualified project ceiling (`FLUX_QUALIFIED_PROJECT_CEILING_TOKENS` / `FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS`).
- **Job-f plan:** now **146/512** tokens.
- **Mutation proofs:** six copied-source mutants (`reference_a`, `compact_a_b`, `reference_a_b`, `binding`, `preservation`, `gate_a`), all killed.
- **Checks:** full suite 5039 passed, 28 skipped, 1 warning (fresh basetemp `.tmp/flux-budget-a2-final-6`). Ruff, format and mypy are clean.
- **Not run:** independent QA2, the PM re-run of the suite, all GPU/served qualification and visual review.
- **Out of scope:** the Qwen-Image Images Edit pre-authorization token gap remains open (see §4 step 5).

### Stale evidence caused by this WP (decision-89 wide hash scopes)

The exact list is in the task file, Attempt 2, "Exact stale inventory". **23 reports plus the WP10 manifest:**

| Group | Reports |
|---|---|
| FLUX base/service | `runs/r2-wp12b2/flux-base-dev`, `runs/r2-wp12b2/flux-service-dev`, `runs/r2-wp12b2/flux-base-reference`, `runs/r2-wp12b2b/flux-service-reference` |
| SDXL service | `runs/r2-wp12b1/sdxl-service-4` |
| Qwen base/service | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024`, `.../qwen-base-2048`, `.../qwen-service-1536x1024` |
| HTTP (5) | `runs/r2-d76-g1/20260928-093818/flux-http-{reference,dev,native-mask,c06}` and `qwen-http-dev` |
| Served (5 capability + 5 qualification) | `runs/r2-d76-g1/20260928-093818/{sdxl-images-edit,flux-images-edit-dev,qwen-images-edit-dev,flux-images-edit-reference,qwen-2048-images-edit}` |
| WP10 | `runs/wp13-vlm-requalification/evidence-manifest.json` |

**Consequence:** once this WP is committed, `correction-serve` will refuse to start on the current profiles (fail-closed on stale evidence) until the GPU re-run and rebind in §4 step 3 are done. This is expected.

## 4. Remaining work, in order (for Codex)

### Common rules (copy into every Codex task)

- **Environment:**
  - Read `CLAUDE.md`/`AGENTS.md`, `tasks/LESSONS_LEARNED.md` and this file first.
  - Before every Python command (PowerShell): `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP`.
  - Use `.venv\Scripts\python.exe` only. No installs, no global caches; everything stays under the project root.
- **Secrets:** never open, list, search, hash or copy anything under `.secrets/`. Only project Python code loads credentials.
- **Network and cloud:**
  - No network except loopback.
  - No Gemini or cloud calls unless a step explicitly budgets them, and none is budgeted here.
  - `allow_cloud=false`.
- **GPU and processes:**
  - One heavy model at a time on the 8 GB GPU.
  - Wait at most 15 minutes per generation call.
  - Record `nvidia-smi` before and after each GPU step.
  - Never stop another project's processes or close user applications.
  - Stop every process you start.
  - Start the FLUX editor first: it has a 16 GiB free-RAM admission check.
- **Ladder:** Sol ×3, then Astra ×3, then `BLOCKED`, reported to the user (decision 88).
  - QA is always a **fresh, read-only** thread, never the implementing thread.
  - Codex never approves its own output, and never registers a reviewed authorization.
- **Commits and pushes:**
  - Commits only after an independent QA says READY and the full suite passes.
  - English message, **no `Co-Authored-By` or agent-attribution trailer** (CLAUDE.md §11).
  - Push only to `origin/main`. Never force-push. Never stage `.secrets/`, `runs/`, `models/`, `.tmp/` or `*.local.yaml`.
- **Evidence:**
  - Never edit existing `runs/` evidence.
  - Stage profiles only as `configs/evaluation/*.local.yaml`.
  - Tracked-profile rebinding uses whole-value replacements with digests recomputed from the report bytes.
- **Handoff:** every attempt appends to its task file:
  - a Configuration audit table with one row per changed operational value;
  - the exact stale inventory;
  - the four-part handoff: Current status / What was already done / What the next agent must do / What must not be repeated.

### Step 1: independent QA2 of the FLUX-budget WP (read-only, fresh Sol, high effort)

- **Prompt to reuse:** `.tmp/codex-prompts/flux-budget-qa1.md`. Add: "This is QA2 after Attempt 2. Verify each QA1 finding (`.tmp/codex-reviews/flux-budget-qa1.txt`) is fixed, with your own probes, and look for new defects introduced by Attempt 2."
- **Specifically check:**
  - the A ⇒ B invariant across plan shapes (compact, reference, placement, global, literal braces);
  - that route selection with mixed compact and reference routes never accepts an unchecked plan;
  - that trusted registration and import refuse before storing an authorization;
  - that the restored guidance and edit bindings do not reintroduce opaque ids;
  - that the 512 relabel is consistent everywhere;
  - that SDXL, Qwen, Gemini and D76 registry guards have no regressions;
  - that the stale inventory is exact.
- **Output:** `READY` or `NOT READY`, with P1/P2/P3 findings and file:line evidence. Save it to `.tmp/codex-reviews/flux-budget-qa2.txt`.
- **If NOT READY:** Sol attempt 3, following `.tmp/codex-prompts/flux-budget-a2.md` (same rules), then another fresh QA. After that, Astra.

### Step 2: verify, commit and push the FLUX-budget WP (after QA READY)

1. Run the full suite, ruff, format and mypy yourself, with a fresh basetemp (the commands are in the task file under "Attempt 2 verification").
2. Add decision 100's outcome to `tasks/STATUS.md` (a dated entry), update `tasks/PROJECT_CONTEXT.md` START HERE, and add a short `implementation-notes.md` entry.
3. Commit. Suggested message: "Compile compact FLUX correction prompts and check the token budget before authorization". The body should summarise decision 100, checks A and B, the 512 relabel, and "GPU evidence stale; re-run pending". No trailer.
4. Push to `origin/main`. Record the commit id in STATUS.

### Step 3: combined GPU re-run of the stale evidence, then rebind (G1'/G2')

- **Model:** the pattern of the last successful re-run.
  - GPU run: `.tmp/codex-prompts/d76-gpu-g1.md`, driver `.tmp/r2_d76_g1.py`.
  - Rebind: `.tmp/codex-prompts/d76-g1-record-g2.md`.
  - Sections "Post-D76 GPU G1" and "Post-D76 GPU G1 and G2" in `tasks/R2_D76_AUDIT_FIXES_TASK.md`.
- **Differences this time:**
  - There are **23 reports**, not 10. The FLUX base/service, SDXL service and Qwen base/service prerequisites must run **before** the HTTP and served reports that bind them. Follow the dependency order in `tasks/R2_WP12_B2F_TASK.md` "GPU G1".
  - FLUX qualification must now prove the advertised v5 prompt contract (ceiling, tokenizer and template identity, projection list).
  - **Add one prompt-budget probe:** a qualification or served call that sends a real compact correction instruction (for example the job-f plan compiled, 146 tokens), not only the old 19-token probe. It proves the correction-length path end to end on GPU.
- **Output:**
  - Fresh directories under `runs/r2-flux-budget-g1/<timestamp>/`.
  - A technical review of every report.
  - A visual review, with sample images per route compared against their `r2-d76-g1` counterparts. With a fixed seed, outputs should be identical where the prompt did not change. FLUX correction prompts changed, so FLUX correction outputs are expected to differ; describe how.
  - Both checkers must pass on a consolidated staged set of the four editor profiles: `.tmp/wp12b2/verify_bindings.py` and `.tmp/wp12b2c/check_composition.py`.
- **Then G2:** apply the same whole-value replacements to the tracked profiles and update `docs/editors.md` and `configs/README.md`. Also report the exact replacements `configs/evaluation/wp10-reauth.local.yaml` needs, but do not edit it inside G2.
- Run the full suite, then QA (fresh Sol, read-only), then commit and push.
- **Known quality limits to carry over, not "fix" here:**
  - The SDXL served mug stays white.
  - FLUX repaints the mug only partly.
  - The FLUX reference candidate stays mostly white.
  - Qualification proves protocol and concurrency, not edit quality.

### Step 4: finish WP10 re-qualification (decision 98)

This needs a reviewer who is **not** Codex. Under decision 98, the reviewer was the Claude PM agent. If Claude is unavailable, the user must either review personally (then `reviewer_id` names the user and the label is not "agent-reviewed") or wait. **This is a user decision; see §6.**

1. **Codex: a fresh job and packet.**
   - Reuse `.tmp/codex-prompts/wp10-reauth-packet-a3.md`, with a new suffix `-g` and a fresh store and output under `runs/wp10-reauth/`.
   - First apply the step-3 replacements to `configs/evaluation/wp10-reauth.local.yaml` and record its new SHA-256.
   - Report the **job deadline**: it is about 36 minutes after planning, and registration is refused after it.
   - The packet goes in `runs/wp10-reauth/tags-mug-20260928-reauth-g/packet/` and must include the compiled FLUX instruction and its token count against 512.
2. **The reviewer:** check the plan, masks and support in the packet, then fill in `decision.reviewed.json`:
   - the three confirmations `true`, `reviewer_id` and `reviewed_at`;
   - `support_evidence.accepted_candidates` must equal exactly the set of `one`/`roi` regions, so it stays `{}` for `all`-selector regions.
   - Then run: `.venv\Scripts\python.exe -m image_correction.cli correction-review-register --project-root . --config configs/evaluation/wp10-reauth.local.yaml --review-decision <packet>/decision.reviewed.json --confirm-reviewed-plan`. Check the CLI entry point with `--help` first.
3. **Codex: the plan-review POST and stages.**
   - Reuse `.tmp/codex-prompts/wp10-stages-requal-a2.md`.
   - **Before the POST, health-check every service:** the VLM, `sam3-serve` (port 8090), the FLUX editor listener (8101) and `correction-serve` (8070). The authorization is single-use, and a failure makes the job terminal.
   - Then obtain the authentic candidate, build the verifier input from this job's stored artifacts only, run `stages`, generate a **complete** manifest (stage calls plus concurrency smoke), rebind and run the checkers.
   - Then QA, then commit and push.

### Step 5: the Qwen-Image Images Edit pre-authorization token gap

Codex found this twice. The Qwen route can also consume an authorization and then fail on prompt length. Decision 100 covers only FLUX. **The user must decide** whether to fix it the same way (see §6).

### Step 6: later work, unchanged plan

1. **WP12-B3:** the driver with dummy TLS material in `.tmp/` (decision 96).
2. **WP8:** Codex writes the plan, a fresh Sol reviews it, then execution (decisions 46, 49, 69, 71-73, 77, 79, 90). Carry the known quality limits listed in step 3, plus compound planner items with no verified attribute binding.
3. **Astra audit 2.**
4. **The final Vietnamese report,** including the pending PM decisions from `.tmp/pm_pending_status_updates.md`.
5. **Worktree cleanup.**

## 5. Must not be repeated

- **Never POST `plan-review` before every dependency service is healthy.** Job `-e` died this way.
- **Never register or dispatch a FLUX plan without the token check.** Job `-f` died this way; the WP in §3 fixes it.
- **Never add the `all`-region candidate to `accepted_candidates`.** Registration refuses it.
- **Never reuse a consumed authorization or a terminal job.** Jobs `-e` and `-f` are historical evidence only.
- **Never treat the 19-token qualification probe, or CPU token counts, as proof of correction quality.**
- **Never kill a still-running GPU step because a Codex session reports "failed".** Check the process first (LESSONS entry).
- **Never edit existing `runs/` evidence**, and never hand-edit digests: recompute them from the bytes.
- **Never close user applications to free RAM for the FLUX admission check.** Start the FLUX editor first instead.
- **PowerShell quirks:**
  - `git commit -F -` with a here-string fails; write the message to a file and use `-F <file>`.
  - `python - @'...'@` goes interactive; write the script to a file instead.
  - Prefer file edits over `Set-Content -Encoding`.

## 6. Decisions waiting for the user

1. **Continue at all:** the PM stays paused until the user says "tiếp tục" (continue).
2. **512-versus-1024 GPU experiment:** schedule it right after this WP, or wait? PM recommendation: wait. The compact prompt is 146/512, so there is no current need. Run it only if a real plan approaches the ceiling, as its own WP measuring quality and 8 GB VRAM.
3. **WP10 reviewer if Claude is unavailable:** the user reviews personally, or the step waits for the Claude PM. Codex must not self-review.
4. **Qwen-Image pre-authorization token gap:** fix it the same way as decision 100 in a separate WP (PM recommendation), or accept it as a known limit.
5. **The PM decisions still pending user review** are listed in `.tmp/pm_pending_status_updates.md` and in `tasks/STATUS.md` entries marked "PM decision pending user review".

## 7. Key paths

- **FLUX-budget task file:** `tasks/R2_FLUX_PROMPT_BUDGET_TASK.md`.
- **Research notes:** `docs/note/N046-flux-correction-prompt-budget.md` and `docs/note/N045-wp13-gemini-planner-replay.md`.
- **Codex results:** `.tmp/codex-reviews/flux-budget-a1-result.txt`, `flux-budget-qa1.txt`, `flux-budget-a2-result.txt` and `flux-maxseq-research.txt`.
- **Codex prompts:** `.tmp/codex-prompts/` (the files named in §4).
- **WP10:** `tasks/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md`, `runs/wp10-reauth/` and `configs/evaluation/wp10-reauth.local.yaml`.
- **D76 and G1/G2:** `tasks/R2_D76_AUDIT_FIXES_TASK.md` and `runs/r2-d76-g1/20260928-093818/`.
- **Project state:** `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `tasks/LESSONS_LEARNED.md`.
