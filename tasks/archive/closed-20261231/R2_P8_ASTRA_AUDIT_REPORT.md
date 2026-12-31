> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# R2 P8 independent audit report

**Audited commit:** `ffb759bd0edcab74c6db910084d351a5d0845fc9`  
**Date:** 2026-10-07  
**Mode:** read-only, offline, CPU-only. No files edited; no installs, GPU work, provider calls, commits or pushes.

## Verdict

**NOT READY for an unqualified rules-compliant release claim.**

The audit found:

- **P2:** the reviewed-execution request schema still rejects timeouts above 3,600 seconds despite a configured API limit of 4,800 seconds.
- **P2:** WP8 operator-child cleanup is skipped on reader-start failure or interruption during polling.
- **P2:** the final report materially understates R2 Gemini usage by omitting the 25 recorded WP9 calls.
- **P3:** current-facing documentation contains stale status and provenance statements.
- **P3:** the ignore rule protects evaluation-local YAML files but not other `*.local.yaml` locations.

No new P0 or P1 finding was established. The known `add_artifact` publication race remains an **R2-to-R3 residual**, as instructed.

The evidence-integrity checks were positive: all 14 dev-profile bindings matched; both WP8 freezes, sealed inventories and delivery packets matched their recorded hashes. These results support the retained historical evidence, not an assertion that B3 qualified or either WP8 comparison completed.

The P8, R2 artifact and GiB-reclaimed placeholders are **known completion gaps, not findings**. The user’s current Astra assignment supersedes the older Fable assignment.

## Coverage

| Dimension | Work performed | Result |
|---|---|---|
| 1. Rules compliance | Compared rules files; inspected SAM loader, Qwen-first replay admission, dev cloud policy, registry authority and composite provenance. | Rules files identical. SAM uses Transformers `Sam3Model`/`Sam3Processor`. Dev cloud and Gemini fallback disabled. No new substitution or pixel-integrity bypass established. |
| 2. Configuration gate | Inventoried changes since `05aa1d8`; inspected required planner, ledger, plural, WP8, B3 and F4 audit tables, validators, profiles and named tests. Probed revised timeout behavior. | Audit tables exist for the required samples. **F1** prevents a clean timeout-contract verdict. This is not certification of every unchanged literal throughout the repository. |
| 3. Evidence bindings | Hashed all 14 non-null dev bindings, WP10 manifest, both WP8 manifests/freezes, sealed files, frozen source identities and private packets. Reused committed checker results after verifying unchanged inputs. | All performed hash comparisons passed. Historical WP8 freezes remain distinct from current-source qualification. |
| 4. Authorization and review | Inspected placement registry resolution, ledger replacement reconstruction, Qwen failure proof, negative scope and exact plural approvals. Checked dev placement policy. | No new wrong-authorization result established in the inspected paths. `placement_approval: review_required` remains in dev. Known semantic residuals remain. |
| 5. Lifecycle and ownership | Inspected WP8 ownership adapters and service sessions, B3 diagnostics, Windows resolver, recorded teardown evidence; injected two operator failures; checked processes and ports passively. | **F2**. Historical teardown evidence does not establish cleanup on every exception path. |
| 6. Secrets hygiene | Used tracked-file inventory, ignore checks and location-only credential-pattern scanning; inspected allowlisted diagnostics and generated-dummy credential paths. Checked packet inventories. | No credential-pattern hit after word-boundary qualification. No forbidden packet path found. **F5** concerns incomplete local-profile ignore coverage. No `.secrets/` content accessed. |
| 7. Storage and containment | Inspected resolved-path containment, child cache/temp environments and artifact publication; checked tracked artifact paths. | No tracked weights, run evidence, caches or private image files found by the inventory. Publication race retained as R3 residual. No universal race-free containment claim. |
| 8. Tests and CI | Read committed CI conclusions and workflow; checked provenance differences; inspected property-test presence and targeted regression coverage. | Green Windows and Ubuntu results are backed by the PM record. Full suite not rerun. F1/F2 expose gaps in the inspected tests. |
| 9. Documentation and claims | Checked final-report inventory against README/docs, task records, source and hashes; inspected snapshot and note index. | **F3/F4**. Most prominent live-result wording correctly distinguishes incomplete results and unavailable targets. |
| 10. Delivery honesty | Reconciled counts, manifests, receipts, Git ranges and known placeholders. | Historical packets are hash-backed. External publication visibility was not checked. **F3/F4** require corrections before final delivery. |

