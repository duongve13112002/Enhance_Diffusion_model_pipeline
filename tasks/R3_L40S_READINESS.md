# R3 L40S readiness | 1041

**Not ready to rent.** Zero rental jobs, zero new image or provider calls. The PM owns integration. R-090, R-218, R-235, R-249, R-250, R-258, R-261, R-267. [Order](IMPLEMENTATION_PLAN.md) and [current status](STATUS.md).

## Step 0

- Keep the primary 27B VLM and FLUX.2 GGUF roster, existing evidence and edit permissions. No deployment budget changes or automatic authority. One L40S, 480 minutes all-in including provisioning, staging, downloads, work and teardown (505/508). No live step until all offline requirements are resolved and the user rents and gives the go (1017/1018).
- Distinguish missing setup, invalid orchestration and missing empirical evidence. A successful profile load says nothing about on-card capacity or intent met. Use synthetic CPU tests for failure paths. Do not reopen the laptop study or infer consent from an edit template.
- Finish when each registered flow has its own validated inputs, runnable prerequisite path, time and resource accounting, deliverable and evidence checks. State residuals and prerequisites explicitly before the audit. Evidence from the rented machine stays separate.

## Baseline at b4f27105

| Item | Evidence and disposition |
|---|---|
| Registration | 30 cases in each of `configs/evaluation/r3-vast-{generation,edit,generate-edit}-plan.json` and 30 follow-ups for that combined cohort. All 30 source-generation IDs are unique, single-image FLUX.2 jobs with cloud disabled. The three editor templates match on ID, prompt, source path and digest. Every digest remains zero. No approved 30-source manifest locally. The edit template cannot stand in for source approval (485). Verify user approval, paths, bytes and bound plans before the editor starts. |
| Profiles | Offline CLI `image_correction.vast_host vram-plan` and `profile`, supplied profile figure 46068 MiB, returned success. Both generated runtime and embedding profiles passed `load_runtime_settings`. The local Qwen3.8-27B role-sharing warning is expected. `vast_flow_profile --project-root . vlm-member --member l40s --check` matched the example. |
| Memory | VLM estimate 15,726,052,960 B, declared cap 45,000,000,000 B. Including idle reserves the DINO roster reaches 49,294,967,296 B against 48,305,799,168 B. Ordinary render and direct prelaunch now both enforce refusal (924). Only the approved isolated measurement under lease (926) can inform a new budget. |
| Graph | FLOW-1041 passed delta review. Seven scoped renders check their own placement, inputs and producer chain. The FLUX service proof stays protected under every cut. Shared knowledge and DINO files are validated at a sibling path before replacement. A hard process kill can leave a stage file outside the published path. |
| Timing | The initial 430-minute estimate grew by six scoped render minutes and 20 Qwen HTTP minutes. The resulting plan leaves four minutes after the 20-minute finish reserve. CLOCK-1041 charges preparation against the original rental start. See the [operator procedure](../docs/note/N079-vast-gpu-host.md#transfer-and-credentials). |
| Transfer | The knowledge directory alone was 904,087,415 bytes before packing. Smoke inputs remain limited to 268,435,456 bytes per file. The separate registered pair now has a [pinned transfer procedure](../docs/note/N079-vast-gpu-host.md#transfer-and-credentials). No upload. |
| Qualification | Check base, service and Images Edit report producers and their same-rental consumers. Count qualification is currently a separate 60-image diagnostic. It does not confer authority. Explicit attestation requires eligible verified evidence. A missing or failed result cannot pass. |
| Actual flow composition | The PM merged each flow over the real generated L40S base and called `load_runtime_settings` in memory, before report binding. All three required flows, follow-ups and both optional editor profiles refused. Only count verification loaded. Generation has no listed language authority and second reader. Edit requests automatic references with a ledger-only judgement that cannot accept a listed authority under 706. A fixture with a stand-in authority does not qualify this deployment. |
| Language qualification | `scripts/lmf691_negation.py plan --profile configs/evaluation/lmf691-negation-l40s.example.yaml` identifies the frozen 74 rows (156 wanted, 69 excluded), maximum 222 local calls. A 27B pass requires at least 90% entity accuracy, zero admitted exclusions and matching weight and projector hashes. It would not on its own approve edit references. The earlier 712 edit result missed its bar. No reader grant crosses model, cohort or ledger boundaries. |
| Coverage | Hosted receipt verification passed synthetic checks. An approved real producer and matching index are pending. Check OCR, likeness and reference routes independently. Decision 1040 does not give the local planner a Claude route. Labels passed [browser QA](archive/closed-20261231/R3_LABELS_1008D.md). |
| Second VLM | Decision 835 requests a separate labelled Qwen4-35B-A3B UD-IQ3_XXS arm. [Publisher metadata](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-IQ3_XXS) lists two parts. Recheck revision, digests, projector, supported launcher and schedule at acquisition. No weights acquired here. |

## Schedule sensitivity

The full L40S host list estimates 456 minutes with the configured parallel fetches. It leaves four minutes before the 20-minute finish reserve. The estimates below include downstream omissions under the existing cut order. All timings are unmeasured. No cuts are scheduled.

| Cut prefix | Remaining work (min) | Available before reserve (min) |
|---|---:|---:|
| None | 456 | 4 |
| First one, omitting the dependent FLUX comparison | 442 | 18 |
| First two, omitting the dependent FLUX comparison | 429 | 31 |
| First three, omitting the dependent FLUX comparison | 416 | 44 |
| First five, through FLUX reference comparison | 403 | 57 |
| First six, including embedding smoke | 397 | 63 |
| First nine, through SDXL comparison arm | 368 | 92 |
| First ten, including all seven Qwen steps | 276 | 184 |
| All eleven | 265 | 195 |

The 691 profile stops admitting rows after 3,600 seconds. Its last admitted row can run past that point. The absolute host deadline must cover that row and cleanup. Two such windows could need 120 minutes before downloads, acquisition checks, 926 or store receipts. Do not promise all arms will fit. Protect the three R-261 flows and finish reserve. No cut has been taken.

### Isolated DINO measurement (924, 926)

The three scheduled DINO consumers are generation, generate-edit and follow-ups. Replaying all three in a separate diagnostic would add an estimated 90 minutes. The two other DINO sets were cut by 505. No replay or new case has been scheduled.

- Keep all ordinary admission checks intact. Bind the one diagnostic to the original session, actual card, explicit selected inputs and verified model and service proofs. Reject a changed roster or a non-memory failure. Check the real host lease and keep the normal physical and watchdog limits.
- Record actual DINO activity, time coverage for samples, per-member memory evidence where available, the device peak, release of owned processes and return to idle. An absent sample or a missing release receipt cannot size a new budget. The observed device peak alone cannot justify individual component limits.
- Keep diagnostic outputs separate from the quality gate. Verify the available time within the original rental limit before admission. Never reduce declared reserves to make the test start.

**Design approved under 1042, no approval to execute.** Limit the one 926 measurement to the already registered generation jobs `gen-idn-01`, `gen-idn-02`, `gen-idn-03` in that order. Stop on the first complete DINO measurement with verified release or after 30 minutes including cleanup, whichever comes first. The cap is the existing generation step estimate, subject to the earlier rental cutoff. No retry even on failure. Each case needs the ordinary trusted reference path. The identity prompts may yield no usable reference. In that case report inconclusive. A follow-up edit alone gives no proof of DINO work.

Keep ordinary admission unchanged. The sole exception would be the verified time-shared idle-reserve overflow. Bind a one-use record to the approved subset, original host and controller, epoch, boot, GPU and verified profile. Missing identity, lost state or another admission failure stops launch. Retain the host lease and physical limits. Require measured DINO status and matching service digest for an actual reference, timed device samples, allocator high-water evidence and confirmed return to idle. Exclude these outputs from ordinary quality reports. Review evidence before changing any memory limit. No estimate proves the reference count or geometry of other workloads.

The uncut estimate leaves four minutes. Adding the diagnostic at its cap would require 456 + 30 + 20 = 506 minutes, 26 over the approved limit before other unpriced work. The first two optional cuts would remove two 13-minute FLUX reference arms and their one-minute comparison. That would leave just one minute beyond the diagnostic and reserve, without accounting for model qualification. Preserve primary work and teardown. Skip the diagnostic if its maximum cannot fit. Approval does not authorize cuts, schedule changes, rental or spending.

## Remaining offline dependencies

1. **Profile sources and lifecycle.** The managed local 27B candidate can be composed from the generated host base with the existing local measurement overlay. The record of a real 691 run must be verified before adding the planner identity. C11 correction cannot accept a planner-only ledger for automatic reference retrieval. Do not import the laptop grant, change merged behavior, disable references, or reuse the decision-712 failed evidence.
2. **Evidence staging.** The Images Edit adapter binds the selected managed listener’s base and concurrent service reports from the same rental. The Qwen-Image reference route also needs a current HTTP qualification with two ordered references. Its producer now follows service qualification. Both consumers use the same canonical output setting in the digest. No current proof exists yet. The independent reference-admission issue below remains open.
3. **Transport.** The optional edit directory held ten images and two unrelated approval files on Dec 21. No approved 30-source manifest or bound edit plans. Use a clean input tree, review all members and retain the exact approved digest. The packer includes entire registered subtrees. Never pack this checkout wholesale.
4. **Additional model.** See [source research](../docs/note/R3-vast-round-plan.md#qwen4-artifact-research-dec-21). Verify the complete ordered set for bootstrap, offline preflight, serving, planning, scoring, and reported identity. Preserve single-file profiles and their hashes. A partial set must never present a usable checkpoint. Keep the extra arm distinct and avoid claiming L40S authority from a different model.

## Evidence volume

The generation, edit and generate-edit plans all write under `runs/`. In the successful case paths, `scripts/r3_e2e/run_generation_e2e.py` writes four JSON files per case (`job`, `terminal`, `timing`, `calls`). The 90 required cases alone would produce 360 JSON files. Environment, plan and summary add nine more. With one delivered image per job the lower bound is 459 files, excluding server logs and follow-ups. The separate remote controller's `pull_evidence` would reject this set at `session.max_pull_files=200`. The registered pair is inbound data and excluding its two files cannot close the gap. Use [the separate operator-invoked collection](../docs/note/N079-vast-gpu-host.md#returning-supervised-host-evidence) after the supervised plan exits. Host volume, transfer throughput and actual release remain unmeasured. Do not omit evidence or silently increase limits.

## Reference admission experiment, Dec 21

The PM used `build_document` over the generated host profile and changed only in-memory documents. These are schema checks, with zero images and zero calls. No authority, role, deployment or permission changed.

| Intervention | Observation |
|---|---|
| Select the existing VLM negation arm with merged mode off. Retain automatic references and refuse unproven frozen reuse. | `load_runtime_settings` accepted edit, edit-qwen and edit-sdxl. Generate-edit requires the merged exclusion veto for its current concept selection. |
| Require the existing verified catalogue path for combined and follow-ups. | The merged-mode conflict disappears. Both still refuse without language authority. |
| In a labelled test only, use `with_generation_admission` and `bind_used_roles` from the renderer fixture. | Consumer configuration lacks the knowledge concept pool. The two hosted principals already have the concept scopes. Projecting the pool and principals alone omits their retrieval dependency. |
| Project the hosted pool, retrieval and principal declarations together. | `RuntimeSettings.model_validate` accepted combined with a standalone VLM judge or with the single-call second reader. Follow-ups with the second reader also passed the schema check. Only the `reviewed_second_reader` role was added by the fixture. |

A split into two new services is unnecessary for this configuration test. The test double supplies no genuine report. Decision 712 still requires edit-reader evidence. The historical `edit712_run.py` requires its original Claude window. Never reuse that window for a different model. A production change to the merged route needs review of the policy, measurements and timing.

## Integration plan for 835

**Configuration impact** The optional Qwen4 measurement needs two pinned parts, a projector and a verified native launcher. Keep the 27B arm and historical identities unchanged. Verification by the host plan and both managed VLM launchers must be read-only. Use the existing explicit bootstrap for acquisition and compilation. The CLI must refuse conflicting modes. Check both tracked hosts, both launchers, legacy routes and exact part and runtime identity. No automated attestation, deployment limit or call budget changes. See the PARTS task audit for detailed setup and test inputs.

## Research evidence

| Question | Primary source | Read | Result | Class |
|---|---|---|---|---|
| Scope and limits | Decisions 485, 505, 508, 835, 924, 926, 1017–18 | Raw | One rental last, unchanged R-261 thresholds | Documented |
| Which dependencies gate the flows? | `configs/vast/`, `vast_{flow_profile,host,remote_session,gpu_roster}.py`, `scripts/vast/`, b4f27105 | Raw | Render, lease, transfer, schedule and credential-free offline boundaries above | Source-verified |
| Does current profile generation work? | Project Python, host CLI and config loader, local profile and input inventory, Dec 21 | Raw | Two loads and one member comparison passed. Missing source approval. | Experiment |
| How many artifacts? | Publisher revision above, public Hub metadata only | Raw | Two weights and the F16 projector. No runtime proof. | Documented |

## Configuration audit and tests

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| Render selection and producer order | Host step commands, inputs and dependencies | Known earlier producers, real profile and plan consumption | l40s-host.json | Vary availability and cut prefixes. Stale output or failed placement never authorizes launch. | configurable |
| Time and cuts | Step minutes, timeouts and session cut order | Existing positive validation, distinct nonblocking IDs | Seven renders, 480/20 session | Changed duration affects estimate. Unknown, repeated, invalid duration and missing producer controls. | configurable |
| Count no-cloud check | flow-profiles.json stages, count-verify-config policy | Configured local-only obligation | Existing hosted stage | Count-only works without editor. Missing or open policy refused. | configurable |
| Shared publication | Service document output paths | Validated sibling, same-directory replacement | Knowledge and DINO | Independent target changes and denied redirects, loader rejection, interrupted write and replacement failure | configurable |
| Service integrity | Containment, staging suffix and prior-file retention | No publication of a failed candidate | Existing YAML loaders | Failed writer preserves earlier generation inputs | safety-bound |

FLOW checks on Windows via project test_slot.py. The initial mixed selection had 45 existing tests pass and exposed incorrect assumptions about the known combined-flow refusal in new tests. Final focused groups in `test_vast_l40s_flow_selection.py` and related importers reported 13, 27 and 1 passes. The shared-publication fix passed 12 focused cases. Four graph and four publication mutations caught. Ruff and scoped mypy passed. Independent QA confirmed the publication repair. No live or timing measurement.

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| ARM27 profile | `lmf691-negation-l40s.example.yaml` model ID, base, role bindings and runtime destination | Both standalone roles must use the matching primary managed vision pair | Generated L40S profile | Real 27B load, swapped or missing IDs, second transport, external or merged mode refused | configurable |
| ARM27 paths and limits | Runtime and report paths, frozen set, thresholds and calls | Contained create-only output and frozen-set checks | Same 691 limits, isolated L40S output | CPU double writes at override, outside target refused, manifest tampering and attempt mismatch tests | configurable |
| ARM27 evidence | Single-pair descriptor and identities | Artifact digests bind both measured roles | Original frozen fixture | Existing digest checks and cross-model negatives | artifact-bound |

ARM27 verification used the project interpreter and limiter for `pytest -n 0 tests/unit/test_lmf691_negation.py`. Initial 121 passed, one failure because the test expected a missing ledger in a used checkout. The isolated checkout fixture passed on targeted retest. After QA, the identity, transport, standalone and output checks passed 26 focused cases with 100 deselected. Three initial and six changed-line mutants were caught. Ruff passed and the independent delta review closed ARMQA-1 and ARMQA-2. The negative inference double produced a failed report as expected. No historical ledger was read or changed.

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| MEASURE listener selection | Flow and arm services, editor listener and DINO | Exactly one effective resource source at render and prelaunch | L40S, comparison arm | Add Qwen to FLUX, omit the DINO claim or use stale over-card bytes. Both boundaries charge actual listeners. | configurable |
| Source and limits | Host, GPU roster, profile output and resource blocks | Resolve named and literal paths, load published profiles outside the staged build | Hosted editor, DINO and arm | Equivalent aliases work. Different, missing, ambiguous or out-of-project sources and over-card claims refuse. Test the card boundary. | configurable |
| Publication and containment | Document, arm, preflight, client and plan outputs | Separate writers cannot share a resolved destination or existing file identity | Arm and parent aliases | Identical, canonical and hardlinked output collisions refuse before writing, preserving prior bytes. | safety-bound |
| Resource shape | Editor listener and DINO resource fields | Existing protocol vocabulary identifies the claim type | Current service rows | Wrong nested resource or missing listener fails. No change to leases or capacities. | protocol-bound |

MEASURE scoped checks ran under the project limiter on Windows in `test_vast_roster_launch.py` with the existing flow fixture. The effective-source change passed 54 checks and caught six mutants. The ownership change passed 47 scoped cases plus two strengthened checks and caught five mutants. Ruff, scoped mypy and independent delta review passed. The PM verified the merged FLOW changes against the reviewed patch on both shared paths. See the integration result below. No active measurement exception.

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| CLOCK origin and admission | Host and remote profiles, original UTC epoch, session deadline and reserve | One boot-bound marker, same epoch and elapsed time | L40S stage, supervised bootstrap and plan | Varied origin and shorter deadline, missing, expired and reset attempts refused. Explicit live host selection required. | configurable |
| Work and finish | Step budgets, stop wait, SSH command timeout | Stop, scrub and shutdown share the remaining window | 480 min including 20 min reserve | Short valid reserve, insufficient combination rejected. Slow holder retains custody, suppresses evidence transfer and still budgets key cleanup. | configurable |
| Startup and HTTP checks | Service startup and request timeouts, SSH and tunnel deadlines | Clip to current phase and check completion against each original deadline | Local controller with synthetic transport | Late readiness, delayed body, stream close, timeout boundary and reconnect race tests | configurable |
| Reuse and release | Boot identifier, marker, PID receipt, pinned host and checked GPU state | No second clock, unknown exit never proves release | Controller and Linux helper | Boot change, exhausted transport, conflicting or missing status and active GPU cases | safety-bound |
| Holder limit | Preflight cap bounded by configured host VRAM | Never admit a higher cap during startup | Host watcher | Missing cap and over-limit cases, reuse the computed cap without repeating discovery | safety-bound |
| Evidence and time units | Nine-digit maximum PID receipt, UTC seconds and boot milliseconds | Existing launch grammar and versioned receipt | Linux owner protocol | Malformed and mismatched records, delayed holder and phased replay | protocol-bound |

CLOCK ran under the project limiter using synthetic sessions and Bash fixtures. Return 1 reported 210 passes and one Windows symlink skip, four delta cases and six mutants. Return 2 covered expiry, release, cancellation, reconnect, HTTP and real shell parsing, with nine mutants. Final request-timeout repair passed 15 tests and caught both targeted mutants. Independent delta QA passed. Scoped Ruff and mypy passed. The stage example passed the Windows integration check. Native Linux process tests still need CI. A forced stop cannot guarantee cleanup. Provider termination remains manual.

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| PROOF launcher | Host commands, selected route, file prerequisites and dependencies | Exact argument shapes and selected managed backend | L40S FLUX and Qwen | Both host commands reach planning with synthetic evidence. Conflicting or unknown flags refuse. | configurable |
| References and inference | Source digest, ordered references, binding limits, prompts, seed, strength, rounds and poll interval | Selected listener and binding agree on the exact count and file bounds | Qwen pair, FLUX existing scope | Alternate inputs exercised. Omitted, extra and conflicting references refuse. | configurable |
| Current evidence | Flow evidence rows and listener paths | Verify bytes and digests in the same rental. Require HTTP when the route requires it. | Base and service, optional unless required HTTP | Missing or unrelated bytes and stale substitutions refused by real readers | safety-bound |
| Publication | Configured run/output directories and create-only attempt | Temporary profile cleanup and validated report pair before atomic publication | Windows no-replace rename, Linux `renameat2` | Cancellation before publication, digest mismatch and occupied destination leave the official evidence path unbound | safety-bound |
| CLI fields and status | Existing driver argument vocabulary, report names, SIGTERM status | Parser, real response loader and binder | Dedicated kit adapter | End-to-end synthetic refusal and publication witnesses. Route and path tables in the unit module are test-only. | protocol-bound |

PROOF focused Windows checks passed 29 initially, 26 after the cooperative cancellation redesign, and 36 with one POSIX-only skip after the publication fix. Six initial and four per repair targeted mutants were caught. Independent QA, Ruff and scoped mypy passed. The new listener and digest checks used synthetic files. Full host and native Linux execution have not run. A forced kill can leave attempt data or a temporary profile. A late signal after the atomic commit can still stop CLI output. Failed host steps block their dependants.

### Integrated Windows execution

JOIN ran the merged flow, launcher, kit, host and selected real parser tests under the project limiter. The initial result was 549 passes, one failure, and three platform skips. MEASURE now prepares the normal DINO profile during fixture setup. The first-publication test assumed the same destination had never been written. The failing scratch contained the earlier 3,088-byte target. The test now uses a distinct test-owned destination, asserts absence before and after rejection, and retains the two successful publications. No runtime configuration changed. The isolated retest and two registry suites passed 22 tests. Across both invocations 571 passed and three were skipped (two Windows symlink cases and a Linux-only host case). The executor verified all 32 input hashes for each invocation.

### Knowledge service (925)

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| Local receipt verification | `knowledge.index.verification_reader_model_id`, `transfer_reader`, service and cloud policy | Enabled standalone local judge requires exact ID and cloud disabled. | Hosted knowledge overlay plus named consumer | Different named ID, absent, malformed, disabled, cloud or conflicting settings | configurable |
| Producer parity | Model text reader binding, role, independence, deadlines, envelope and calls | Compare full policy to the stored snapshot, batch and consumer | Generated profile and synthetic stamped index | Omitted legacy provider derived, contradiction and different policy refused | configurable |
| Listener identity | Actual service config and active generation/edit URLs | Same selected address, port and scheme at publication and prelaunch | Literal path, alternate arm | Matched alternate port works. Stale files, port drift, mismatched TLS or wrong consumer refuse. | configurable |
| Rebuild and authority | Verification-only declaration and existing receipt checks | No factory or transport, no new stamp or grant | Standalone service and rebuild driver | Disabled and unavailable cases remain distinct. Missing or tampered proof cannot certify a phrase. | safety-bound |

STORE used the Windows test limiter. Initial regression and corrected fixture produced 715 passes. Two review returns covered provider derivation, listener paths and client addresses. Final renderer sweep and focused cases covered 262 distinct passes with one platform skip. Five, four and five targeted mutants were caught across three builds. Ruff, scoped mypy and independent redesign review passed. An IPv6 wildcard with mapped loopback is outside the supported launcher topology. The identity cannot prove network delivery or production index quality. See [setup](../docs/note/R3-vast-round-plan.md#11-store-transfer-reader-decision-649).

PM joined the knowledge service and GPU admission changes by sharing the selected service rows, checking output ownership before writes, and retaining deferred plan publication. Both isolated DINO fixture calls now declare that no knowledge service is requested. The combined run verified 42 input hashes and passed 316 tests with one unavailable Windows symlink skip.

### Optional Qwen4 measurement (835)

| Value | Configuration | Validation | Example | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Model and format | `vision.model_alias`, GGUF format and bits, 691 model ID | Exact approved model and managed backend | Qwen4 UD-IQ3_XXS overlay | Existing 27B and separate Qwen4 compose. Aliases and wrong quantization refuse. | configurable |
| Parts and projector | Repository, revision, file paths and manifest | Two ordered hashes and lengths plus F16 projector | [Publisher pins](../docs/note/R3-vast-round-plan.md#l40s-measurement-inputs-decisions-706-and-835) | Missing, damaged, relocated and reordered files fail. Entry shard and legacy descriptor covered. | artifact-bound |
| Native service | Platform, revision, runtime manifest and executable | Positive length, complete hash, platform and identity at verification and launch | b10883 source build | Source and archive modes. Wrong platform, absent size and changed launch bytes fail. | artifact-bound |
| Provider, workers, device, inference | Role map, service endpoints, placement, slots and sampling from generated base and overlays | Local diagnostic only. Existing resource and topology checks | Frozen 691 text workload | Distinct role binding, missing audit backend, remote, authority and count route refusals | configurable |
| Cost and time | Measurement profile, attempts, admission deadline and build inputs | Same 74 rows, up to 222 local calls, 3,600 s admission window | Separate Qwen4 profile | Build with missing budget refused before acquisition. No fit or timing claim. | configurable |
| Paths and lifecycle | Project-local output, diagnostic ledger, cache and artifact paths | Create only, recheck custody after locking and staging | Separate prepared profile | Existing bytes, conflicting marker and redirected destination preserved. Repeat verification catches Windows multipart and executable rewrites. | safety-bound |
| Offline check | CLI `--verify-only` in both hosts and VLM scripts | No download, build or token options | 27B and split setup | Explicit bootstrap remains separate. Mixed requests fail. | protocol-bound |

Windows CPU evidence in `test_qwen4_lmf691.py`, `test_model_artifacts.py` and the direct importers includes 141 artifact checks, a separate 29 importer checks, three reproduced defects corrected, six boundary cases and three final marker checks. Seven repair mutants caught. Independent delta review passed on 20 frozen paths. PM checked identical patch IDs over five shared paths. Actual acquisition, GPU startup and live model performance remain untested.

### Registered transfer

| Value | Configuration | Validation | Example | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Pair and permission | Stage transfer directory and approved manifest digest | Both supplied or both absent. Clean registered pair and member hashes. | Private directory under `runs` | Missing, modified, linked, overlapping, extra and mismatched data refuse. | configurable |
| Destination | Effective host prompts and inputs, placement command and default spec | Resolve the actual consumer with its parser | `runs/vast-transfer` | Alternate destination works. Root, interpreter and spec overrides fail. | configurable |
| Time and transport | Session stage and SSH timeouts, original epoch, finish reserve | One absolute cutoff includes origin proof before the venv exists. Normal connection uses configured Python. | L40S profile | Shorter stage or work budget wins, late or missing receipt fails. | configurable |
| Custody | Exact profile, checkout, receipt and manifest | Bounded snapshot and archive verification, exclusive publication, manifest last | Pinned host and synthetic fixtures | Short, conflicting or interrupted writes preserve unrelated files. No blind replay. | safety-bound |
| Evidence | Session evidence root and file limits | Only exact approved input pair with matching local and remote records may be omitted. | Separate smoke and evidence limits | Unrelated files retained. Remote receipt alone grants no exclusion. | safety-bound |

Windows CPU tests in `test_vast_transfer_stage.py` and `test_vast_remote_session.py` covered four repaired classes. The focused groups ran 88, 23, 3 and 1 successful test executions. Eight changed-line mutants caught. Independent delta review passed. Remote SSH, real packaging and transfer throughput remain untested.

### JOIN4 fixture isolation

The combined Windows group passed 794 tests, skipped three and failed 15 in the Git fixture before the CLI assertions. The simulated foreign-credential check cleared the process environment. Restoring empty values on Windows can lose entries that Git requires. The fix scopes the empty mapping to the Python lookup. A regression prevents native environment deletion. In one process the regression, original trigger and all 15 Git-dependent cases passed in 19.65 s with unchanged Git settings. Both assemblies had 62 verified inputs. Two Windows symlink cases and one Linux-only case skipped in the original 446.77 s run. No runtime setting or real credential changes.

### Qwen HTTP prerequisite

| Value | Configuration | Validation | Example | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Selected route | Flow and arm editor services, reference flag and evidence rows | Resolve effective listener after overlays. Require unique selected base, service and HTTP proofs. | Qwen reference editor | Empty or replaced groups, missing or duplicate reports and wrong runtime refuse. Disabled and unrelated routes stay independent. | configurable |
| Evidence location | Flow evidence path and HTTP output directory | Same logical output in child, renderer and Images Edit. Verify exact staged bytes before publication. | Rental child directory | Alternate group, stale proof, changed report, links, output collision and cancellation covered. | configurable |
| Time, order and release | Host steps, dependencies, timeouts and cut order | Service before HTTP before Images Edit, after protected primary work | L40S 20 min estimate, 60 min timeout | Cut prefixes checked with prerequisite closure. No change to 5090 schedule. | configurable |
| Model and inference | Existing route, source proof, prompt and seed arguments | Use existing qualification driver and validator. No new authority. | Two-reference protocol | Wrong listener, missing base/service and changed candidates fail. Real GPU results pending. | protocol-bound |

Scoped Windows checks in the renderer, host graph, CLI and proof modules passed 32, 22 and 38 cases in separate runs before review. After the omission fix, 42 regression cases and four property and configuration checks passed. Six initial and four repair mutations were caught. Eleven frozen files passed delta QA.

PM verified the same four overlapping file deltas on the assembled host, renderer and tests. The new C13 occurrence uses the established capability evidence wire limit. The integrated Windows group checked 64 hashes and passed 618 tests in 565.99 s. Two unavailable symlink tests, Linux host and POSIX signal coverage skipped. No new remote or live tests.

### Supervised evidence collection

| Behavior | Validated setting | Validation | Example | Override and refusal | Class |
|---|---|---|---|---|---|
| Whole collection | Required `--max-total-files`, `--max-total-bytes` | Positive and adequate for all members | Operator flags in [N079](../docs/note/N079-vast-gpu-host.md#returning-supervised-host-evidence) | Tiny caps, missing or insufficient totals | configurable |
| Batch size and timeout | `session.max_pull_files`, `session.max_pull_file_bytes`, `ssh.remote_command_timeout_seconds` | Count, member, aggregate and earliest timeout | 200, 256 MiB, 120 s | 7 files and 512 bytes, oversized file or changed policy refused | configurable |
| Deadline and shutdown | Original epoch and deadline, host finish reserve, `session.stop_wait_seconds` | Fixed cutoff includes owned process cleanup and provider teardown | 480 min, 120 s | 470 min and 90 s, changed epoch or late receipt refused | configurable |
| Local paths | `session.known_hosts_dir`, `session.evidence_dir`, run ID | Exclusive project-local publication and disk checks | L40S remote profile | Alternate names, occupied target, links or shortage refused | configurable |
| Origin and input exclusion | Effective host and SSH profile, checkout, fingerprint and transfer receipts | Match original session and exact approved pair | L40S host | Changed profile, stale approval or changed pair refused | artifact-bound |
| Collection framing | Existing JSON limit, portable names, binary stream, digest and membership | Exact size and ordered inventory | Synthetic host | Malformed inventory, modified batch and extra data refused | protocol-bound |
| Lifecycle and completion | Host stopped, GPU released, ordinary files under `runs/`, final inventory and receipt | Refuse unverifiable completion. Keep verified partial data | Standalone command | Active GPU, child stall, late exit, receipt or inventory substitution | safety-bound |
| Test inputs | Synthetic command and tiny job files | No live jobs, models or deployments changed | CPU fixtures | Simulated large inventory exceeds the old controller's whole-list count | test-only |

Windows CPU tests in `test_vast_evidence_pull.py` and `test_vast_remote_session.py` exercised local process I/O and simulated remote replies. The final publication repair passed 22 checks and caught three changed-line mutants. Two POSIX change-time cases need Linux. Creation time on Windows cannot show a same-size rewrite with restored modification time. Consumers must verify digests again before use. The final observation gives no guarantee against later changes.

## Handoff

- **Current status** Offline preparation in progress. PM logs task-specific configuration audits and tests with each accepted change.
- **What was already done** Registration, static host trace, local input inventory and generated profile loads.
- **What the next agent must do** Resolve independent offline defects, then review the assembled kit and project audit before notifying the user about rental readiness.
- **What must not be repeated** Duplicate model runs, changing protected thresholds, counting desktop qualifications as rental proof, or measuring work from a new clock after setup.