## Research evidence

No new external research was performed because network access was prohibited. Existing repository research and primary local source were reused.

| Source/version | Form | Finding supported | Evidence class |
|---|---|---|---|
| Repository source at `ffb759b` | Raw source | Configuration, authorization, lifecycle and containment paths | Source inspection |
| Repository `config-audit` and `handoff-report` skills | Raw instructions | Audit checklist and handoff structure | Process requirement |
| Canonical project `.venv`, importing this worktree’s source | In-memory probes | Timeout rejection and skipped cleanup | CPU / labelled doubles |
| `R2_CIFIX2_REQUAL_TASK.md`, `STATUS.md` | Committed records | Requalification and CI conclusions | Recorded execution evidence |
| WP8 manifests, freezes and packet indexes | Hash-only verification | Retained bytes and frozen Git provenance | Artifact integrity |
| N029 and decision 91 | Committed research/run record | WP9 usage and R2 budget accounting | Recorded cloud evidence |

The assigned auditor is Astra under the current user instruction. A host-side reasoning-effort setting was not independently observable and is not asserted here.

## Findings

### F1 — P2: the request schema retains a 3,600-second ceiling

**Locations:** `src/image_correction/correction_api.py:142`, `:388–389`; `tests/unit/test_correction_api.py:849`.

**Status:** reproduced at the request-model boundary; endpoint consequence reasoned from the complete parsing path.

**Reproduction performed:**

1. Use canonical project Python with this worktree on `PYTHONPATH`.
2. Construct `CorrectionApiLimits(max_deadline_seconds=4800.0)`.
3. Validate an otherwise valid `ReviewedCorrectionExecutionEnvelope` first with `timeout_seconds=3600.0`, then `4800.0`.
4. Inspect the generated timeout schema.

Observed output:

```text
api_limit 4800.0
wire_timeout_schema maximum: 3600
3600_accepted True
4800_errors [(('timeout_seconds',), 'less_than_equal')]
```

**Expected:** within the shared 86,400-second protocol ceiling, the configured API limit determines admission. A 4,800-second envelope must not fail an obsolete fixed 3,600-second schema bound when the API permits 4,800.

**Path:** `create_correction_app` → execute handler → `_parse_envelope` → `ReviewedCorrectionExecutionEnvelope.model_validate` → fixed `le=3_600`. Rejection occurs before the comparison with `active_limits.max_deadline_seconds`.

**Impact:** a supported non-default API limit cannot be used through this reviewed-execution endpoint. The existing ceiling test constructs `CorrectionApiLimits`; it does not send or parse a corresponding request.

**Scope limitation:** this does **not** establish that durable correction jobs configured for 4,800 seconds are rejected. `correction_jobs_api.py:953` correctly maps the configured job timeout into its multipart limits. The defect concerns the separate reviewed-execution envelope.

**Minimal fix:** use the shared protocol ceiling in the envelope, retain the configured execution-policy check, and add request-boundary tests covering 4,800, the configured limit, above-limit rejection and the 86,400 ceiling.

**Bug class / sibling sweep:** configuration accepted by one layer but contradicted by an earlier wire validator. Inspected the config ceiling, API limits, runtime factory, envelope, parsing/execution checks and existing ceiling tests.

### F2 — P2: WP8 operator cleanup is skipped after certain failures

**Locations:** `src/image_correction/wp8_live_process.py:594–602`; caller `src/image_correction/wp8_live.py:884`.

**Status:** reproduced with labelled in-memory doubles. No real service or child process was launched.

**Reproduction performed:**

- Run the real `ProjectOperatorRunner.run` method with a spy child returned by a patched `spawn_owned_python`.
- Replace only preparation dependencies with in-memory doubles.
- Case A: make stdout-reader `start()` raise `RuntimeError("cannot start new thread")`.
- Case B: let the reader start, keep the child running, and raise `KeyboardInterrupt` from the injected polling sleeper.
- Count child `stop()` calls.

Observed:

```text
injected_reader_failure cannot start new thread child_stop_calls 0
injected_keyboard_interrupt child_stop_calls 0
```

**Expected:** once spawning succeeds, every exit path attempts bounded owned-tree cleanup. Unverified cleanup must preserve ownership and report its failure.

**Path:** WP8 `_operator` → `ProjectOperatorRunner.run` → successful spawn → reader startup/poll loop → exception escapes → the later `child.stop()` statement is never reached. There is no encompassing `finally`.

**Impact:** cleanup is omitted on a real thread-start failure or cancellation/interruption. The Windows owner’s explicit `close()` is not called on this path; the runner also fails to use its retained-owner mechanism. A surrounding service session owns its service children, not this separately spawned operator child.

**Minimal fix:** establish a `try/finally` immediately after successful spawn. Stop the child on every exit, join the reader only if started, and preserve the existing unverified-owner behavior. Preserve the original failure unless cleanup requires a stronger failure report.

**Bug class / sibling sweep:** resource acquisition followed by fallible work without unconditional cleanup. Inspected operator no-pipe, success, timeout and failed-stop paths; `OwnedProjectChild.stop`; launch-failure cleanup; `owned_services`; diagnostic reader cleanup. Existing operator tests cover the ordinary paths but not these two exceptions.

### F3 — P2: final-report Gemini accounting omits WP9

**Location:** `tasks/R2_FINAL_REPORT_DRAFT.md:214`.

**Status:** reproduced by comparing committed records; no provider ledger or credential file opened.

The row says:

> “3 live calls recorded, all D2”

But:

- `tasks/STATUS.md:1402` records the WP9 fixed-schema run and ledger **25 of 25**.
- N029’s live-run addendum records **1 canary + 10 prompt-only + 4 diagnostic/probe + 10 fixed-schema calls**.
- `tasks/STATUS.md:998–1000`, decision 91, explicitly includes those 25 already-used calls in the conservative 50-call R2 total.
- `tasks/STATUS.md:3380` records the additional **three D2 calls**.

**Observed:** the report presents the D2 subtotal as the R2 total.

**Expected:** distinguish **25 WP9 + 3 D2 = 28 recorded calls/slots**, subject to reconciliation with the authoritative ledger before stating an exact current budget balance. Failed requests and successful replies should remain distinguishable.

**Impact:** the release report understates recorded consumption by 25 and could imply incorrect remaining authorization. This audit establishes an accounting error, **not an actual overspend**.

**Minimal fix:** correct the row and its source references. Do not infer additional spending authority from this report or reset any ledger.

**Bug class / sibling sweep:** subtotal presented as cumulative budget usage. Checked WP9, D2, WP13 replay, WP8’s no-Gemini statement and decision 91. The zero-new-call statements for WP13 replay and WP8 are consistent with the records.

### F4 — P3: stale current-facing status and provenance

**Locations:**

- `docs/deployment.md:21–35`
- `tasks/PROJECT_CONTEXT.md:3–9`
- `docs/note/README.md:9`, `:15`
- `tasks/R2_FINAL_REPORT_DRAFT.md:15`, `:19–21`

**Status:** reproduced by source, record and Git comparisons.

Concrete discrepancies:

- Deployment guidance says dev Images Edit bindings are all-zero placeholders and WP12-B has not run. The audited dev profile has real bindings; all 14 checked pairs matched.
- The authoritative snapshot still tells the next agent that final F4 Opus review and integration are pending, although acceptance and merge are recorded.
- The note index still describes plural/ledger review and live gates as pending without incorporating subsequent acceptance records.
- The draft’s current CI summary says no R2 Ubuntu run has been green. `STATUS.md:4338–4340` records green attempt 2.
- `git rev-list --count 05aa1d8..06830a2` returns **162**, while the draft associates that range with 161. The other two checked ranges return the recorded **47** and **13**.
- The draft’s recommended audit head is `4dda173`; this audit is at `ffb759b`.

**Expected:** current guidance names the current evidence state; historical statements are explicitly historical.

**Impact:** misleading handoff and deployment guidance can cause redundant work or incorrect release summaries. These discrepancies mostly understate completed work.

**Minimal fix:** update the current summaries and distinguish the audit commit from the CI commits. Reconcile the first push count or label precisely what the earlier 161 counted.

**Bug class / sibling sweep:** historical status retained as current authority. Swept the report, README’s current R2 paragraphs, deployment guide, editor evidence table, GPU guide, test plan, snapshot and note index.

The exempt P8, artifact and reclaimed-space placeholders are not included in this finding.

### F5 — P3: `*.local.yaml` ignore protection is location-specific

**Location:** `.gitignore:17`.

**Status:** reproduced without creating files.

Command:

```powershell
git check-ignore --no-index `
  .secrets/a `
  configs/evaluation/a.local.yaml `
  configs/a.local.yaml `
  configs/services/a.local.yaml
```

Only the first two paths matched.

**Expected:** the brief’s `*.local.yaml` hygiene requirement covers local profiles wherever supported configuration files can be placed.

**Impact:** a local profile saved outside `configs/evaluation/` can appear as an untracked file and be staged accidentally. No such file was found tracked; no credential exposure was established.

**Minimal fix:** add a repository-wide `*.local.yaml` ignore rule, preserving any explicitly reviewed exceptions.

**Bug class / sibling sweep:** directory-specific protection for a filename-wide policy. Checked tracked local profiles, protected artifact directories and packet inventories.

## Configuration-audit assessment

This audit changed no setting. The required implementation samples have configuration tables and named tests.

| Sample | Configuration / contract checked | Evidence inspected | Assessment |
|---|---|---|---|
| Planner binding | Payload/wire versions, dependency indexes, exact grounding, existing atomicity limits | `R2_PLANNER_BINDING_TASK.md:140`; live-fix audit at `:198`; planner/schema tests | Rows and literal classes present. No new defect established. |
| Ledger simulation | Existing atomicity settings; exact prompt identity, Qwen failure proof, negative scope, lineage reconstruction | Authoritative attempt-6 table; `construct_reviewed_ledger`; registry reconstruction; Hypothesis tests | Rows present. Semantic limitations remain explicit. |
| Plural preview | Dilation, envelope fraction, candidate cap, preview size, external SAM provenance | `R2_PLURAL_SUPPORT_PREVIEW_HANDOFF.md:144`; `SupportPreviewSettings`; preview/approval code and tests | Explicit required settings and override/failure tests present. |
| WP8 harness | Resource/deadline/budget settings, phases, frozen identities, report and delivery limits | `R2_P7_WP8_HARNESS_TASK.md:479`, `:654`; live adapters and tests | Extensive audit present; lifecycle claim limited by **F2**. |
| B3 launcher | Ports/profiles, deadlines, generated credentials, lease policy and per-service waits | Launcher audit tables; best-effort audit; strict settings and diagnostics | Rows present. Known single-GPU qualification and stale-example residuals remain. |
| F4 | Placement policy/geometry/count limits, exact proposal/claim, editor seed, deadlines and storage bounds | `R2_F4_REVIEWED_PLACEMENT_TASK.md:65`; registry and stored-proposal validation; property tests | Rows present. Dev approval policy remains conservative. |
| Revised decision 139(c) | Shared 86,400 ceiling; API default 3,600; H200 job budget 4,800 | Config, runtime mapping, API model and ceiling tests | **Fails end-to-end consistency: F1.** The retained wire ceiling is a defect. |

The changed-file inventory covered 81 paths under `src`, `scripts` and `frontend/src`, including documentation/example paths within that inventory. Filename references alone were not treated as proof of a complete configuration audit.

## Evidence verification

### Current dev bindings

All **14** non-null `*_evidence_path` / `*_evidence_sha256` pairs matched the canonical project’s retained files.

| Evidence group | Reports verified |
|---|---|
| `20261003-191432` | SDXL base and service; FLUX base and service |
| `20261005-071500` | Qwen 1536 base and service; Qwen 2048 base |
| `20261006-122105` | SDXL served; FLUX HTTP and served; Qwen HTTP, refs-2 served, refs-0 base served and 2048 served |

The committed CI-fix-2 requalification record reports both checkers at **exit 0, failures 0**. The inspected Git differences from the rebinding through the audited head contain no subsequent changes to `src`, `scripts`, `configs`, `contracts` or `prompts`.

The checkers were not rerun: the brief permits reuse of the PM record, and composition checking additionally hashes model artifacts. No rebinding occurred.

No tracked YAML profile matched the searched WP8-only Qwen evidence-root name or abandoned WP8 run roots. Ignored profile contents were not inspected; referenced profile bytes were hashed only.

### Historical manifests and packets

| Item | Verification |
|---|---|
| WP10 manifest | SHA-256 `c30f9e9fa7d8a76cbac982949f7ca68da9756281ed06844467637d9d0da3f6b0` |
| `wp8-final-e` manifest | SHA-256 `0db450d054112e06259ae61ae2594e20a86b0b40e8598d10c5e5f567da8e1b39` |
| `wp8-final-q` manifest | SHA-256 `70d6e937554e6ec59de2a989edcea4829803557934386e50c9741dbe19dedacf` |
| `wp8-final-e` sealed inventory | **634/634** entries matched size and SHA-256 |
| `wp8-final-q` sealed inventory | **248/248** entries matched size and SHA-256 |
| `wp8-final-e` frozen implementation | **184/184** entries matched exact Git blob bytes at `4f1d763e0275cf4ec1c5f1a1cbb80b056dfd4841` |
| `wp8-final-q` frozen implementation | **184/184** entries matched exact Git blob bytes at `a4fbe8d6431161c84d59428f935541728b0d1bb2` |
| Frozen input identities | Settings, suite, rubric, supplement and recorded base-route source-profile byte hashes matched for both runs |
| Private packets | **62/62** indexed assets/HTML entries matched for E; **33/33** for Q |
| Delivery bindings | Both receipts matched their report and packet digests |
| Forbidden packet paths | None found for `.secrets`, models, caches, venv, private-key or weight-file paths |

Receipt hashes:

```text
wp8-final-e:
fd53ddce4c52269e72aec32f181e6290de871947730c54a9bf7dd57d6b075d8e

wp8-final-q:
5b1909d23b8ee7edb97d87069c66b456c7583ac7947b05505493eba7bbfb5d97
```

These checks verify bytes and provenance. They do not independently rescore images, validate every semantic annotation, or verify the external artifact’s current access controls.

## Delivery-claims table

“Backed” means supported by named committed records or the hash checks above. It does not mean rerun by this auditor.

### Final report

| Claim or claim group | Classification | Basis / qualification |
|---|---|---|
| First, second and third push counts | **Not backed** for the first range’s 161; **backed** for 47 and 13 | Git returns 162/47/13. F4. |
| Last code/test change and unchanged qualification inputs | **Backed** | Git differences; `4509d00` is test-only; no subsequent runtime/profile change before audited HEAD. |
| Windows green | **Backed** | User instruction and `STATUS.md:4309`, `:4340`; run `37551919831`, commit `d3d361d`. |
| Ubuntu green | **Backed** | `STATUS.md:4338–4340`: run `37556172005`, attempt 2, commit `4dda173`; main 12,754 passed/181 skipped; serial lifecycle 633 passed/13 skipped; coverage 88.36%. |
| CI ran at exactly `ffb759b` | **Not backed** | The cited runs cover earlier commits. `4dda173..ffb759b` is documentation-only. |
| Draft’s “no green Ubuntu yet” statement | **Not backed** | Superseded by the committed attempt-2 result. F4. |
| Freeze-suite counts and earlier CI failures | **Backed** | Committed `STATUS.md`/CI-fix records; not rerun or independently fetched. |
| WP0–WP7 implementation/merge history | **Backed** as historical implementation records | Task records and Git history. Missing WP1/WP6 commit fields can be completed from `6807700` and `dad0c0c`; no new qualification inferred. |
| WP8 implementation and live execution | **Backed** | Harness task, E/Q run records and verified freezes. Completeness remains false. |
| WP9 cloud diagnostic | **Backed** | N029, WP9 task and `STATUS.md:1399–1415`. Its usage is omitted from the final accounting row. |
| WP10 live outcome `not_completed` | **Backed** | Phase-B record, `STATUS.md`, verified WP10 manifest. |
| WP11 deterministic composite implementation | **Backed** | Commit `724c2c6` and composite provenance/checking code. No claim that the editor itself preserved outside pixels. |
| WP12 implementation and historical requalification | **Backed** | WP12/final-requalification records; current dev binding hashes matched. Real multi-host acceptance remains unavailable. |
| WP13 tooling and Qwen comparison | **Backed** | WP13 records; no candidate qualified. Gemini comparison was replay, not a new live arm. |
| D1/D4, D3, D6, D7a/D7b implementation claims | **Backed** within their recorded CPU/source or browser-test scope | Committed task/Git records; no new live qualification asserted. |
| D2 three calls, unbound report and zero advertised references | **Backed** | D2/STATUS records and dev configuration. Three is the D2 subtotal. |
| D5 Linux GPU/live qualification | **Not run** | Correctly unavailable; CPU CI must not be relabelled GPU qualification. |
| Planner binding, C2/C2R/N1, F4, ledger simulation and plural/codec implementations | **Backed** within recorded scope | Task audits and inspected source. Known semantic/quality limitations remain. |
| B3 launcher/ACL/setup/best-effort implementation | **Backed** within CPU/source scope | Task records and source. Universal cleanup claim limited by the separate WP8 F2 finding. |
| B3 single-GPU live qualification | **Not backed** | Recorded failed runs completed no job. The report correctly says not qualified. |
| B3 run times, refusal reasons and historical teardown | **Backed** by committed execution records | Phase-B task; no live reproduction or new VRAM measurement. |
| Eight post-codec, eight post-harness and seven CI-fix-2 reports | **Backed** | Requalification task tables; current seven plus retained bases verified. |
| E: 130 rows, 25 debits, 42 images | **Backed** | Phase-E/STATUS records and verified manifest inventory. |
| E: scoring complete; accounting/lifecycle incomplete | **Backed** | Final-report/STATUS records; historical hashes matched. |
| E visual scores and PM adjudications | **Backed** as agent-review records | Primary 42 images, PM sample 15; no independent visual rescoring here. |
| Q: 39 rows, 13 debits, 22 images | **Backed** | Qwen rerun/STATUS records and verified manifest inventory. |
| Q: SDXL 0/11, Qwen 3/11 visually acceptable | **Backed** as primary-scorer results | `STATUS.md:3847`; these are emitted-image scores, not accepted correction-job counts. |
| Q: lifecycle/scoring complete, accounting incomplete | **Backed** | Recorded report outcome and deadline/accounting residual. |
| Grounding gate failed; dev approval not enabled | **Backed** | Run records and `configs/dev.yaml:1372`. |
| Two private comparison deliveries | **Backed** locally | Receipt/report/packet hash chains matched. External publication/access verification **not run**. |
| “R2 Gemini calls: 3” | **Not backed** | F3: 25 WP9 plus 3 D2 recorded. |
| User-decision inventory | **Backed** as a ledger of recorded decisions and labelled interpretations | Entries marked index/partial/not-read are not upgraded into independently verified authority. Current user assignment supersedes the historical Fable direction. |
| R3 branch work is delivered on R2 | **Not backed** | The draft correctly separates branch work from R2; no R3 fix is credited to this HEAD. |
| P8 result, R2 report publication, GiB reclaimed | **Not run / pending at drafting** | Explicitly exempt known gaps. This report supplies P8 only. |

### README/docs release inventory

| Inventory rows | Classification | Assessment |
|---|---|---|
| 1 — plural live preview | **Backed** | Recorded 26-row preview; editor quality remains separate. |
| 2 — ledger replacement and requalification | **Backed** | Source/records and current binding hashes. |
| 3 — B3 outcome | **Backed** | Failed/not-qualified wording agrees with records. |
| 4, 6, 8 — WP8 E/Q results | **Backed** | Partial Qwen, false completeness and separate scoring are disclosed. |
| 5 — WP10 result | **Backed** | Manifest and task outcome. |
| 7 — F4 CPU acceptance, live unavailable | **Backed / not run** | Merge/review record; no live F4 acceptance asserted. |
| 9–11 — current versus historical editor bindings | **Backed** | Dev hashes and current editor table agree. |
| 12–13, 16–17 — executed WP8 phases and remaining exclusions | **Backed / not run** | E/Q records; `import-baseline`, dilation and unavailable target execution stay separate. |
| 14 — new-run example | **Backed** | Example uses `<new-run-id>`. |
| 15 — comparison delivery versus R2 report delivery | **Backed / pending** | Two receipt chains verified; R2 artifact remains the known gap. |
| 18 — old documentation release label | **Not backed as a current synchronized release label** | Historical/PM-owned label; non-blocking documentation issue. |
| Deployment guide’s all-zero/current-not-run statements | **Not backed** | Missed by the inventory; F4. |
| Linux GPU, H200, real multi-GPU/multi-host and container execution | **Not run** | No such acceptance inferred from Windows runs or CPU doubles. |
| Performance figures | **Backed only as recorded individual-run measurements** | No generalized throughput/SLA or cross-platform performance conclusion established. |

## Residual list

These remain separate from the new findings.

1. **R3-STORE-1 — `add_artifact` check-then-replace race.**  
   At `correction_jobs.py:1230–1263`, concurrent writers can both observe absence and replace the same destination; the first writer’s identity check then fails. The code and committed Ubuntu failure support the residual. It fails closed but breaks concurrent publication availability. The user reports its fix on `r3-store-publish-race-20261007`; that fix is not credited to this audit target.

2. **R3-T — support deadline leaks into the correction pipeline.**  
   Both Images Edit and Gemini routes pass the support deadline into later pipeline work. The recorded Qwen timeouts and missing report allowlist reason remain R2 facts; the R3 branch does not repair this HEAD.

3. **B3 on one 8 GB GPU remains unqualified.**  
   Preserve the stale-example/dry-run gap, opaque boundary/probe reasons, unresolved editor refusal and missing lease wait/hold measurements. No further R2 live call is authorized by this audit.

4. **WP8 remains incomplete.**  
   E has accounting and lifecycle gaps; Q has accounting gaps. Preserve the timeout candidates, missing-baseline history, empty dilation selection and raw/final distinctions.

5. **Semantic and placement limitations remain.**  
   Hypernym/synonym negation, obfuscation/recognition limits, visual-count truth, C13 structure-name restrictions, C07 interaction-envelope limitations and permanent placement-graph retention are not closed by schema validity or registry integrity.

6. **Unavailable execution targets remain unavailable.**  
   Linux GPU, H200, real multi-GPU, real multi-host and container execution were not established. Do not repeat the refused Qwen N=3/1536 run on 8 GB.

7. **Cleanup leftovers remain PM-owned.**  
   Existing locked scratch directories and active R3 worktrees were untouched. No reclaimed-space total for those trees is claimed.

## Commands and checks

Executed read-only command families included:

```text
git status --short
git status --porcelain=v1 --untracked-files=all
git rev-parse HEAD
git symbolic-ref -q --short HEAD
git diff --name-only / --numstat / --stat
git diff --check
git log
git rev-list --count
git ls-files
git check-ignore --no-index
git grep -I -n -E        # captured; output restricted to file:line
git cat-file --batch     # frozen source blobs
Get-Content / rg         # explicit source, documentation and task paths
Get-FileHash -Algorithm SHA256
Get-Process
netstat -ano -p tcp
```

Python probes used:

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = '<audit-worktree>\src'
$env:TEMP = '<audit-worktree>\.tmp'
$env:TMP = $env:TEMP
$env:PIP_CACHE_DIR = '<audit-worktree>\.cache\pip'
$env:CUDA_VISIBLE_DEVICES = '-1'

# In-memory scripts through stdin:
& 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' -B -
```

The interpreter and pip resolved inside the canonical `.venv`; user-site loading was false; `image_correction` resolved inside this audit worktree.

Operational details:

- An initial inline Python invocation failed from PowerShell quoting before executing the probe. The stdin form succeeded.
- Some exploratory filename searches returned missing-path/glob errors; those were not counted as inspected files.
- `Get-NetTCPConnection` was denied. Passive `netstat` succeeded and found **zero listeners** on sampled ports 8070, 8090, 8100–8105, 8110 and 8120.
- An early process census showed two Python processes belonging to other work; neither was touched. The final filtered census showed none.
- No real lifecycle fault-injection process was started.

**Not run:**

- Full or focused pytest suites, lint, mypy, mutation suites: existing CI retained; reproductions were in-memory CPU probes.
- Network CI/API retrieval: prohibited. CI conclusions come from the user and committed PM record.
- GPU discovery, inference, VRAM measurement, model loading, provider calls and installs: prohibited.
- Visual rescoring and external artifact/access-control inspection.
- Private credential content inspection.
- Repairs, evidence rebinding, commits, pushes or scratch-worktree deletion.

## Handoff

**Current status:** `REVIEWING` — independent audit complete; release verdict **NOT READY** pending PM triage of F1–F3.

**What was already done:** all ten dimensions addressed; required configuration samples inspected; F1/F2 reproduced without filesystem mutation or live services; accounting discrepancy demonstrated; dev and historical evidence hashes checked; final checkout remains clean and detached at `ffb759b`.

**What the next agent must do:** save this report, triage the findings, correct report/status wording, and assign any accepted runtime repairs with their own configuration impact, targeted regressions and evidence-scope assessment. Preserve the distinction between R2 closure and R3 fixes.

**What must not be repeated:** completed qualification, spent Gemini calls, full-suite replay, historical evidence rebinding, rejected Qwen admission, or prior review rounds. Do not delete this user-provided audit worktree from a read-only session.

**Changes and cleanup:** no repository files changed, no audit scratch tree created, no service started, no deletion performed; **0 bytes reclaimed by this audit**. This is separate from the final report’s pending project-wide GiB figure.


Codex session ID: 01a11635-a269-7b03-867d-0aa93653961b
Resume in Codex: codex resume 01a11635-a269-7b03-867d-0aa93653961b
